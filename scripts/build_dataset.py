#!/usr/bin/env python3
"""Reproducible generator for the Suraksha Health Insurance Claim Dataset.

Generates:
  - 250 fictional Indian cashless claim packages across train (175),
    validation (37), and test (38) splits (1,250 PDF documents total),
    balancing all 21 realistic adjudication scenarios.
  - 1 separate preserved case study (Claim C-7781, 5 PDF documents) from
    data/case_studies/C-7781/case_study_spec.json.
  - Machine-readable ground-truth JSON files per claim under data/annotations/.
  - CSV/JSON manifests under data/manifests/.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import json
import os
import random
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suraksha_claim_processor.financials import (
    CLINICAL_TEMPLATES,
    ClinicalTemplate,
)


def _independent_gt_payout(
    *,
    stay_days: int,
    room_rent_per_day: float,
    doctor_nursing: float,
    medicines: float,
    consumables: float,
    sum_insured: float,
    room_rent_limit: float,
    co_payment_pct: float,
    consumables_covered: bool,
    policy_status: str,
    hold_or_reject: bool,
) -> dict[str, float]:
    """Compute ground-truth financials directly from policy allowance rules (decoupled from executor code)."""
    room_total = round(stay_days * room_rent_per_day, 2)
    reconciled_total = round(room_total + doctor_nursing + medicines + consumables, 2)

    if room_rent_limit > 0 and room_rent_per_day > room_rent_limit:
        allowed_room = round(stay_days * room_rent_limit, 2)
        ratio = room_rent_limit / room_rent_per_day
        allowed_doc = round(doctor_nursing * ratio, 2)
    else:
        allowed_room = room_total
        allowed_doc = round(doctor_nursing, 2)

    room_excess = round(room_total - allowed_room, 2)
    prop_ded = round(doctor_nursing - allowed_doc, 2)
    allowed_cons = round(consumables, 2) if consumables_covered else 0.0
    excl_cons = round(consumables - allowed_cons, 2)

    eligible_before_cap = round(allowed_room + allowed_doc + medicines + allowed_cons, 2)
    capped_eligible = round(min(eligible_before_cap, sum_insured), 2)
    si_cap_ded = round(max(0.0, eligible_before_cap - capped_eligible), 2)

    net_payout = round(capped_eligible * (1.0 - co_payment_pct / 100.0), 2)
    copay_ded = round(capped_eligible - net_payout, 2)

    if policy_status != "active":
        return {
            "reconciled_line_items_total": reconciled_total,
            "room_rent_excess_deduction": room_excess,
            "proportionate_deduction": prop_ded,
            "excluded_consumables_deduction": excl_cons,
            "other_exclusions_deduction": 0.0,
            "eligible_amount_before_copay": eligible_before_cap,
            "sum_insured_cap_deduction": si_cap_ded,
            "expected_eligible_amount": 0.0,
            "co_payment_deduction": copay_ded,
            "expected_deductions": reconciled_total,
            "net_calculated_payout": net_payout,
            "expected_payout": 0.0,
        }

    return {
        "reconciled_line_items_total": reconciled_total,
        "room_rent_excess_deduction": room_excess,
        "proportionate_deduction": prop_ded,
        "excluded_consumables_deduction": excl_cons,
        "other_exclusions_deduction": 0.0,
        "eligible_amount_before_copay": eligible_before_cap,
        "sum_insured_cap_deduction": si_cap_ded,
        "expected_eligible_amount": capped_eligible,
        "co_payment_deduction": copay_ded,
        "expected_deductions": round(reconciled_total - net_payout, 2),
        "net_calculated_payout": net_payout,
        "expected_payout": 0.0 if hold_or_reject else net_payout,
    }

DEFAULT_SEED = 20261206
SCHEMA_VERSION = "1.0"

# Exact split plan: 175 train (875 docs), 37 validation (185 docs), 38 test (190 docs)
# Every scenario appears in train, validation, and test.
# Missing-doc scenarios (4 docs on disk) and duplicate_bill (6 docs on disk) are
# matched per split so document counts equal 875 / 185 / 190 (total = 1,250).
SCENARIO_SPLIT_COUNTS: dict[str, tuple[int, int, int]] = {
    "complete_valid": (28, 6, 6),
    "missing_claim_form": (5, 1, 1),
    "missing_discharge_summary": (5, 1, 1),
    "missing_hospital_bill": (4, 1, 1),
    "duplicate_bill": (14, 3, 3),
    "mismatched_identifiers": (8, 2, 2),
    "incorrect_bill_totals": (8, 2, 2),
    "invalid_policy_number": (7, 2, 2),
    "policy_expired": (7, 2, 2),
    "room_rent_limit_exceeded": (8, 2, 2),
    "co_payment_applicable": (8, 2, 2),
    "excluded_consumables": (8, 2, 2),
    "unrecognized_medical_codes": (7, 2, 1),
    "inconsistent_diagnosis": (7, 1, 2),
    "unusually_high_billing": (7, 1, 1),
    "duplicate_procedures": (7, 1, 1),
    "suspicious_claim_patterns": (7, 1, 1),
    "missing_or_unreadable_amounts": (7, 1, 1),
    "conflicting_dates": (8, 2, 2),
    "multi_doc_inconsistent_values": (8, 1, 2),
    "human_review_required": (7, 1, 1),
}

SCENARIO_CATEGORIES: dict[str, str] = {
    "complete_valid": "valid_approval",
    "missing_claim_form": "missing_document",
    "missing_discharge_summary": "missing_document",
    "missing_hospital_bill": "missing_document",
    "duplicate_bill": "consistency_mismatch",
    "mismatched_identifiers": "consistency_mismatch",
    "incorrect_bill_totals": "consistency_mismatch",
    "invalid_policy_number": "policy_invalid",
    "policy_expired": "policy_invalid",
    "room_rent_limit_exceeded": "deduction_adjustment",
    "co_payment_applicable": "deduction_adjustment",
    "excluded_consumables": "deduction_adjustment",
    "unrecognized_medical_codes": "medical_validation",
    "inconsistent_diagnosis": "medical_validation",
    "unusually_high_billing": "fraud_risk_indicator",
    "duplicate_procedures": "fraud_risk_indicator",
    "suspicious_claim_patterns": "fraud_risk_indicator",
    "missing_or_unreadable_amounts": "ocr_quality_escalation",
    "conflicting_dates": "consistency_mismatch",
    "multi_doc_inconsistent_values": "consistency_mismatch",
    "human_review_required": "human_review",
}

INDIAN_FIRST_NAMES_M = (
    "Aarav", "Vivaan", "Aditya", "Rohan", "Siddharth", "Karthik", "Pranav",
    "Nikhil", "Arjun", "Manish", "Suresh", "Rajesh", "Vikram", "Deepak",
    "Harish", "Gaurav", "Anand", "Abhishek", "Varun", "Kunal", "Devendra",
    "Tarun", "Ashish", "Prakash", "Sandeep", "Mahesh", "Rahul", "Vivek",
)
INDIAN_FIRST_NAMES_F = (
    "Ananya", "Diya", "Priya", "Sneha", "Kavita", "Meera", "Pooja", "Neha",
    "Swati", "Shruti", "Nandini", "Sunita", "Rekha", "Deepika", "Aishwarya",
    "Roshni", "Radhika", "Pallavi", "Bhavna", "Kiran", "Archana", "Shalini",
    "Vandana", "Geeta", "Smita", "Tanvi", "Vidya", "Madhuri",
)
INDIAN_LAST_NAMES = (
    "Sharma", "Verma", "Patel", "Kulkarni", "Deshmukh", "Nair", "Iyer",
    "Reddy", "Rao", "Joshi", "Mehta", "Gupta", "Agarwal", "Banerjee",
    "Chatterjee", "Mukherjee", "Bhatt", "Chauhan", "Tiwari", "Singh",
    "Malhotra", "Kapoor", "Menon", "Pillai", "Kamble", "Pawar", "Shetty",
)

INDIAN_CITIES: tuple[tuple[str, str], ...] = (
    ("Mumbai", "Maharashtra"),
    ("Pune", "Maharashtra"),
    ("Bengaluru", "Karnataka"),
    ("Hyderabad", "Telangana"),
    ("Chennai", "Tamil Nadu"),
    ("New Delhi", "Delhi"),
    ("Ahmedabad", "Gujarat"),
    ("Kolkata", "West Bengal"),
    ("Jaipur", "Rajasthan"),
    ("Kochi", "Kerala"),
    ("Lucknow", "Uttar Pradesh"),
    ("Chandigarh", "Chandigarh"),
)

FICTIONAL_HOSPITALS: tuple[dict[str, Any], ...] = (
    {"id": "HOSP-01", "name": "Sahyadri Multispecialty Hospital", "city": "Pune", "state": "Maharashtra", "rohini": "8900080112001", "network": True},
    {"id": "HOSP-02", "name": "Indraprastha Lifeline Medical Centre", "city": "New Delhi", "state": "Delhi", "rohini": "8900080112002", "network": True},
    {"id": "HOSP-03", "name": "Kaveri Institute of Medical Sciences", "city": "Bengaluru", "state": "Karnataka", "rohini": "8900080112003", "network": True},
    {"id": "HOSP-04", "name": "Deccan Medicity & Trauma Hospital", "city": "Hyderabad", "state": "Telangana", "rohini": "8900080112004", "network": True},
    {"id": "HOSP-05", "name": "Western Coast Care Hospital", "city": "Mumbai", "state": "Maharashtra", "rohini": "8900080112005", "network": True},
    {"id": "HOSP-06", "name": "Coromandel Heart & Surgical Institute", "city": "Chennai", "state": "Tamil Nadu", "rohini": "8900080112006", "network": True},
    {"id": "HOSP-07", "name": "Sabarmati Apex Health Centre", "city": "Ahmedabad", "state": "Gujarat", "rohini": "8900080112007", "network": True},
    {"id": "HOSP-08", "name": "Hooghly Heritage Nursing Home", "city": "Kolkata", "state": "West Bengal", "rohini": "8900080112008", "network": True},
    {"id": "HOSP-09", "name": "Aravalli City Care Hospital", "city": "Jaipur", "state": "Rajasthan", "rohini": "8900080112009", "network": False},
    {"id": "HOSP-10", "name": "Malabar Specialty Medical Trust", "city": "Kochi", "state": "Kerala", "rohini": "8900080112010", "network": True},
)

ATTENDING_DOCTORS = (
    "Dr. Arvind Gokhale (MD, Internal Medicine)",
    "Dr. Nandita Subramanian (MS, General Surgery)",
    "Dr. Rajeshwar Menon (DM, Cardiology)",
    "Dr. Shalini Deshpande (MS, Orthopedics)",
    "Dr. Vivek Chatterjee (MD, Pulmonology)",
    "Dr. Farhan Siddiqui (DM, Nephrology)",
    "Dr. Meenakshi Rao (MS, Ophthalmology)",
    "Dr. Prashant Kulkarni (MD, Critical Care)",
)

POLICY_PLANS = (
    ("Suraksha Arogya Kavach Basic", 300000.0, 3500.0),
    ("Suraksha Arogya Kavach Silver", 500000.0, 5000.0),
    ("Suraksha Family Floater Gold", 750000.0, 6500.0),
    ("Suraksha Prime Shield Platinum", 1000000.0, 8000.0),
)

DATE_FORMATS = ("%d/%m/%Y", "%d-%b-%Y", "%Y-%m-%d", "%d.%m.%Y")
CURRENCY_STYLES = ("rs_dot", "inr_prefix", "rs_slash", "indian_lakh")
FONT_FAMILIES = (
    ("Helvetica", "Helvetica-Bold"),
    ("Times-Roman", "Times-Bold"),
    ("Courier", "Courier-Bold"),
)
SCAN_PROFILES_WEIGHTED = (
    ("digital_clean", 45),
    ("clean_scan", 15),
    ("skewed_scan", 12),
    ("low_res_scan", 10),
    ("noisy_blurred_scan", 10),
    ("faint_text_scan", 8),
)


def load_external_seed_distributions() -> dict[str, Any]:
    """Load real LOS values from CMS DE-SynPUF Sample 1 if available."""
    cms_los: list[int] = []
    cms_path = (
        REPO_ROOT
        / "data"
        / "raw"
        / "permitted_public_datasets"
        / "cms_de_synpuf_sample1"
        / "DE1_0_2008_to_2010_Inpatient_Claims_Sample_1.csv"
    )
    if cms_path.exists():
        with open(cms_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader):
                val = (row.get("CLM_UTLZTN_DAY_CNT") or "").strip()
                if val.isdigit():
                    days = int(val)
                    if 1 <= days <= 14:
                        cms_los.append(days)
                if idx >= 5000:
                    break
    if not cms_los:
        cms_los = [2, 3, 4, 4, 5, 6]
    return {"cms_los_pool": cms_los}


def fmt_date(iso_date: str, style: str) -> str:
    d = dt.date.fromisoformat(iso_date)
    return d.strftime(style)


def _format_indian_number(amount: float) -> str:
    neg = amount < 0
    val = abs(amount)
    whole, frac = f"{val:.2f}".split(".")
    if len(whole) <= 3:
        grouped = whole
    else:
        last3 = whole[-3:]
        rest = whole[:-3]
        parts = []
        while len(rest) > 2:
            parts.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            parts.append(rest)
        grouped = ",".join(reversed(parts)) + "," + last3
    return f"{'-' if neg else ''}{grouped}.{frac}"


def fmt_currency(amount: float, style: str) -> str:
    if style == "rs_dot":
        return f"Rs. {amount:,.2f}"
    if style == "inr_prefix":
        return f"INR {amount:,.2f}"
    if style == "rs_slash":
        return f"Rs {int(round(amount)):,}/-"
    return f"Rs. {_format_indian_number(amount)}"


def pick_scan_profile(rng: random.Random) -> str:
    profiles = [p for p, _ in SCAN_PROFILES_WEIGHTED]
    weights = [w for _, w in SCAN_PROFILES_WEIGHTED]
    return rng.choices(profiles, weights=weights, k=1)[0]


def choose_template(rng: random.Random, scenario: str) -> ClinicalTemplate:
    if scenario == "human_review_required":
        ped_templates = [t for t in CLINICAL_TEMPLATES if t.pre_existing_flag]
        return rng.choice(ped_templates)
    return rng.choice(CLINICAL_TEMPLATES)


def build_line_items(
    rng: random.Random,
    template: ClinicalTemplate,
    stay_days: int,
    room_rent_per_day: float,
    doctor_nursing: float,
    medicines: float,
    consumables: float,
    duplicate_proc: bool = False,
) -> list[dict[str, Any]]:
    """Decompose billing totals into realistic itemized hospital charges."""
    items: list[dict[str, Any]] = []

    items.append(
        {
            "category": "room_rent",
            "description": f"{template.ward_type} Bed & Boarding Charges ({stay_days} Days)",
            "code": "SAC-999311",
            "quantity": stay_days,
            "unit_rate": round(room_rent_per_day, 2),
            "amount": round(stay_days * room_rent_per_day, 2),
            "is_non_payable": False,
            "is_duplicate": False,
        }
    )

    if duplicate_proc:
        half_doc = round(doctor_nursing * 0.40, 2)
        nursing_part = round(doctor_nursing - 2 * half_doc, 2)
        items.append(
            {
                "category": "doctor_nursing",
                "description": f"{template.procedure_name} - Primary Fee",
                "code": template.procedure_code,
                "quantity": 1,
                "unit_rate": half_doc,
                "amount": half_doc,
                "is_non_payable": False,
                "is_duplicate": False,
            }
        )
        items.append(
            {
                "category": "doctor_nursing",
                "description": f"{template.procedure_name} - Primary Fee (Repeated Entry)",
                "code": template.procedure_code,
                "quantity": 1,
                "unit_rate": half_doc,
                "amount": half_doc,
                "is_non_payable": False,
                "is_duplicate": True,
            }
        )
        items.append(
            {
                "category": "doctor_nursing",
                "description": "Attending Physician Visits & 24x7 Nursing Care",
                "code": "SAC-999312",
                "quantity": stay_days,
                "unit_rate": round(nursing_part / stay_days, 2),
                "amount": nursing_part,
                "is_non_payable": False,
                "is_duplicate": False,
            }
        )
        # Ensure exact sum for doctor_nursing despite rounding
        diff = round(doctor_nursing - sum(x["amount"] for x in items if x["category"] == "doctor_nursing"), 2)
        if diff != 0:
            items[-1]["amount"] = round(items[-1]["amount"] + diff, 2)
            items[-1]["quantity"] = 1
            items[-1]["unit_rate"] = items[-1]["amount"]
    else:
        proc_fee = round(doctor_nursing * 0.62, 2)
        consult_nursing = round(doctor_nursing - proc_fee, 2)
        items.append(
            {
                "category": "doctor_nursing",
                "description": f"Surgeon / Specialist Fee: {template.procedure_name}",
                "code": template.procedure_code,
                "quantity": 1,
                "unit_rate": proc_fee,
                "amount": proc_fee,
                "is_non_payable": False,
                "is_duplicate": False,
            }
        )
        items.append(
            {
                "category": "doctor_nursing",
                "description": f"Daily Physician Rounds & Ward Nursing ({stay_days} Days)",
                "code": "SAC-999312",
                "quantity": 1,
                "unit_rate": consult_nursing,
                "amount": consult_nursing,
                "is_non_payable": False,
                "is_duplicate": False,
            }
        )

    med_list = list(template.medications[:3])
    med_weights = [0.45, 0.35, 0.20][: len(med_list)]
    if len(med_list) == 2:
        med_weights = [0.60, 0.40]
    running_med = 0.0
    for idx, (med_name, w) in enumerate(zip(med_list, med_weights)):
        if idx == len(med_list) - 1:
            amt = round(medicines - running_med, 2)
        else:
            amt = round(medicines * w, 2)
            running_med += amt
        items.append(
            {
                "category": "medicines",
                "description": f"Inpatient Pharmacy: {med_name}",
                "code": f"PHARM-{101 + idx}",
                "quantity": 1,
                "unit_rate": amt,
                "amount": amt,
                "is_non_payable": False,
                "is_duplicate": False,
            }
        )

    cons_part1 = round(consumables * 0.55, 2)
    cons_part2 = round(consumables - cons_part1, 2)
    items.append(
        {
            "category": "consumables",
            "description": "Disposable Surgical Gloves, Syringes, IV Sets & Dressings",
            "code": "CONS-NP-01",
            "quantity": 1,
            "unit_rate": cons_part1,
            "amount": cons_part1,
            "is_non_payable": True,
            "is_duplicate": False,
        }
    )
    items.append(
        {
            "category": "consumables",
            "description": "Admission Kit, Sanitization PPE & Non-Medical Supplies",
            "code": "CONS-NP-02",
            "quantity": 1,
            "unit_rate": cons_part2,
            "amount": cons_part2,
            "is_non_payable": True,
            "is_duplicate": False,
        }
    )
    return items


def build_claim_spec(
    claim_idx: int,
    claim_id: str,
    split: str,
    scenario: str,
    seed: int,
    seed_pools: dict[str, Any],
    custom_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build complete deterministic ground-truth specification for one claim."""
    rng = random.Random(seed)

    if custom_spec is not None:
        template = next(
            t for t in CLINICAL_TEMPLATES if t.template_id == custom_spec["clinical_template_id"]
        )
        patient = dict(custom_spec["patient"])
        policy = dict(custom_spec["policy"])
        hospital = dict(custom_spec["hospital"])
        admission = dict(custom_spec["admission"])
        stay_days = int(admission["stay_days"])
        ov = custom_spec["billing_overrides"]
        room_rent_per_day = float(ov["room_rent_per_day"])
        doctor_nursing = float(ov["doctor_nursing"])
        medicines = float(ov["medicines"])
        consumables = float(ov["consumables"])
        is_case_study = True
        case_study_note = custom_spec.get("case_study_note", "")
    else:
        is_case_study = False
        case_study_note = ""
        template = choose_template(rng, scenario)

        gender = rng.choice(["M", "F"])
        first = rng.choice(INDIAN_FIRST_NAMES_M if gender == "M" else INDIAN_FIRST_NAMES_F)
        last = rng.choice(INDIAN_LAST_NAMES)
        city, state = rng.choice(INDIAN_CITIES)
        age = rng.randint(61, 74) if scenario == "co_payment_applicable" else rng.randint(22, 62)

        patient = {
            "patient_id": f"PAT-{1000 + claim_idx:04d}",
            "full_name": f"{first} {last}",
            "age": age,
            "gender": gender,
            "city": city,
            "state": state,
        }

        hosp_raw = rng.choice(FICTIONAL_HOSPITALS)
        hospital = {
            "hospital_id": hosp_raw["id"],
            "hospital_name": hosp_raw["name"],
            "city": hosp_raw["city"],
            "state": hosp_raw["state"],
            "rohini_id": hosp_raw["rohini"],
            "network_hospital": hosp_raw["network"],
        }

        cms_days = rng.choice(seed_pools["cms_los_pool"])
        lo, hi = template.typical_los_range
        stay_days = max(lo, min(hi, cms_days))
        if scenario == "suspicious_claim_patterns":
            stay_days = 2

        base_adm = dt.date(2025, 4, 1) + dt.timedelta(days=rng.randint(0, 320))
        adm_date = base_adm
        dis_date = adm_date + dt.timedelta(days=stay_days)

        admission = {
            "admission_date": adm_date.isoformat(),
            "discharge_date": dis_date.isoformat(),
            "stay_days": stay_days,
            "ward_type": template.ward_type,
            "attending_doctor": rng.choice(ATTENDING_DOCTORS),
        }

        plan_name, sum_insured, base_room_limit = rng.choice(POLICY_PLANS)
        if scenario == "unusually_high_billing":
            sum_insured = 1000000.0
            base_room_limit = 8000.0

        pol_start = adm_date - dt.timedelta(days=rng.randint(60, 260))
        if scenario == "policy_expired":
            pol_end = adm_date - dt.timedelta(days=rng.randint(15, 140))
            pol_start = pol_end - dt.timedelta(days=364)
            pol_status = "expired"
            policy_id = f"SUR-HLT-2024-{5000 + claim_idx:04d}"
        elif scenario == "invalid_policy_number":
            pol_end = pol_start + dt.timedelta(days=364)
            pol_status = "invalid"
            policy_id = f"INV-ERR-{9000 + claim_idx:04d}"
        else:
            pol_end = pol_start + dt.timedelta(days=364)
            pol_status = "active"
            policy_id = f"SUR-HLT-2025-{3000 + claim_idx:04d}"

        co_payment_pct = (
            float(rng.choice([10, 15, 20]))
            if scenario == "co_payment_applicable"
            else 0.0
        )
        consumables_covered = False if scenario == "excluded_consumables" else True

        exclusions = ["Cosmetic & Experimental Treatments"]
        if not consumables_covered:
            exclusions.append("IRDAI Non-Medical Consumables")
        if scenario == "human_review_required":
            exclusions.append("24-Month Waiting Period on Pre-Existing Conditions (PED)")

        policy = {
            "policy_id": policy_id,
            "plan_name": plan_name,
            "policy_start_date": pol_start.isoformat(),
            "policy_end_date": pol_end.isoformat(),
            "policy_status": pol_status,
            "sum_insured": sum_insured,
            "room_rent_limit": base_room_limit,
            "co_payment_pct": co_payment_pct,
            "consumables_covered": consumables_covered,
            "exclusions": exclusions,
        }

        # Billing amounts with scenario-specific behavior
        jitter = lambda base: round(base * rng.uniform(0.90, 1.12), -2)
        if scenario == "room_rent_limit_exceeded":
            room_rent_per_day = base_room_limit + float(rng.choice([1500, 2000, 2500, 3500]))
        else:
            room_rent_per_day = min(base_room_limit - 300.0, float(jitter(template.typical_room_rate)))
            room_rent_per_day = max(2000.0, room_rent_per_day)

        doctor_nursing = float(jitter(template.typical_doctor_nursing))
        medicines = float(jitter(template.typical_medicines))
        consumables = float(jitter(template.typical_consumables))

        if scenario == "unusually_high_billing":
            factor = rng.uniform(3.0, 3.6)
            doctor_nursing = round(template.typical_doctor_nursing * factor, -2)
            medicines = round(template.typical_medicines * factor, -2)
            consumables = round(template.typical_consumables * 2.5, -2)
        elif scenario == "suspicious_claim_patterns":
            room_rent_per_day = 5000.0
            doctor_nursing = 65000.0
            medicines = 25000.0
            consumables = 60000.0  # >35% of bill, all exact round 5000 multiples

    # Scenario adjustments for diagnosis/procedure/billing codes
    diag_codes = [template.icd10_code]
    diag_descs = [template.diagnosis_name]
    proc_codes = [template.procedure_code]
    proc_descs = [template.procedure_name]

    unrecognized_codes: list[str] = []
    if scenario == "unrecognized_medical_codes":
        bad_icd = f"Z99.{rng.randint(80, 99)}X"
        bad_proc = f"PROC-UNK-{rng.randint(800, 999)}"
        diag_codes = [bad_icd]
        proc_codes = [bad_proc]
        unrecognized_codes = [bad_icd, bad_proc]

    line_items = build_line_items(
        rng,
        template,
        stay_days,
        room_rent_per_day,
        doctor_nursing,
        medicines,
        consumables,
        duplicate_proc=(scenario == "duplicate_procedures"),
    )
    room_rent_total = round(stay_days * room_rent_per_day, 2)
    line_items_total = round(sum(item["amount"] for item in line_items), 2)

    if scenario == "incorrect_bill_totals":
        discrepancy = float(rng.choice([4500, 6200, 8800, 12500]))
        printed_bill_total = round(line_items_total + discrepancy, 2)
    else:
        printed_bill_total = line_items_total

    billing = {
        "currency": "INR",
        "room_rent_per_day": round(room_rent_per_day, 2),
        "room_rent_total": room_rent_total,
        "doctor_nursing": round(doctor_nursing, 2),
        "medicines": round(medicines, 2),
        "consumables": round(consumables, 2),
        "line_items_total": line_items_total,
        "printed_bill_total": printed_bill_total,
        "line_items": line_items,
    }

    # Outcome, escalation, fraud indicators (NOT confirmed fraud), consistency issues
    missing_docs: list[str] = []
    consistency_issues: list[dict[str, Any]] = []
    fraud_indicators: list[str] = []
    human_review_reasons: list[str] = []
    fraud_risk_level = "low"
    requires_human_review = False
    expected_outcome = "APPROVED"

    if scenario == "complete_valid":
        expected_outcome = "APPROVED"
    elif scenario in ("room_rent_limit_exceeded", "co_payment_applicable", "excluded_consumables"):
        expected_outcome = "APPROVED_WITH_DEDUCTIONS"
    elif scenario == "missing_claim_form":
        missing_docs = ["claim_form"]
        expected_outcome = "HOLD_MISSING_DOCUMENTS"
        requires_human_review = True
        human_review_reasons = ["Mandatory insurance claim form is missing from submission package"]
    elif scenario == "missing_discharge_summary":
        missing_docs = ["discharge_summary"]
        expected_outcome = "HOLD_MISSING_DOCUMENTS"
        requires_human_review = True
        human_review_reasons = ["Clinical discharge summary is missing from submission package"]
    elif scenario == "missing_hospital_bill":
        missing_docs = ["hospital_bill"]
        expected_outcome = "HOLD_MISSING_DOCUMENTS"
        requires_human_review = True
        human_review_reasons = ["Itemized hospital bill is missing from submission package"]
    elif scenario == "invalid_policy_number":
        expected_outcome = "REJECTED"
        human_review_reasons = []
    elif scenario == "policy_expired":
        expected_outcome = "REJECTED"
        human_review_reasons = []
    else:
        expected_outcome = "ESCALATE_HUMAN_REVIEW"
        requires_human_review = True

    if scenario == "duplicate_bill":
        fraud_risk_level = "medium"
        fraud_indicators = ["duplicate_hospital_bill_submitted"]
        human_review_reasons = ["Two itemized hospital bills submitted for the same admission"]
        consistency_issues.append(
            {
                "issue_type": "duplicate_bill",
                "documents_involved": ["hospital_bill", "hospital_bill_duplicate"],
                "expected_value": printed_bill_total,
                "conflicting_value": printed_bill_total,
                "details": "Duplicate itemized hospital bill detected for identical dates and charges",
            }
        )
    elif scenario == "mismatched_identifiers":
        fraud_risk_level = "medium"
        fraud_indicators = ["cross_document_identifier_mismatch"]
        alt_patient_id = f"PAT-{9000 + claim_idx:04d}"
        human_review_reasons = ["Patient/Policy identifier mismatch across claim documents"]
        consistency_issues.append(
            {
                "issue_type": "patient_id_mismatch",
                "documents_involved": ["claim_form", "hospital_bill", "policy_schedule"],
                "expected_value": patient["patient_id"],
                "conflicting_value": alt_patient_id,
                "details": f"Hospital bill prints patient ID {alt_patient_id} instead of {patient['patient_id']}",
            }
        )
    elif scenario == "incorrect_bill_totals":
        fraud_risk_level = "medium"
        fraud_indicators = ["bill_arithmetic_discrepancy"]
        human_review_reasons = ["Printed grand total on hospital bill does not reconcile with itemized charges"]
        consistency_issues.append(
            {
                "issue_type": "bill_total_mismatch",
                "documents_involved": ["hospital_bill", "claim_form"],
                "expected_value": line_items_total,
                "conflicting_value": printed_bill_total,
                "details": f"Line items sum to INR {line_items_total:.2f}, but printed total is INR {printed_bill_total:.2f}",
            }
        )
    elif scenario == "unrecognized_medical_codes":
        human_review_reasons = [f"Unrecognized medical codes detected: {', '.join(unrecognized_codes)}"]
    elif scenario == "inconsistent_diagnosis":
        fraud_risk_level = "medium"
        fraud_indicators = ["cross_document_diagnosis_conflict"]
        alt_tpl = next(t for t in CLINICAL_TEMPLATES if t.template_id != template.template_id)
        human_review_reasons = ["Discharge summary / lab report diagnosis conflicts with claim form & bill"]
        consistency_issues.append(
            {
                "issue_type": "diagnosis_mismatch",
                "documents_involved": ["claim_form", "discharge_summary", "prescription_or_lab"],
                "expected_value": template.icd10_code,
                "conflicting_value": alt_tpl.icd10_code,
                "details": f"Claim form lists {template.icd10_code} ({template.diagnosis_name}) while discharge summary lists {alt_tpl.icd10_code} ({alt_tpl.diagnosis_name})",
            }
        )
    elif scenario == "unusually_high_billing":
        fraud_risk_level = "high"
        fraud_indicators = [
            "statistical_billing_outlier_above_benchmark",
            "elevated_procedure_and_pharmacy_charges",
        ]
        human_review_reasons = [
            f"Total bill INR {printed_bill_total:,.2f} exceeds 2.5x clinical benchmark (INR {template.benchmark_max_bill:,.2f})"
        ]
    elif scenario == "duplicate_procedures":
        fraud_risk_level = "medium"
        fraud_indicators = ["duplicate_procedure_line_item"]
        human_review_reasons = [f"Procedure {template.procedure_code} billed twice on itemized hospital bill"]
    elif scenario == "suspicious_claim_patterns":
        fraud_risk_level = "high"
        fraud_indicators = [
            "high_consumables_ratio_over_30pct",
            "exact_round_thousand_amounts",
            "high_cost_short_stay_ratio",
        ]
        human_review_reasons = [
            "Multiple risk indicators detected (inflated consumables ratio and round-number billing); human audit required"
        ]
    elif scenario == "missing_or_unreadable_amounts":
        human_review_reasons = ["Key monetary totals on scanned hospital bill are obscured or unreadable"]
    elif scenario == "conflicting_dates":
        fraud_risk_level = "medium"
        fraud_indicators = ["admission_discharge_date_conflict"]
        shifted_adm = (dt.date.fromisoformat(admission["admission_date"]) + dt.timedelta(days=4)).isoformat()
        human_review_reasons = ["Admission date conflicts between claim form and discharge summary"]
        consistency_issues.append(
            {
                "issue_type": "date_conflict",
                "documents_involved": ["claim_form", "discharge_summary"],
                "expected_value": admission["admission_date"],
                "conflicting_value": shifted_adm,
                "details": f"Claim form records admission {admission['admission_date']} while discharge summary records {shifted_adm}",
            }
        )
    elif scenario == "multi_doc_inconsistent_values":
        fraud_risk_level = "medium"
        fraud_indicators = ["multi_field_cross_document_mismatch"]
        alt_hosp = next(h["name"] for h in FICTIONAL_HOSPITALS if h["name"] != hospital["hospital_name"])
        human_review_reasons = [
            "Multiple discrepancies across documents: hospital name mismatch and stay days mismatch"
        ]
        consistency_issues.extend(
            [
                {
                    "issue_type": "hospital_name_mismatch",
                    "documents_involved": ["claim_form", "hospital_bill"],
                    "expected_value": hospital["hospital_name"],
                    "conflicting_value": alt_hosp,
                    "details": f"Hospital bill letterhead displays {alt_hosp} instead of {hospital['hospital_name']}",
                },
                {
                    "issue_type": "stay_days_mismatch",
                    "documents_involved": ["discharge_summary", "hospital_bill"],
                    "expected_value": stay_days,
                    "conflicting_value": stay_days + 2,
                    "details": f"Discharge summary states {stay_days} days while bill charges {stay_days + 2} days",
                },
            ]
        )
    elif scenario == "human_review_required":
        human_review_reasons = [
            f"Pre-existing condition ({template.icd10_code}) requires 24-month PED waiting-period adjudication"
        ]

    hold_or_reject = expected_outcome in (
        "HOLD_MISSING_DOCUMENTS",
        "REJECTED",
        "ESCALATE_HUMAN_REVIEW",
    )
    payout_calc = _independent_gt_payout(
        stay_days=stay_days,
        room_rent_per_day=room_rent_per_day,
        doctor_nursing=doctor_nursing,
        medicines=medicines,
        consumables=consumables,
        sum_insured=policy["sum_insured"],
        room_rent_limit=policy["room_rent_limit"],
        co_payment_pct=policy["co_payment_pct"],
        consumables_covered=policy["consumables_covered"],
        policy_status=policy["policy_status"],
        hold_or_reject=hold_or_reject,
    )

    financial_reconciliation = {
        "gross_claimed_amount": printed_bill_total,
        "reconciled_line_items_total": payout_calc["reconciled_line_items_total"],
        "room_rent_excess_deduction": payout_calc["room_rent_excess_deduction"],
        "proportionate_deduction": payout_calc["proportionate_deduction"],
        "excluded_consumables_deduction": payout_calc["excluded_consumables_deduction"],
        "other_exclusions_deduction": payout_calc["other_exclusions_deduction"],
        "eligible_amount_before_copay": payout_calc["eligible_amount_before_copay"],
        "sum_insured_cap_deduction": payout_calc["sum_insured_cap_deduction"],
        "expected_eligible_amount": payout_calc["expected_eligible_amount"],
        "co_payment_deduction": payout_calc["co_payment_deduction"],
        "expected_deductions": payout_calc["expected_deductions"],
        "net_calculated_payout": payout_calc["net_calculated_payout"],
        "expected_payout": payout_calc["expected_payout"],
    }

    policy_reasons = []
    if policy["policy_status"] == "expired":
        policy_reasons.append("Policy coverage expired before hospital admission date")
    elif policy["policy_status"] == "invalid":
        policy_reasons.append("Policy number format/status is invalid or inactive")
    if payout_calc["room_rent_excess_deduction"] > 0:
        policy_reasons.append("Room rent per day exceeds policy room-rent limit; proportionate deduction applied")
    if payout_calc["co_payment_deduction"] > 0:
        policy_reasons.append(f"Policy co-payment of {policy['co_payment_pct']}% applied")
    if payout_calc["excluded_consumables_deduction"] > 0:
        policy_reasons.append("Non-medical consumables excluded per policy schedule")

    ground_truth_outcome = {
        "expected_outcome": expected_outcome,
        "requires_human_review": requires_human_review,
        "human_review_reasons": human_review_reasons,
        "fraud_risk_level": fraud_risk_level,
        "fraud_indicators": fraud_indicators,
        "confirmed_fraud": False,
        "consistency_issues": consistency_issues,
        "policy_validation_expected": {
            "valid": policy["policy_status"] == "active",
            "reasons": policy_reasons,
        },
        "medical_validation_expected": {
            "valid": (scenario not in ("unrecognized_medical_codes", "inconsistent_diagnosis")),
            "unrecognized_codes": unrecognized_codes,
            "inconsistent_diagnosis": (scenario == "inconsistent_diagnosis"),
        },
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "claim_id": claim_id,
        "split": split,
        "is_case_study": is_case_study,
        **({"case_study_note": case_study_note} if case_study_note else {}),
        "seed": seed,
        "scenario": scenario,
        "scenario_category": SCENARIO_CATEGORIES[scenario],
        "clinical_seed_source": {
            "source": "Synthea 100-Patient CSV + CMS DE-SynPUF Sample 1 Inpatient LOS (adapted for India)",
            "synthea_condition_code": template.synthea_condition_code,
            "synthea_condition_desc": template.synthea_condition_desc,
            "cms_los_reference_days": stay_days,
            "adapted_for_india": True,
        },
        "expected_document_count": (
            4 if missing_docs else (6 if scenario == "duplicate_bill" else 5)
        ),
        "missing_documents": missing_docs,
        "patient": patient,
        "policy": policy,
        "hospital": hospital,
        "admission": admission,
        "clinical": {
            "diagnosis_codes": diag_codes,
            "diagnosis_descriptions": diag_descs,
            "procedure_codes": proc_codes,
            "procedure_descriptions": proc_descs,
            "medications": list(template.medications),
            "lab_tests": [
                {"test_name": t[0], "observed_value": t[1], "reference_range": t[2]}
                for t in template.lab_tests
            ],
        },
        "billing": billing,
        "financial_reconciliation": financial_reconciliation,
        "ground_truth_outcome": ground_truth_outcome,
        "documents": [],
    }


def _apply_scan_degradation(
    pil_img: Image.Image,
    scan_profile: str,
    rng: random.Random,
    obscure_box: tuple[float, float, float, float] | None = None,
) -> Image.Image:
    """Apply realistic scanner/photocopy degradations to a rendered PDF page."""
    img = pil_img.convert("RGB")
    w, h = img.size

    if scan_profile == "obscured_amounts_scan":
        draw = ImageDraw.Draw(img)
        if obscure_box is None:
            obscure_box = (w * 0.50, h * 0.50, w * 0.94, h * 0.85)
        x0, y0, x1, y1 = [int(v) for v in obscure_box]
        # Draw realistic dark photocopy blotch / smudge + white fade streaks over totals
        draw.rectangle([x0, y0, x1, y1], fill=(228, 228, 228))
        for _ in range(18):
            rx0 = rng.randint(x0, max(x0 + 5, x1 - 30))
            ry0 = rng.randint(y0, max(y0 + 5, y1 - 15))
            rx1 = min(x1, rx0 + rng.randint(25, 90))
            ry1 = min(y1, ry0 + rng.randint(6, 18))
            shade = rng.randint(35, 95)
            draw.rectangle([rx0, ry0, rx1, ry1], fill=(shade, shade, shade))
        img = img.filter(ImageFilter.GaussianBlur(radius=1.1))
        return img

    if scan_profile == "clean_scan":
        return img

    if scan_profile == "skewed_scan":
        angle = rng.choice([-1, 1]) * rng.uniform(1.2, 2.6)
        return img.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=(250, 250, 248))

    if scan_profile == "low_res_scan":
        scale = rng.uniform(0.55, 0.65)
        small = img.resize((int(w * scale), int(h * scale)), Image.Resampling.BILINEAR)
        return small.resize((w, h), Image.Resampling.BICUBIC)

    if scan_profile == "noisy_blurred_scan":
        img = img.filter(ImageFilter.GaussianBlur(radius=0.55))
        arr = np.array(img, dtype=np.int16)
        np_rng = np.random.default_rng(rng.randint(1, 2**31 - 1))
        delta = np_rng.normal(0, 7.5, size=arr.shape).astype(np.int16)
        arr = np.clip(arr + delta, 0, 255).astype(np.uint8)
        return Image.fromarray(arr)

    if scan_profile == "faint_text_scan":
        img = ImageEnhance.Contrast(img).enhance(0.60)
        img = ImageEnhance.Brightness(img).enhance(1.06)
        return img

    return img


def _render_pdf_bytes_to_scanned_pdf(
    digital_pdf_bytes: bytes,
    scan_profile: str,
    rng: random.Random,
    obscure_box_rel: tuple[float, float, float, float] | None = None,
) -> bytes:
    """Rasterize digital PDF pages and embed as an image-only scanned PDF."""
    src_doc = pymupdf.open(stream=digital_pdf_bytes, filetype="pdf")
    out_doc = pymupdf.open()
    for page in src_doc:
        pix = page.get_pixmap(dpi=190, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        obscure_box = None
        if obscure_box_rel is not None:
            obscure_box = (
                obscure_box_rel[0] * pix.width,
                obscure_box_rel[1] * pix.height,
                obscure_box_rel[2] * pix.width,
                obscure_box_rel[3] * pix.height,
            )
        degraded = _apply_scan_degradation(img, scan_profile, rng, obscure_box=obscure_box)
        buf = io.BytesIO()
        quality = 74 if scan_profile in ("noisy_blurred_scan", "low_res_scan") else 86
        degraded.save(buf, format="JPEG", quality=quality)
        new_page = out_doc.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(new_page.rect, stream=buf.getvalue())
    out_bytes = out_doc.tobytes(deflate=True)
    src_doc.close()
    out_doc.close()
    return out_bytes


def _draw_header_and_footer(
    c: canvas.Canvas,
    title: str,
    subtitle: str,
    footer_text: str,
    font_regular: str,
    font_bold: str,
    layout_idx: int,
) -> float:
    w, h = A4
    margin = 16 * mm
    if layout_idx == 0:
        c.setFillColor(colors.HexColor("#EAF0F6"))
        c.setStrokeColor(colors.HexColor("#1B365D"))
        c.setLineWidth(1.2)
        c.rect(margin, h - 30 * mm, w - 2 * margin, 16 * mm, fill=1, stroke=1)
        c.setFillColor(colors.HexColor("#1B365D"))
        c.setFont(font_bold, 13)
        c.drawString(margin + 5 * mm, h - 20 * mm, title)
        c.setFillColor(colors.black)
        c.setFont(font_regular, 9)
        c.drawString(margin + 5 * mm, h - 26 * mm, subtitle)
        y = h - 36 * mm
    elif layout_idx == 1:
        c.setFillColor(colors.black)
        c.setFont(font_bold, 14)
        c.drawCentredString(w / 2, h - 18 * mm, title)
        c.setFont(font_regular, 9.5)
        c.drawCentredString(w / 2, h - 23.5 * mm, subtitle)
        c.setLineWidth(1.2)
        c.line(margin, h - 27 * mm, w - margin, h - 27 * mm)
        y = h - 34 * mm
    else:
        c.setStrokeColor(colors.HexColor("#2D4A6A"))
        c.setLineWidth(1.0)
        c.rect(margin, h - 30 * mm, w - 2 * margin, 16 * mm, fill=0, stroke=1)
        c.setFillColor(colors.black)
        c.setFont(font_bold, 12.5)
        c.drawString(margin + 4 * mm, h - 20 * mm, title)
        c.setFont(font_regular, 8.8)
        c.drawString(margin + 4 * mm, h - 26 * mm, subtitle)
        y = h - 36 * mm

    c.setFillColor(colors.HexColor("#444444"))
    c.setFont(font_regular, 8)
    c.drawString(margin, 11 * mm, footer_text)
    c.drawRightString(w - margin, 11 * mm, "Page 1 of 1 | Synthetic Demo Record")
    c.setFillColor(colors.black)
    return y


def _wrap_text(text: str, max_chars: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur: list[str] = []
    for w in words:
        if sum(len(x) for x in cur) + len(cur) + len(w) <= max_chars:
            cur.append(w)
        else:
            if cur:
                lines.append(" ".join(cur))
            cur = [w]
    if cur:
        lines.append(" ".join(cur))
    return lines or [""]


def _draw_kv_rows(
    c: canvas.Canvas,
    rows: list[tuple[str, str]],
    start_y: float,
    font_regular: str,
    font_bold: str,
    font_size: float = 9.5,
    two_col: bool = False,
) -> float:
    w, _ = A4
    margin = 16 * mm
    y = start_y
    if not two_col:
        for k, v in rows:
            c.setFont(font_bold, font_size)
            c.drawString(margin, y, f"{k}:")
            c.setFont(font_regular, font_size)
            wrapped = _wrap_text(str(v), 58)
            for idx, ln in enumerate(wrapped):
                c.drawString(margin + 60 * mm, y - idx * 4.5 * mm, ln)
            y -= max(6.2 * mm, len(wrapped) * 4.6 * mm + 1.8 * mm)
        return y

    col_w = (w - 2 * margin - 4 * mm) / 2
    for idx in range(0, len(rows), 2):
        pair = rows[idx : idx + 2]
        max_lines = 1
        for col_i, (k, v) in enumerate(pair):
            x = margin + col_i * (col_w + 4 * mm)
            c.setFont(font_bold, font_size - 0.5)
            c.drawString(x, y, f"{k}:")
            c.setFont(font_regular, font_size - 0.5)
            wrapped = _wrap_text(str(v), 26)
            max_lines = max(max_lines, len(wrapped))
            for l_i, ln in enumerate(wrapped):
                c.drawString(x + 35 * mm, y - l_i * 4.2 * mm, ln)
        y -= max(6.0 * mm, max_lines * 4.3 * mm + 1.8 * mm)
    return y


def _render_claim_form_pdf(
    spec: dict[str, Any],
    doc_fields: dict[str, Any],
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
    curr_style: str,
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    font_reg, font_bold = font_pair
    y = _draw_header_and_footer(
        c,
        "SURAKSHA HEALTH INSURANCE CO. LTD.",
        "Cashless Hospitalization Claim Form (Part A & B) | IRDAI Reg. No. 901-SYN",
        f"Claim Ref: {doc_fields['claim_id']} | TPA Desk: Suraksha Health Assist",
        font_reg,
        font_bold,
        layout_idx,
    )
    rows = [
        ("Claim ID", doc_fields["claim_id"]),
        ("Policy Number", doc_fields["policy_id"]),
        ("Plan Name", spec["policy"]["plan_name"]),
        ("Patient ID", doc_fields["patient_id"]),
        ("Patient Name", f"{spec['patient']['full_name']} ({spec['patient']['age']}Y/{spec['patient']['gender']})"),
        ("Hospital Name", doc_fields["hospital_name"]),
        ("Hospital City", f"{spec['hospital']['city']}, {spec['hospital']['state']}"),
        ("Admission Date", fmt_date(doc_fields["admission_date"], date_style)),
        ("Discharge Date", fmt_date(doc_fields["discharge_date"], date_style)),
        ("Stay Duration", f"{doc_fields['stay_days']} Days ({spec['admission']['ward_type']})"),
        ("Diagnosis Code", ", ".join(doc_fields["diagnosis_codes"])),
        ("Diagnosis", "; ".join(doc_fields["diagnosis_descriptions"])),
        ("Procedure Code", ", ".join(doc_fields["procedure_codes"])),
        ("Procedure", "; ".join(doc_fields["procedure_descriptions"])),
        ("Room Charges", fmt_currency(doc_fields["room_rent_total"], curr_style)),
        ("Doctor & Nursing", fmt_currency(doc_fields["doctor_nursing"], curr_style)),
        ("Medicines", fmt_currency(doc_fields["medicines"], curr_style)),
        ("Consumables", fmt_currency(doc_fields["consumables"], curr_style)),
        ("Total Claimed Amount", fmt_currency(doc_fields["claimed_total"], curr_style)),
    ]
    y = _draw_kv_rows(c, rows, y, font_reg, font_bold, font_size=9.5, two_col=(layout_idx == 1))
    y -= 6 * mm
    c.setFont(font_reg, 8.8)
    c.drawString(16 * mm, y, "Declaration: I hereby declare that the clinical and billing particulars furnished above are true.")
    c.drawString(16 * mm, y - 8 * mm, f"Authorized Hospital Signatory: {spec['admission']['attending_doctor']}")
    c.showPage()
    c.save()

    ref_text = "\n".join(f"{k}: {v}" for k, v in rows)
    return buf.getvalue(), ref_text


def _render_hospital_bill_pdf(
    spec: dict[str, Any],
    doc_fields: dict[str, Any],
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
    curr_style: str,
    bill_number: str,
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    margin = 16 * mm
    font_reg, font_bold = font_pair

    y = _draw_header_and_footer(
        c,
        doc_fields["hospital_name"].upper(),
        f"FINAL ITEMIZED HOSPITAL BILL | ROHINI ID: {spec['hospital']['rohini_id']} | {spec['hospital']['city']}",
        f"Bill No: {bill_number} | Claim ID: {doc_fields['claim_id']}",
        font_reg,
        font_bold,
        layout_idx,
    )

    meta_rows = [
        ("Bill No", bill_number),
        ("Claim ID", doc_fields["claim_id"]),
        ("Patient ID", doc_fields["patient_id"]),
        ("Patient", spec["patient"]["full_name"]),
        ("Policy No", doc_fields["policy_id"]),
        ("Adm. Date", fmt_date(doc_fields["admission_date"], date_style)),
        ("Dis. Date", fmt_date(doc_fields["discharge_date"], date_style)),
        ("Stay Days", f"{doc_fields['stay_days']} Days"),
        ("ICD-10 Code", ", ".join(doc_fields["diagnosis_codes"])),
        ("Proc Code", ", ".join(doc_fields["procedure_codes"])),
    ]
    y = _draw_kv_rows(c, meta_rows, y, font_reg, font_bold, font_size=9.0, two_col=True)
    y -= 3 * mm

    # Table Header
    col_x = [margin, margin + 10 * mm, margin + 35 * mm, margin + 114 * mm, margin + 128 * mm, margin + 154 * mm]
    c.setFillColor(colors.HexColor("#E8EEF5"))
    c.rect(margin, y - 2 * mm, w - 2 * margin, 7 * mm, fill=1, stroke=1)
    c.setFillColor(colors.black)
    c.setFont(font_bold, 8.5)
    for x, lbl in zip(col_x, ["Sr", "Code", "Particulars / Description", "Qty", "Rate", "Amount"]):
        c.drawString(x + 1 * mm, y, lbl)
    y -= 7 * mm

    table_lines: list[str] = []
    for idx, item in enumerate(doc_fields["line_items"], start=1):
        desc_lines = _wrap_text(item["description"], 42)
        row_h = max(6.0 * mm, len(desc_lines) * 4.2 * mm + 2.0 * mm)
        if layout_idx == 0:
            c.setLineWidth(0.4)
            c.rect(margin, y - row_h + 4.5 * mm, w - 2 * margin, row_h, fill=0, stroke=1)
        else:
            c.setLineWidth(0.3)
            c.line(margin, y - row_h + 4.5 * mm, w - margin, y - row_h + 4.5 * mm)
        c.setFont(font_reg, 8.2)
        c.drawString(col_x[0] + 1 * mm, y, str(idx))
        c.drawString(col_x[1] + 1 * mm, y, item["code"])
        for l_i, dl in enumerate(desc_lines):
            c.drawString(col_x[2] + 1 * mm, y - l_i * 4.1 * mm, dl)
        c.drawString(col_x[3] + 2 * mm, y, str(item["quantity"]))
        c.drawString(col_x[4] + 1 * mm, y, f"{item['unit_rate']:,.2f}")
        c.drawString(col_x[5] + 1 * mm, y, f"{item['amount']:,.2f}")
        table_lines.append(f"{idx} {item['code']} {item['description']} {item['quantity']} {item['unit_rate']:.2f} {item['amount']:.2f}")
        y -= row_h

    y -= 4 * mm
    summary_rows = [
        ("Room Rent Per Day", fmt_currency(doc_fields["room_rent_per_day"], curr_style)),
        ("Room & Boarding Subtotal", fmt_currency(doc_fields["room_rent_total"], curr_style)),
        ("Doctor & Nursing Charges", fmt_currency(doc_fields["doctor_nursing"], curr_style)),
        ("Medicines & Pharmacy", fmt_currency(doc_fields["medicines"], curr_style)),
        ("Medical Consumables", fmt_currency(doc_fields["consumables"], curr_style)),
        ("GRAND TOTAL (INR)", fmt_currency(doc_fields["printed_bill_total"], curr_style)),
    ]
    c.setLineWidth(0.8)
    c.line(margin, y + 3 * mm, w - margin, y + 3 * mm)
    y = _draw_kv_rows(c, summary_rows, y - 2 * mm, font_reg, font_bold, font_size=9.5, two_col=False)
    c.showPage()
    c.save()

    ref_text = "\n".join(
        [f"{k}: {v}" for k, v in meta_rows]
        + table_lines
        + [f"{k}: {v}" for k, v in summary_rows]
    )
    return buf.getvalue(), ref_text


def _render_discharge_summary_pdf(
    spec: dict[str, Any],
    doc_fields: dict[str, Any],
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, _ = A4
    margin = 16 * mm
    font_reg, font_bold = font_pair

    y = _draw_header_and_footer(
        c,
        doc_fields["hospital_name"].upper(),
        f"CLINICAL DISCHARGE SUMMARY | {spec['hospital']['city']}, {spec['hospital']['state']}",
        f"IPD Summary | Claim ID: {doc_fields['claim_id']} | Patient ID: {doc_fields['patient_id']}",
        font_reg,
        font_bold,
        layout_idx,
    )
    rows = [
        ("Claim Reference", doc_fields["claim_id"]),
        ("Patient ID", doc_fields["patient_id"]),
        ("Patient Name", f"{spec['patient']['full_name']} ({spec['patient']['age']}Y / {spec['patient']['gender']})"),
        ("Policy Number", doc_fields["policy_id"]),
        ("Date of Admission", fmt_date(doc_fields["admission_date"], date_style)),
        ("Date of Discharge", fmt_date(doc_fields["discharge_date"], date_style)),
        ("Length of Stay", f"{doc_fields['stay_days']} Days"),
        ("Treating Consultant", spec["admission"]["attending_doctor"]),
        ("Primary Diagnosis (ICD-10)", f"{', '.join(doc_fields['diagnosis_codes'])} - {', '.join(doc_fields['diagnosis_descriptions'])}"),
        ("Procedure Performed", f"{', '.join(doc_fields['procedure_codes'])} - {', '.join(doc_fields['procedure_descriptions'])}"),
    ]
    y = _draw_kv_rows(c, rows, y, font_reg, font_bold, font_size=9.5, two_col=False)
    y -= 3 * mm

    sections = [
        (
            "Hospital Course & Clinical Summary",
            (
                f"Patient {spec['patient']['full_name']} presented with acute symptoms consistent with "
                f"{', '.join(doc_fields['diagnosis_descriptions'])}. Admitted to {spec['admission']['ward_type']} "
                f"and managed with {', '.join(doc_fields['procedure_descriptions'])}. "
                f"Vitals stabilized over {doc_fields['stay_days']} days of inpatient monitoring."
            ),
        ),
        (
            "Medications on Discharge",
            "; ".join(spec["clinical"]["medications"]),
        ),
        (
            "Condition at Discharge & Follow-Up",
            "Hemodynamically stable, afebrile, tolerating oral diet. Review in OPD after 7 days with repeat lab panel.",
        ),
    ]
    for title, body in sections:
        c.setFont(font_bold, 10)
        c.drawString(margin, y, title)
        y -= 5 * mm
        c.setFont(font_reg, 9.2)
        for ln in _wrap_text(body, 88):
            c.drawString(margin, y, ln)
            y -= 4.6 * mm
        y -= 4 * mm

    c.showPage()
    c.save()
    ref_text = "\n".join(
        [f"{k}: {v}" for k, v in rows] + [f"{t}: {b}" for t, b in sections]
    )
    return buf.getvalue(), ref_text


def _render_rx_or_lab_pdf(
    spec: dict[str, Any],
    doc_fields: dict[str, Any],
    subtype: str,
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, _ = A4
    margin = 16 * mm
    font_reg, font_bold = font_pair

    header_title = (
        f"{doc_fields['hospital_name'].upper()} - PHARMACY & PRESCRIPTION"
        if subtype == "prescription"
        else f"{doc_fields['hospital_name'].upper()} - DIAGNOSTIC LABORATORY REPORT"
    )
    y = _draw_header_and_footer(
        c,
        header_title,
        f"NABL / Clinical Support Record | Claim ID: {doc_fields['claim_id']}",
        f"Document Subtype: {subtype.upper()} | Patient ID: {doc_fields['patient_id']}",
        font_reg,
        font_bold,
        layout_idx,
    )
    rows = [
        ("Claim ID", doc_fields["claim_id"]),
        ("Patient ID", doc_fields["patient_id"]),
        ("Patient Name", spec["patient"]["full_name"]),
        ("Doctor / Consultant", spec["admission"]["attending_doctor"]),
        ("Report / Rx Date", fmt_date(doc_fields["admission_date"], date_style)),
        ("ICD-10 / Indication", f"{', '.join(doc_fields['diagnosis_codes'])} ({', '.join(doc_fields['diagnosis_descriptions'])})"),
    ]
    y = _draw_kv_rows(c, rows, y, font_reg, font_bold, font_size=9.5, two_col=False)
    y -= 4 * mm

    extra_lines: list[str] = []
    if subtype == "prescription":
        c.setFont(font_bold, 10.5)
        c.drawString(margin, y, "Rx - Prescribed Medications & Regimen:")
        y -= 6.5 * mm
        c.setFont(font_reg, 9.5)
        for idx, med in enumerate(spec["clinical"]["medications"], start=1):
            line = f"{idx}. {med}  -- Take as directed during inpatient/post-discharge care"
            c.drawString(margin + 3 * mm, y, line)
            extra_lines.append(line)
            y -= 6.5 * mm
    else:
        c.setFont(font_bold, 10.5)
        c.drawString(margin, y, "Diagnostic Investigation Results:")
        y -= 6.5 * mm
        c.setFillColor(colors.HexColor("#EDF2F7"))
        c.rect(margin, y - 2 * mm, w - 2 * margin, 6.5 * mm, fill=1, stroke=1)
        c.setFillColor(colors.black)
        c.setFont(font_bold, 8.8)
        c.drawString(margin + 2 * mm, y, "Test Name")
        c.drawString(margin + 74 * mm, y, "Observed Value")
        c.drawString(margin + 126 * mm, y, "Reference Range")
        y -= 6.5 * mm
        c.setFont(font_reg, 8.6)
        c.setLineWidth(0.4)
        for test in spec["clinical"]["lab_tests"]:
            c.rect(margin, y - 2 * mm, w - 2 * margin, 6.5 * mm, fill=0, stroke=1)
            c.drawString(margin + 2 * mm, y, test["test_name"][:36])
            c.drawString(margin + 74 * mm, y, test["observed_value"][:28])
            c.drawString(margin + 126 * mm, y, test["reference_range"][:28])
            extra_lines.append(f"{test['test_name']} {test['observed_value']} {test['reference_range']}")
            y -= 6.5 * mm

    c.showPage()
    c.save()
    ref_text = "\n".join([f"{k}: {v}" for k, v in rows] + extra_lines)
    return buf.getvalue(), ref_text


def _render_policy_schedule_pdf(
    spec: dict[str, Any],
    doc_fields: dict[str, Any],
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
    curr_style: str,
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, _ = A4
    margin = 16 * mm
    font_reg, font_bold = font_pair

    y = _draw_header_and_footer(
        c,
        "SURAKSHA HEALTH INSURANCE POLICY SCHEDULE",
        "Certificate of Health Insurance & Benefit Limits (IRDAI Compliant Format)",
        f"Policy ID: {doc_fields['policy_id']} | Claim Ref: {doc_fields['claim_id']}",
        font_reg,
        font_bold,
        layout_idx,
    )
    rows = [
        ("Policy Number", doc_fields["policy_id"]),
        ("Policy Status", doc_fields["policy_status"].upper()),
        ("Plan Name", spec["policy"]["plan_name"]),
        ("Claim Reference", doc_fields["claim_id"]),
        ("Insured Patient ID", doc_fields["patient_id"]),
        ("Insured Name", spec["patient"]["full_name"]),
        ("Policy Start Date", fmt_date(doc_fields["policy_start_date"], date_style)),
        ("Policy End Date", fmt_date(doc_fields["policy_end_date"], date_style)),
        ("Sum Insured", fmt_currency(doc_fields["sum_insured"], curr_style)),
        ("Room Rent Limit", f"{fmt_currency(doc_fields['room_rent_limit'], curr_style)} per day"),
        ("Co-Payment Percentage", f"{doc_fields['co_payment_pct']:.0f}%"),
        ("Consumables Coverage", "Covered" if doc_fields["consumables_covered"] else "Excluded (IRDAI Non-Medical Items)"),
        ("Policy Exclusions", "; ".join(doc_fields["exclusions"])),
    ]
    y = _draw_kv_rows(c, rows, y, font_reg, font_bold, font_size=9.5, two_col=False)
    y -= 4 * mm
    c.setFont(font_reg, 8.6)
    c.drawString(
        margin,
        y,
        "Note: Room rent exceeding the daily sub-limit attracts proportionate deduction on associate medical charges.",
    )
    c.showPage()
    c.save()
    ref_text = "\n".join(f"{k}: {v}" for k, v in rows)
    return buf.getvalue(), ref_text


def _generate_one_claim_package(task: dict[str, Any]) -> dict[str, Any]:
    """Worker function generating PDFs and complete ground-truth JSON for one claim."""
    spec = task["spec"]
    out_dir = Path(task["out_dir"])
    ann_path = Path(task["ann_path"])
    out_dir.mkdir(parents=True, exist_ok=True)
    ann_path.parent.mkdir(parents=True, exist_ok=True)

    rng = random.Random(spec["seed"] + 501)
    scenario = spec["scenario"]
    claim_id = spec["claim_id"]

    # Determine per-document printed fields (incorporating deliberate mismatches)
    base_patient_id = spec["patient"]["patient_id"]
    base_policy_id = spec["policy"]["policy_id"]
    base_hosp = spec["hospital"]["hospital_name"]
    base_adm = spec["admission"]["admission_date"]
    base_dis = spec["admission"]["discharge_date"]
    base_stay = spec["admission"]["stay_days"]
    base_diag_codes = spec["clinical"]["diagnosis_codes"]
    base_diag_descs = spec["clinical"]["diagnosis_descriptions"]

    alt_patient_id = base_patient_id
    alt_hosp = base_hosp
    alt_adm = base_adm
    alt_stay = base_stay
    alt_diag_codes = base_diag_codes
    alt_diag_descs = base_diag_descs
    for issue in spec["ground_truth_outcome"]["consistency_issues"]:
        if issue["issue_type"] == "patient_id_mismatch":
            alt_patient_id = str(issue["conflicting_value"])
        elif issue["issue_type"] == "hospital_name_mismatch":
            alt_hosp = str(issue["conflicting_value"])
        elif issue["issue_type"] == "stay_days_mismatch":
            alt_stay = int(issue["conflicting_value"])
        elif issue["issue_type"] == "date_conflict":
            alt_adm = str(issue["conflicting_value"])
        elif issue["issue_type"] == "diagnosis_mismatch":
            alt_code = str(issue["conflicting_value"])
            alt_tpl = next(t for t in CLINICAL_TEMPLATES if t.icd10_code == alt_code)
            alt_diag_codes = [alt_tpl.icd10_code]
            alt_diag_descs = [alt_tpl.diagnosis_name]

    missing_set = set(spec["missing_documents"])
    doc_specs: list[tuple[str, str, bool]] = [
        ("claim_form", f"{claim_id}_claim_form.pdf", False),
        ("hospital_bill", f"{claim_id}_hospital_bill.pdf", False),
        ("discharge_summary", f"{claim_id}_discharge_summary.pdf", False),
        ("prescription_or_lab", f"{claim_id}_prescription_or_lab.pdf", False),
        ("policy_schedule", f"{claim_id}_policy_schedule.pdf", False),
    ]
    if scenario == "duplicate_bill":
        doc_specs.append(("hospital_bill", f"{claim_id}_hospital_bill_duplicate.pdf", True))

    custom_render_modes = task.get("custom_render_modes") or {}
    generated_docs: list[dict[str, Any]] = []

    for doc_idx, (doc_type, filename, is_dup) in enumerate(doc_specs):
        if doc_type in missing_set:
            continue

        layout_idx = rng.randint(0, 2)
        font_pair = rng.choice(FONT_FAMILIES)
        date_style = rng.choice(DATE_FORMATS)
        curr_style = rng.choice(CURRENCY_STYLES)

        if doc_type in custom_render_modes:
            scan_profile = custom_render_modes[doc_type]
        elif scenario == "missing_or_unreadable_amounts" and doc_type == "hospital_bill":
            scan_profile = "obscured_amounts_scan"
        else:
            scan_profile = pick_scan_profile(rng)

        render_mode = "digital_pdf" if scan_profile == "digital_clean" else "scanned_pdf"

        doc_fields: dict[str, Any] = {
            "claim_id": claim_id,
            "patient_id": alt_patient_id if (scenario == "mismatched_identifiers" and doc_type == "hospital_bill") else base_patient_id,
            "policy_id": base_policy_id,
            "hospital_name": alt_hosp if (scenario == "multi_doc_inconsistent_values" and doc_type == "hospital_bill") else base_hosp,
            "admission_date": alt_adm if (scenario == "conflicting_dates" and doc_type == "discharge_summary") else base_adm,
            "discharge_date": base_dis,
            "stay_days": alt_stay if (scenario == "multi_doc_inconsistent_values" and doc_type == "hospital_bill") else base_stay,
            "diagnosis_codes": alt_diag_codes if (scenario == "inconsistent_diagnosis" and doc_type in ("discharge_summary", "prescription_or_lab")) else base_diag_codes,
            "diagnosis_descriptions": alt_diag_descs if (scenario == "inconsistent_diagnosis" and doc_type in ("discharge_summary", "prescription_or_lab")) else base_diag_descs,
            "procedure_codes": spec["clinical"]["procedure_codes"],
            "procedure_descriptions": spec["clinical"]["procedure_descriptions"],
        }

        subtype = doc_type
        obscure_box_rel = None
        if doc_type == "claim_form":
            doc_fields.update(
                {
                    "room_rent_total": spec["billing"]["room_rent_total"],
                    "doctor_nursing": spec["billing"]["doctor_nursing"],
                    "medicines": spec["billing"]["medicines"],
                    "consumables": spec["billing"]["consumables"],
                    "claimed_total": spec["billing"]["printed_bill_total"],
                }
            )
            pdf_bytes, _ = _render_claim_form_pdf(
                spec, doc_fields, layout_idx, font_pair, date_style, curr_style
            )
            key_tokens = [claim_id, doc_fields["policy_id"], doc_fields["patient_id"], doc_fields["hospital_name"].split()[0]]
        elif doc_type == "hospital_bill":
            bill_no = f"BILL-{claim_id}-{'DUP' if is_dup else '01'}"
            doc_fields.update(
                {
                    "bill_number": bill_no,
                    "room_rent_per_day": spec["billing"]["room_rent_per_day"],
                    "room_rent_total": spec["billing"]["room_rent_total"],
                    "doctor_nursing": spec["billing"]["doctor_nursing"],
                    "medicines": spec["billing"]["medicines"],
                    "consumables": spec["billing"]["consumables"],
                    "line_items_total": spec["billing"]["line_items_total"],
                    "printed_bill_total": spec["billing"]["printed_bill_total"],
                    "line_items": spec["billing"]["line_items"],
                }
            )
            pdf_bytes, _ = _render_hospital_bill_pdf(
                spec, doc_fields, layout_idx, font_pair, date_style, curr_style, bill_no
            )
            if scan_profile == "obscured_amounts_scan":
                obscure_box_rel = (0.34, 0.42, 0.96, 0.88)
            key_tokens = [claim_id, bill_no, doc_fields["patient_id"], str(int(spec["billing"]["printed_bill_total"]))]
        elif doc_type == "discharge_summary":
            pdf_bytes, _ = _render_discharge_summary_pdf(
                spec, doc_fields, layout_idx, font_pair, date_style
            )
            key_tokens = [claim_id, doc_fields["patient_id"], doc_fields["diagnosis_codes"][0], doc_fields["procedure_codes"][0]]
        elif doc_type == "prescription_or_lab":
            doc_fields.pop("policy_id", None)
            doc_fields.pop("stay_days", None)
            doc_fields.pop("discharge_date", None)
            subtype = rng.choice(["prescription", "lab_report"])
            pdf_bytes, _ = _render_rx_or_lab_pdf(
                spec, doc_fields, subtype, layout_idx, font_pair, date_style
            )
            key_tokens = [claim_id, doc_fields["patient_id"], doc_fields["diagnosis_codes"][0]]
        else:  # policy_schedule
            for k_drop in ("stay_days", "admission_date", "discharge_date", "hospital_name", "diagnosis_codes", "diagnosis_descriptions", "procedure_codes", "procedure_descriptions"):
                doc_fields.pop(k_drop, None)
            doc_fields.update(
                {
                    "policy_status": spec["policy"]["policy_status"],
                    "policy_start_date": spec["policy"]["policy_start_date"],
                    "policy_end_date": spec["policy"]["policy_end_date"],
                    "sum_insured": spec["policy"]["sum_insured"],
                    "room_rent_limit": spec["policy"]["room_rent_limit"],
                    "co_payment_pct": spec["policy"]["co_payment_pct"],
                    "consumables_covered": spec["policy"]["consumables_covered"],
                    "exclusions": spec["policy"]["exclusions"],
                }
            )
            pdf_bytes, _ = _render_policy_schedule_pdf(
                spec, doc_fields, layout_idx, font_pair, date_style, curr_style
            )
            key_tokens = [doc_fields["policy_id"], doc_fields["patient_id"], str(int(doc_fields["sum_insured"]))]

        # Extract canonical full-page reference text from the digital PDF prior to scan degradation
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as ref_doc:
            ref_text = "\n".join(p.get_text("text").strip() for p in ref_doc)

        if render_mode == "scanned_pdf":
            pdf_bytes = _render_pdf_bytes_to_scanned_pdf(
                pdf_bytes, scan_profile, rng, obscure_box_rel=obscure_box_rel
            )

        file_path = out_dir / filename
        file_path.write_bytes(pdf_bytes)
        sha256 = hashlib.sha256(pdf_bytes).hexdigest()

        # Omit full nested line_items list from printed_fields summary if duplicate bloat isn't needed;
        # keep compact scalar & code fields cleanly inspectable.
        printed_fields_clean = {k: v for k, v in doc_fields.items() if k != "line_items"}

        generated_docs.append(
            {
                "document_id": f"DOC-{claim_id}-{doc_idx + 1:02d}",
                "claim_id": claim_id,
                "split": spec["split"],
                "document_type": doc_type,
                "document_subtype": subtype,
                "filename": filename,
                "relative_path": str(file_path.relative_to(REPO_ROOT)),
                "file_format": "pdf",
                "render_mode": render_mode,
                "scan_profile": scan_profile,
                "layout_variant": f"{doc_type}_v{layout_idx + 1}_{font_pair[0]}",
                "date_format_style": date_style,
                "currency_format_style": curr_style,
                "page_count": 1,
                "file_size_bytes": len(pdf_bytes),
                "sha256": sha256,
                "is_duplicate_copy": is_dup,
                "has_intentionally_unreadable_fields": (scan_profile == "obscured_amounts_scan"),
                "printed_fields": printed_fields_clean,
                "expected_key_tokens": key_tokens,
                "reference_text": ref_text,
            }
        )

    spec["documents"] = generated_docs
    ann_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    return spec


def build_all(seed: int = DEFAULT_SEED, max_workers: int | None = None) -> dict[str, Any]:
    """Generate the full 250-claim dataset plus Claim C-7781 and write manifests."""
    seed_pools = load_external_seed_distributions()

    # Clean previous generated artifacts so counts are always exact and deterministic
    for sub in ("generated", "annotations"):
        target = REPO_ROOT / "data" / sub
        if target.exists():
            shutil.rmtree(target)
        for split in ("train", "validation", "test"):
            if sub == "generated":
                (target / split / "claims").mkdir(parents=True, exist_ok=True)
            else:
                (target / split).mkdir(parents=True, exist_ok=True)

    manifests_dir = REPO_ROOT / "data" / "manifests"
    manifests_dir.mkdir(parents=True, exist_ok=True)

    # Build ordered split assignments (train: 175, validation: 37, test: 38)
    split_scenarios: dict[str, list[str]] = {"train": [], "validation": [], "test": []}
    for scenario, (n_tr, n_va, n_te) in SCENARIO_SPLIT_COUNTS.items():
        split_scenarios["train"].extend([scenario] * n_tr)
        split_scenarios["validation"].extend([scenario] * n_va)
        split_scenarios["test"].extend([scenario] * n_te)

    # Shuffle scenarios deterministically within each split
    shuffle_rng = random.Random(seed)
    for sp in ("train", "validation", "test"):
        shuffle_rng.shuffle(split_scenarios[sp])

    tasks: list[dict[str, Any]] = []
    claim_counter = 1
    for split in ("train", "validation", "test"):
        for scenario in split_scenarios[split]:
            claim_id = f"CLM-{claim_counter:04d}"
            claim_seed = seed + claim_counter * 97
            spec = build_claim_spec(
                claim_idx=claim_counter,
                claim_id=claim_id,
                split=split,
                scenario=scenario,
                seed=claim_seed,
                seed_pools=seed_pools,
            )
            tasks.append(
                {
                    "spec": spec,
                    "out_dir": str(REPO_ROOT / "data" / "generated" / split / "claims" / claim_id),
                    "ann_path": str(REPO_ROOT / "data" / "annotations" / split / f"{claim_id}.json"),
                }
            )
            claim_counter += 1

    # Add preserved separate case study C-7781
    c7781_dir = REPO_ROOT / "data" / "case_studies" / "C-7781"
    c7781_spec_file = c7781_dir / "case_study_spec.json"
    if c7781_spec_file.exists():
        custom = json.loads(c7781_spec_file.read_text(encoding="utf-8"))
        c7781_spec = build_claim_spec(
            claim_idx=7781,
            claim_id=custom["claim_id"],
            split="case_study",
            scenario=custom["scenario"],
            seed=seed + 7781,
            seed_pools=seed_pools,
            custom_spec=custom,
        )
        tasks.append(
            {
                "spec": c7781_spec,
                "out_dir": str(c7781_dir / "documents"),
                "ann_path": str(c7781_dir / "C-7781_ground_truth.json"),
                "custom_render_modes": custom.get("render_modes", {}),
            }
        )

    workers = max_workers or min(8, (os.cpu_count() or 4))
    completed_specs: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_generate_one_claim_package, t) for t in tasks]
        for fut in as_completed(futures):
            completed_specs.append(fut.result())

    completed_specs.sort(key=lambda s: (s["split"] == "case_study", s["claim_id"]))

    # Write claims.csv and documents.csv (for primary 250-claim dataset; keep case study distinct)
    primary_specs = [s for s in completed_specs if not s["is_case_study"]]
    claims_csv = manifests_dir / "claims.csv"
    docs_csv = manifests_dir / "documents.csv"

    with open(claims_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "claim_id", "split", "scenario", "scenario_category",
                "patient_id", "policy_id", "hospital_id", "stay_days",
                "bill_total", "expected_eligible_amount", "expected_deductions",
                "expected_payout", "expected_outcome", "requires_human_review",
                "fraud_risk_level", "expected_document_count", "actual_document_count",
                "missing_documents", "annotation_path",
            ],
        )
        writer.writeheader()
        for s in primary_specs:
            ann_rel = f"data/annotations/{s['split']}/{s['claim_id']}.json"
            writer.writerow(
                {
                    "claim_id": s["claim_id"],
                    "split": s["split"],
                    "scenario": s["scenario"],
                    "scenario_category": s["scenario_category"],
                    "patient_id": s["patient"]["patient_id"],
                    "policy_id": s["policy"]["policy_id"],
                    "hospital_id": s["hospital"]["hospital_id"],
                    "stay_days": s["admission"]["stay_days"],
                    "bill_total": s["billing"]["printed_bill_total"],
                    "expected_eligible_amount": s["financial_reconciliation"]["expected_eligible_amount"],
                    "expected_deductions": s["financial_reconciliation"]["expected_deductions"],
                    "expected_payout": s["financial_reconciliation"]["expected_payout"],
                    "expected_outcome": s["ground_truth_outcome"]["expected_outcome"],
                    "requires_human_review": s["ground_truth_outcome"]["requires_human_review"],
                    "fraud_risk_level": s["ground_truth_outcome"]["fraud_risk_level"],
                    "expected_document_count": s["expected_document_count"],
                    "actual_document_count": len(s["documents"]),
                    "missing_documents": "|".join(s["missing_documents"]),
                    "annotation_path": ann_rel,
                }
            )

    with open(docs_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "document_id", "claim_id", "split", "scenario",
                "document_type", "document_subtype", "filename", "relative_path",
                "render_mode", "scan_profile", "layout_variant",
                "file_size_bytes", "sha256", "is_duplicate_copy",
            ],
        )
        writer.writeheader()
        for s in primary_specs:
            for d in s["documents"]:
                writer.writerow(
                    {
                        "document_id": d["document_id"],
                        "claim_id": d["claim_id"],
                        "split": d["split"],
                        "scenario": s["scenario"],
                        "document_type": d["document_type"],
                        "document_subtype": d["document_subtype"],
                        "filename": d["filename"],
                        "relative_path": d["relative_path"],
                        "render_mode": d["render_mode"],
                        "scan_profile": d["scan_profile"],
                        "layout_variant": d["layout_variant"],
                        "file_size_bytes": d["file_size_bytes"],
                        "sha256": d["sha256"],
                        "is_duplicate_copy": d["is_duplicate_copy"],
                    }
                )

    summary = _build_summary_dict(completed_specs, seed)
    (manifests_dir / "dataset_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    return summary


def _build_summary_dict(specs: list[dict[str, Any]], seed: int) -> dict[str, Any]:
    primary = [s for s in specs if not s["is_case_study"]]
    case_studies = [s for s in specs if s["is_case_study"]]

    split_counts: dict[str, dict[str, int]] = {}
    scenario_counts: dict[str, int] = {}
    outcome_counts: dict[str, int] = {}
    render_counts: dict[str, int] = {}
    scan_counts: dict[str, int] = {}
    doc_type_counts: dict[str, int] = {}

    for s in primary:
        sp = s["split"]
        split_counts.setdefault(sp, {"claims": 0, "documents": 0})
        split_counts[sp]["claims"] += 1
        split_counts[sp]["documents"] += len(s["documents"])

        sc = s["scenario"]
        scenario_counts[sc] = scenario_counts.get(sc, 0) + 1
        oc = s["ground_truth_outcome"]["expected_outcome"]
        outcome_counts[oc] = outcome_counts.get(oc, 0) + 1

        for d in s["documents"]:
            rm = d["render_mode"]
            render_counts[rm] = render_counts.get(rm, 0) + 1
            sp_prof = d["scan_profile"]
            scan_counts[sp_prof] = scan_counts.get(sp_prof, 0) + 1
            dtp = d["document_type"]
            doc_type_counts[dtp] = doc_type_counts.get(dtp, 0) + 1

    return {
        "schema_version": SCHEMA_VERSION,
        "seed": seed,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "primary_claims_total": len(primary),
        "primary_documents_total": sum(len(s["documents"]) for s in primary),
        "case_studies": [
            {
                "claim_id": s["claim_id"],
                "document_count": len(s["documents"]),
                "scenario": s["scenario"],
                "expected_payout": s["financial_reconciliation"]["expected_payout"],
            }
            for s in case_studies
        ],
        "splits": split_counts,
        "scenario_counts": dict(sorted(scenario_counts.items())),
        "expected_outcome_counts": dict(sorted(outcome_counts.items())),
        "render_mode_counts": dict(sorted(render_counts.items())),
        "scan_profile_counts": dict(sorted(scan_counts.items())),
        "document_type_counts": dict(sorted(doc_type_counts.items())),
    }


if __name__ == "__main__":
    result = build_all()
    print(json.dumps(result, indent=2))
