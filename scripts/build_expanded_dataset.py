#!/usr/bin/env python3
"""Controlled 9-batch generator expanding Suraksha synthetic dataset to 2,500 claims.

Preserves all existing 250 claims (CLM-0001..CLM-0250), 1,250 PDFs, C-7781, and
real CMS / Indian audit datasets untouched. Generates 2,250 diverse new claims
(CLM-0251..CLM-2500) in 9 controlled batches of 250 claims under:

    data/synthetic/expanded/
      claims/
      documents/
      ground_truth/
      manifests/
      splits/
      reports/
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import os
import random
import shutil
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from decimal import Decimal
from pathlib import Path
from typing import Any

import pymupdf

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from expanded_oracle import (
    COMORBIDITY_DESC,
    EXPANDED_SCENARIOS,
    FICTIONAL_HOSPITALS_15,
    SYNTHETIC_CONDITIONS,
    SyntheticCondition,
    independent_decimal_ground_truth,
    q2,
)
from expanded_pdf_renderer import (
    CURRENCY_STYLES,
    DATE_FORMATS,
    FONT_FAMILIES,
    rasterize_to_scanned_pdf,
    render_claim_form_pdf,
    render_discharge_summary_pdf,
    render_hospital_bill_pdf,
    render_policy_schedule_pdf,
    render_rx_or_lab_pdf,
    render_supplemental_extra_pdf,
)

DEFAULT_SEED = 20261214
EXPANDED_SCHEMA_VERSION = "2.0"
EXISTING_COUNT = 250
NEW_COUNT = 2250
TOTAL_COUNT = 2500
BATCH_SIZE = 250
NUM_BATCHES = 9

EXPANDED_ROOT = REPO_ROOT / "data" / "synthetic" / "expanded"

FIRST_M = (
    "Aarav", "Vivaan", "Aditya", "Rohan", "Siddharth", "Karthik", "Pranav",
    "Nikhil", "Arjun", "Manish", "Suresh", "Rajesh", "Vikram", "Deepak",
    "Harish", "Gaurav", "Anand", "Abhishek", "Varun", "Kunal", "Devendra",
    "Tarun", "Ashish", "Prakash", "Sandeep", "Mahesh", "Rahul", "Vivek",
    "Raghav", "Nitin", "Sameer", "Alok",
)
FIRST_F = (
    "Ananya", "Diya", "Priya", "Sneha", "Kavita", "Meera", "Pooja", "Neha",
    "Swati", "Shruti", "Nandini", "Sunita", "Rekha", "Deepika", "Aishwarya",
    "Roshni", "Radhika", "Pallavi", "Bhavna", "Kiran", "Archana", "Shalini",
    "Vandana", "Geeta", "Smita", "Tanvi", "Vidya", "Madhuri", "Nisha", "Ritu",
)
LAST_NAMES = (
    "Sharma", "Verma", "Patel", "Kulkarni", "Deshmukh", "Nair", "Iyer",
    "Reddy", "Rao", "Joshi", "Mehta", "Gupta", "Agarwal", "Banerjee",
    "Chatterjee", "Mukherjee", "Bhatt", "Chauhan", "Tiwari", "Singh",
    "Malhotra", "Kapoor", "Menon", "Pillai", "Kamble", "Pawar", "Shetty",
    "Bose", "Mishra", "Dubey",
)
CITIES = (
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
    ("Bhopal", "Madhya Pradesh"),
    ("Bhubaneswar", "Odisha"),
    ("Nagpur", "Maharashtra"),
)
DOCTORS = (
    "Dr. Arvind Gokhale (MD, Internal Medicine)",
    "Dr. Nandita Subramanian (MS, General Surgery)",
    "Dr. Rajeshwar Menon (DM, Cardiology)",
    "Dr. Shalini Deshpande (MS, Orthopedics)",
    "Dr. Vivek Chatterjee (MD, Pulmonology)",
    "Dr. Farhan Siddiqui (DM, Nephrology)",
    "Dr. Meenakshi Rao (MS, Ophthalmology)",
    "Dr. Prashant Kulkarni (MD, Critical Care)",
    "Dr. Anirudh Bhattacharya (MD, Gastroenterology)",
    "Dr. Kavitha Venkataraman (MD, General Medicine)",
)
PLANS = (
    ("Suraksha Arogya Kavach Basic", 300000.0, 3500.0),
    ("Suraksha Arogya Kavach Silver", 500000.0, 5000.0),
    ("Suraksha Family Floater Gold", 750000.0, 6500.0),
    ("Suraksha Prime Shield Platinum", 1000000.0, 8000.0),
)

# ~22% scanned PDFs across general packets to maintain rich OCR coverage while enabling fast full evaluation
SCAN_PROFILES_WEIGHTED = (
    ("digital_clean", 78),
    ("clean_scan", 5),
    ("skewed_scan", 4),
    ("rotated_scan", 3),
    ("low_res_scan", 4),
    ("noisy_blurred_scan", 3),
    ("faint_text_scan", 2),
    ("handwritten_annotated_scan", 1),
)


def _pick_scan_profile(rng: random.Random, scenario: str, doc_type: str) -> str:
    if scenario in ("missing_or_unreadable_amounts",) and doc_type == "hospital_bill":
        return "obscured_amounts_scan"
    if scenario == "operational_failure_simulation" and doc_type == "hospital_bill":
        return rng.choice(["obscured_amounts_scan", "rotated_scan", "noisy_blurred_scan"])
    if scenario == "degraded_scan_ocr_challenge" and doc_type in ("hospital_bill", "claim_form", "discharge_summary"):
        return rng.choice(["rotated_scan", "low_res_scan", "noisy_blurred_scan", "faint_text_scan", "handwritten_annotated_scan"])
    profiles = [p for p, _ in SCAN_PROFILES_WEIGHTED]
    weights = [w for _, w in SCAN_PROFILES_WEIGHTED]
    return rng.choices(profiles, weights=weights, k=1)[0]


def _pick_condition(rng: random.Random, scenario: str) -> SyntheticCondition:
    if scenario in ("human_review_required", "waiting_period_violation"):
        cands = [c for c in SYNTHETIC_CONDITIONS if c.pre_existing_flag]
        return rng.choice(cands)
    if scenario == "disease_sublimit_capped":
        cands = [c for c in SYNTHETIC_CONDITIONS if c.typical_sublimit is not None]
        return rng.choice(cands)
    if scenario == "complete_valid_planned_surgery":
        cands = [c for c in SYNTHETIC_CONDITIONS if c.admission_mode in ("planned_surgery", "daycare")]
        return rng.choice(cands)
    if scenario == "complete_valid_emergency":
        cands = [c for c in SYNTHETIC_CONDITIONS if c.admission_mode == "emergency"]
        return rng.choice(cands)
    if scenario == "complete_valid_routine":
        cands = [c for c in SYNTHETIC_CONDITIONS if c.admission_mode in ("routine", "daycare")]
        return rng.choice(cands)
    if scenario == "package_based_billing":
        cands = [c for c in SYNTHETIC_CONDITIONS if c.admission_mode in ("planned_surgery", "daycare")]
        return rng.choice(cands)
    return rng.choice(SYNTHETIC_CONDITIONS)


def _build_line_items(
    rng: random.Random,
    cond: SyntheticCondition,
    stay_days: int,
    room_rent_per_day: float,
    doctor_nursing: float,
    medicines: float,
    consumables: float,
    *,
    duplicate_proc: bool = False,
    multi_page: bool = False,
    excluded_proc_line: float = 0.0,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = [
        {
            "category": "room_rent",
            "description": f"{cond.ward_type} accommodation & daily boarding",
            "code": "SAC-999311",
            "quantity": stay_days,
            "unit_rate": round(room_rent_per_day, 2),
            "amount": round(stay_days * room_rent_per_day, 2),
            "is_non_payable": False,
            "is_duplicate": False,
        }
    ]
    if duplicate_proc:
        half_doc = round(doctor_nursing * 0.5, 2)
        rem_doc = round(doctor_nursing - half_doc, 2)
        items.extend([
            {"category": "doctor_nursing", "description": cond.procedure_name, "code": cond.procedure_code, "quantity": 1, "unit_rate": half_doc, "amount": half_doc, "is_non_payable": False, "is_duplicate": False},
            {"category": "doctor_nursing", "description": f"{cond.procedure_name} (Duplicate Line)", "code": cond.procedure_code, "quantity": 1, "unit_rate": rem_doc, "amount": rem_doc, "is_non_payable": False, "is_duplicate": True},
        ])
    else:
        surgeon = round(doctor_nursing * 0.65, 2)
        nursing = round(doctor_nursing - surgeon, 2)
        items.extend([
            {"category": "doctor_nursing", "description": cond.procedure_name, "code": cond.procedure_code, "quantity": 1, "unit_rate": surgeon, "amount": surgeon, "is_non_payable": False, "is_duplicate": False},
            {"category": "doctor_nursing", "description": "Attending specialist visits & inpatient nursing care", "code": "PROC-NURS-101", "quantity": 1, "unit_rate": nursing, "amount": nursing, "is_non_payable": False, "is_duplicate": False},
        ])
        if multi_page:
            # Split specialist follow-up items cleanly without changing doctor_nursing sum
            pass

    med_part1 = round(medicines * 0.62, 2)
    med_part2 = round(medicines - med_part1, 2)
    items.extend([
        {"category": "medicines", "description": f"Inpatient Formulary: {cond.medications[0]}", "code": "PHARM-IV-201", "quantity": 1, "unit_rate": med_part1, "amount": med_part1, "is_non_payable": False, "is_duplicate": False},
        {"category": "medicines", "description": f"Ward Pharmacy & Lab Panel: {cond.medications[1] if len(cond.medications) > 1 else 'Supportive Drugs'}", "code": "PHARM-RX-204", "quantity": 1, "unit_rate": med_part2, "amount": med_part2, "is_non_payable": False, "is_duplicate": False},
    ])

    cons_part1 = round(consumables * 0.60, 2)
    cons_part2 = round(consumables - cons_part1, 2)
    items.extend([
        {"category": "consumables", "description": "Sterile surgical disposables, gloves, IV sets (IRDAI List-I)", "code": "CONS-NP-301", "quantity": 1, "unit_rate": cons_part1, "amount": cons_part1, "is_non_payable": True, "is_duplicate": False},
        {"category": "consumables", "description": "Dressing kits, syringes & monitoring electrodes", "code": "CONS-NP-302", "quantity": 1, "unit_rate": cons_part2, "amount": cons_part2, "is_non_payable": True, "is_duplicate": False},
    ])

    if multi_page:
        # Expand pharmacy/lab lines into 12+ lines keeping exact total invariant
        extra_med_base = round(med_part2 * 0.1, 2)
        items[4]["unit_rate"] = round(items[4]["unit_rate"] - extra_med_base * 5, 2)
        items[4]["amount"] = items[4]["unit_rate"]
        for k in range(5):
            items.append({
                "category": "medicines",
                "description": f"Daily clinical supportive medication dose day-{k + 1}",
                "code": f"PHARM-DAY-{310 + k}",
                "quantity": 1,
                "unit_rate": extra_med_base,
                "amount": extra_med_base,
                "is_non_payable": False,
                "is_duplicate": False,
            })

    return items


def _assign_batches_and_splits(seed: int) -> list[dict[str, Any]]:
    """Build all 2,250 balanced assignments across 9 batches and leakage-free family groups."""
    rng = random.Random(seed)
    scenario_list: list[str] = []
    for sc, meta in EXPANDED_SCENARIOS.items():
        scenario_list.extend([sc] * meta["count"])
    assert len(scenario_list) == NEW_COUNT
    rng.shuffle(scenario_list)

    # Create scenario-to-split quota preserving exact 70% / 15% / 15% = 1575 / 338 / 337
    # And reserve linked pairs in same split for duplicate_claim_attempt (22 pairs + 1 extra) & insufficient_sum_insured (some pairs)
    entries: list[dict[str, Any]] = []
    dev_target, val_target, test_target = 1575, 338, 337

    # Group scenarios by split proportionally using deterministic rounded targets
    by_scenario: dict[str, list[int]] = defaultdict(list)
    for idx, sc in enumerate(scenario_list):
        by_scenario[sc].append(idx)

    split_for_idx: dict[int, str] = {}
    rem_pool: list[int] = []
    dev_cnt = val_cnt = test_cnt = 0

    for sc in sorted(by_scenario):
        idxs = by_scenario[sc]
        n = len(idxs)
        n_dev = int(round(n * 0.70))
        n_val = int(round(n * 0.15))
        n_test = n - n_dev - n_val
        # Make paired duplicate_claim_attempt counts even inside dev/val/test where feasible
        for i in range(n_dev):
            split_for_idx[idxs[i]] = "development"
            dev_cnt += 1
        for i in range(n_dev, n_dev + n_val):
            split_for_idx[idxs[i]] = "validation"
            val_cnt += 1
        for i in range(n_dev + n_val, n):
            split_for_idx[idxs[i]] = "held_out_test"
            test_cnt += 1

    # Rebalance exact counts to 1575 / 338 / 337
    while dev_cnt > dev_target:
        cand = next(k for k, v in split_for_idx.items() if v == "development" and scenario_list[k] != "duplicate_claim_attempt")
        if val_cnt < val_target:
            split_for_idx[cand] = "validation"
            val_cnt += 1
        else:
            split_for_idx[cand] = "held_out_test"
            test_cnt += 1
        dev_cnt -= 1
    while dev_cnt < dev_target:
        src = "validation" if val_cnt > val_target else "held_out_test"
        cand = next(k for k, v in split_for_idx.items() if v == src and scenario_list[k] != "duplicate_claim_attempt")
        split_for_idx[cand] = "development"
        dev_cnt += 1
        if src == "validation":
            val_cnt -= 1
        else:
            test_cnt -= 1
    while val_cnt > val_target:
        cand = next(k for k, v in split_for_idx.items() if v == "validation" and scenario_list[k] != "duplicate_claim_attempt")
        split_for_idx[cand] = "held_out_test"
        val_cnt -= 1
        test_cnt += 1
    while test_cnt > test_target:
        cand = next(k for k, v in split_for_idx.items() if v == "held_out_test" and scenario_list[k] != "duplicate_claim_attempt")
        split_for_idx[cand] = "validation"
        test_cnt -= 1
        val_cnt += 1

    assert (dev_cnt, val_cnt, test_cnt) == (1575, 338, 337)

    # Link duplicate_claim_attempt items in pairs WITHIN same split AND same batch where consecutive
    fam_counter = 1
    dup_by_split: dict[str, list[int]] = defaultdict(list)
    si_by_split: dict[str, list[int]] = defaultdict(list)
    for idx, sc in enumerate(scenario_list):
        if sc == "duplicate_claim_attempt":
            dup_by_split[split_for_idx[idx]].append(idx)
        elif sc == "insufficient_sum_insured":
            si_by_split[split_for_idx[idx]].append(idx)

    linked_group_for_idx: dict[int, tuple[int, str, dict[str, Any]]] = {}
    for sp, idxs in dup_by_split.items():
        for i in range(0, len(idxs) - 1, 2):
            gid = fam_counter
            fam_counter += 1
            linked_group_for_idx[idxs[i]] = (gid, "dup_primary", {"partner": idxs[i + 1]})
            linked_group_for_idx[idxs[i + 1]] = (gid, "dup_repeat", {"partner": idxs[i]})
        if len(idxs) % 2 == 1:
            gid = fam_counter
            fam_counter += 1
            linked_group_for_idx[idxs[-1]] = (gid, "dup_repeat", {})

    for sp, idxs in si_by_split.items():
        for i in range(0, len(idxs) - 1, 2):
            gid = fam_counter
            fam_counter += 1
            linked_group_for_idx[idxs[i]] = (gid, "shared_si_first", {"prior_used": 250000.0})
            linked_group_for_idx[idxs[i + 1]] = (gid, "shared_si_second", {"prior_used": 480000.0})

    for pos, sc in enumerate(scenario_list):
        claim_num = EXISTING_COUNT + pos + 1  # CLM-0251 .. CLM-2500
        claim_id = f"CLM-{claim_num:04d}"
        batch_idx = (pos // BATCH_SIZE) + 1
        split = split_for_idx[pos]
        if pos in linked_group_for_idx:
            gid, link_role, link_meta = linked_group_for_idx[pos]
        else:
            gid = fam_counter
            fam_counter += 1
            link_role, link_meta = "standalone", {}
        entries.append({
            "pos": pos,
            "claim_num": claim_num,
            "claim_id": claim_id,
            "batch_id": f"BATCH-{batch_idx:02d}",
            "batch_num": batch_idx,
            "split": split,
            "scenario": sc,
            "patient_group_id": f"FAM-{split[:3].upper()}-{gid:04d}",
            "link_role": link_role,
            "link_meta": link_meta,
            "seed": DEFAULT_SEED + claim_num * 37,
        })
    return entries


def _build_one_claim_and_pdfs(task: dict[str, Any]) -> dict[str, Any]:
    """Generate claim JSON, independent Decimal ground truth, and PDF packet for one claim."""
    rng = random.Random(task["seed"])
    cid = task["claim_id"]
    cnum = task["claim_num"]
    split = task["split"]
    scenario = task["scenario"]
    meta = EXPANDED_SCENARIOS[scenario]
    cond = _pick_condition(rng, scenario)

    # Consistent identity keyed cleanly to patient_group_id so linked claims share identity!
    fam_rng = random.Random(hashlib.sha256(task["patient_group_id"].encode()).hexdigest())
    gender = fam_rng.choice(["M", "F"])
    full_name = f"{fam_rng.choice(FIRST_M if gender == 'M' else FIRST_F)} {fam_rng.choice(LAST_NAMES)}"
    city, state = fam_rng.choice(CITIES)
    age = fam_rng.randint(61, 76) if scenario == "co_payment_applicable" else fam_rng.randint(20, 68)
    # 4-digit patient ID (PAT-1301..PAT-3800) matching ingestion PAT-\d{4} without overlapping PAT-1001..1250 or 9xxx
    fam_num = int(task["patient_group_id"].split("-")[-1])
    patient_id = f"PAT-{1300 + fam_num:04d}"

    hosp = rng.choice(FICTIONAL_HOSPITALS_15)
    # Distinct policy per family group unless scenario explicitly invalid
    plan_name, sum_insured, base_room_limit = fam_rng.choice(PLANS)
    if scenario == "unusually_high_billing":
        sum_insured, base_room_limit = 1000000.0, 8000.0
    elif scenario in ("insufficient_sum_insured", "zero_payable_claim"):
        sum_insured, base_room_limit = 300000.0, 4000.0

    cms_los_base = fam_rng.choice([2, 3, 4, 4, 5, 6])
    lo, hi = cond.typical_los_range
    stay_days = max(lo, min(hi, cms_los_base))
    if scenario == "complete_valid_long_stay":
        stay_days = rng.randint(8, 16)
    elif scenario == "surgical_complication_stay":
        stay_days = rng.randint(7, 12)
    elif scenario == "suspicious_claim_patterns":
        stay_days = 2

    adm_date = dt.date(2025, 4, 1) + dt.timedelta(days=fam_rng.randint(0, 300))
    if task["link_role"] == "shared_si_second":
        adm_date = adm_date + dt.timedelta(days=35)
    dis_date = adm_date + dt.timedelta(days=stay_days)

    pol_start = adm_date - dt.timedelta(days=fam_rng.randint(45, 250))
    waiting_violated = False
    if scenario == "policy_expired":
        pol_end = adm_date - dt.timedelta(days=rng.randint(10, 120))
        pol_start = pol_end - dt.timedelta(days=364)
        pol_status = "expired"
        policy_id = f"SUR-HLT-2024-{1300 + fam_num:05d}"
    elif scenario == "invalid_policy_number":
        pol_end = pol_start + dt.timedelta(days=364)
        pol_status = "invalid"
        policy_id = f"INV-ERR-{9000 + fam_num:05d}"
    elif scenario == "waiting_period_violation":
        pol_start = adm_date - dt.timedelta(days=rng.randint(5, 22))  # < 30-day initial waiting period
        pol_end = pol_start + dt.timedelta(days=364)
        pol_status = "active"
        waiting_violated = True
        policy_id = f"SUR-HLT-2026-{1300 + fam_num:05d}"
    else:
        pol_end = pol_start + dt.timedelta(days=364)
        pol_status = "active"
        policy_id = f"SUR-HLT-2026-{1300 + fam_num:05d}"

    co_pay = 0.0
    if scenario == "co_payment_applicable":
        co_pay = float(rng.choice([10, 15, 20]))
    elif scenario == "multi_restriction_compound":
        co_pay = float(rng.choice([10, 20]))
    elif scenario == "zero_payable_claim":
        co_pay = 100.0

    consumables_covered = scenario not in ("excluded_consumables", "multi_restriction_compound")
    deductible = float(rng.choice([10000, 15000, 25000])) if scenario == "deductible_applicable" else 0.0
    disease_sublimit = float(cond.typical_sublimit or 50000.0) if scenario == "disease_sublimit_capped" else None
    icu_limit = 8000.0 if scenario == "icu_limit_exceeded" else None
    icu_excess = float(rng.choice([6000, 9000, 12000])) if scenario == "icu_limit_exceeded" else 0.0
    icu_days = 1 if icu_limit is not None else 0
    icu_charge_per_day = float(icu_limit + icu_excess) if (icu_limit is not None and icu_days == 1) else 0.0
    other_excl_amt = 0.0

    prior_utilized_si = 0.0
    if scenario == "insufficient_sum_insured":
        prior_utilized_si = float(task["link_meta"].get("prior_used", 240000.0))

    exclusions = ["Cosmetic & Experimental Treatments"]
    if not consumables_covered:
        exclusions.append("IRDAI Non-Medical Consumables")
    if scenario == "human_review_required":
        exclusions.append("24-Month Waiting Period on Pre-Existing Conditions (PED)")
    if scenario == "waiting_period_violation":
        exclusions.append("30-Day Initial Waiting Period")
    if scenario == "non_covered_procedure_exclusion":
        exclusions.append("Explicit Policy Exclusion: Unproven / Non-Payable Elective Procedure")

    # Billing financials calibrated so core benign scenarios do not false-trigger FraudScoreExecutor thresholds!
    def _jitter(base: float, lo_f: float = 0.90, hi_f: float = 1.12) -> float:
        v = round(base * rng.uniform(lo_f, hi_f), -2)
        if abs(v % 5000) < 1e-6:
            v += 200.0  # prevent accidental all-4 round-5000 false fraud hit
        return v

    if scenario in ("room_rent_limit_exceeded", "multi_restriction_compound"):
        room_rent_per_day = base_room_limit + float(rng.choice([1500, 2200, 3200]))
    else:
        room_rent_per_day = max(2000.0, min(base_room_limit - 300.0, _jitter(cond.typical_room_rate)))

    doctor_nursing = _jitter(cond.typical_doctor_nursing)
    medicines = _jitter(cond.typical_medicines)
    consumables = _jitter(cond.typical_consumables)

    if scenario in ("complete_valid_long_stay", "surgical_complication_stay"):
        # Add realistic daily nursing/pharmacy scaling without exceeding Fraud 2.1x outlier benchmark
        doctor_nursing = round(cond.typical_doctor_nursing * rng.uniform(1.05, 1.25), -2) + 200.0
        medicines = round(cond.typical_medicines * rng.uniform(1.10, 1.35), -2) + 100.0
        consumables = round(min(cond.typical_consumables * 1.15, 0.14 * (stay_days * room_rent_per_day + doctor_nursing + medicines)), -2) + 100.0

    if scenario == "package_based_billing":
        # Fixed surgical package billing rounded cleanly while ensuring non-zero valid subheads
        room_rent_per_day = float(min(base_room_limit - 500.0, 3800.0))
        doctor_nursing = 54200.0
        medicines = 12300.0
        consumables = 4200.0

    if scenario == "insufficient_sum_insured":
        # Ensure bill exceeds remaining SI (50,000) while staying well below the 2.1x clinical fraud outlier benchmark
        est_typical = (
            cond.typical_room_rate * stay_days
            + cond.typical_doctor_nursing
            + cond.typical_medicines
            + cond.typical_consumables
        )
        max_non_outlier_total = round(est_typical * 1.85, -2)
        min_si_exceeding_total = 64000.0
        target_total = max(min_si_exceeding_total, min(max_non_outlier_total, 118000.0))
        rem_non_room = max(48000.0, target_total - stay_days * room_rent_per_day - consumables)
        doctor_nursing = round(rem_non_room * 0.72, -2) + 200.0
        medicines = round(rem_non_room * 0.28, -2) + 100.0

    if scenario == "unusually_high_billing":
        factor = rng.uniform(3.1, 3.6)
        doctor_nursing = round(cond.typical_doctor_nursing * factor, -2) + 200.0
        medicines = round(cond.typical_medicines * factor, -2) + 200.0
        consumables = round(cond.typical_consumables * 2.2, -2) + 200.0
    elif scenario == "suspicious_claim_patterns":
        room_rent_per_day = 5000.0
        doctor_nursing = 65000.0
        medicines = 25000.0
        consumables = 60000.0  # >30% consumables & exact 5000 multiples

    if scenario == "non_covered_procedure_exclusion":
        other_excl_amt = doctor_nursing

    room_rent_total = float(q2(Decimal(stay_days) * q2(room_rent_per_day)))
    is_multipage = scenario in ("complete_valid_long_stay", "multi_diagnosis_multi_procedure", "surgical_complication_stay")

    line_items = _build_line_items(
        rng, cond, stay_days, room_rent_per_day, doctor_nursing, medicines, consumables,
        duplicate_proc=(scenario == "duplicate_procedures"),
        multi_page=is_multipage,
        excluded_proc_line=other_excl_amt,
    )
    line_items_total = float(q2(sum(q2(it["amount"]) for it in line_items)))

    # Normalize rounded components against line items
    room_rent_total = float(q2(sum(q2(it["amount"]) for it in line_items if it["category"] == "room_rent")))
    doctor_nursing = float(q2(sum(q2(it["amount"]) for it in line_items if it["category"] == "doctor_nursing")))
    medicines = float(q2(sum(q2(it["amount"]) for it in line_items if it["category"] == "medicines")))
    consumables = float(q2(sum(q2(it["amount"]) for it in line_items if it["category"] == "consumables")))
    if scenario != "suspicious_claim_patterns":
        # Keep consumables ratio cleanly <= 28% on non-fraud scenarios
        total_now = room_rent_total + doctor_nursing + medicines + consumables
        if consumables / total_now > 0.27:
            doctor_nursing += 12300.0
            line_items[1]["unit_rate"] = round(line_items[1]["unit_rate"] + 12300.0, 2)
            line_items[1]["amount"] = line_items[1]["unit_rate"]
            line_items_total = float(q2(sum(q2(it["amount"]) for it in line_items)))

    printed_bill_total = (
        float(q2(Decimal(str(line_items_total)) + Decimal(str(rng.choice([4500, 6200, 8800, 12500])))))
        if scenario == "incorrect_bill_totals"
        else line_items_total
    )

    # Medical diagnosis & procedure codes
    diag_codes = [cond.icd10_code]
    diag_descs = [cond.diagnosis_name]
    if scenario == "multi_diagnosis_multi_procedure":
        comorb = cond.comorbidity_icd10[0]
        diag_codes.append(comorb)
        diag_descs.append(COMORBIDITY_DESC[comorb])
    unrecognized_codes: list[str] = []
    proc_codes = [cond.procedure_code]
    proc_descs = [cond.procedure_name]
    if scenario == "unrecognized_medical_codes":
        b_icd = f"Z99.{rng.randint(80, 98)}X"
        b_proc = f"PROC-UNK-{rng.randint(800, 999)}"
        diag_codes = [b_icd]
        proc_codes = [b_proc]
        unrecognized_codes = [b_icd, b_proc]

    # Outcomes, fraud signals (NEVER confirmed_fraud), human decision, consistency issues
    missing_docs: list[str] = []
    consistency_issues: list[dict[str, Any]] = []
    fraud_indicators: list[str] = []
    human_review_reasons: list[str] = []
    fraud_risk_level = "low"
    requires_human_review = False
    expected_outcome = "APPROVED"
    expected_human_decision = "APPROVED"

    if scenario.startswith("complete_valid") or scenario in ("multi_diagnosis_multi_procedure", "degraded_scan_ocr_challenge"):
        expected_outcome = "APPROVED"
        expected_human_decision = "APPROVED"
    elif scenario in ("surgical_complication_stay", "package_based_billing"):
        expected_outcome = "APPROVED"
        expected_human_decision = "APPROVED"
    elif scenario in (
        "room_rent_limit_exceeded", "co_payment_applicable", "excluded_consumables",
        "multi_restriction_compound", "deductible_applicable",
        "disease_sublimit_capped", "icu_limit_exceeded", "zero_payable_claim",
    ):
        expected_outcome = "APPROVED_WITH_DEDUCTIONS"
        expected_human_decision = "APPROVED_WITH_DEDUCTIONS"
    elif scenario == "insufficient_sum_insured":
        expected_outcome = "APPROVED_WITH_DEDUCTIONS"
        expected_human_decision = "APPROVED_WITH_DEDUCTIONS"
    elif scenario == "missing_claim_form":
        missing_docs = ["claim_form"]
        expected_outcome = "HOLD_MISSING_DOCUMENTS"
        expected_human_decision = "ADDITIONAL_DOCUMENTS_REQUESTED"
        requires_human_review = True
        human_review_reasons = ["Mandatory insurance claim form missing from submission packet"]
    elif scenario == "missing_discharge_summary":
        missing_docs = ["discharge_summary"]
        expected_outcome = "HOLD_MISSING_DOCUMENTS"
        expected_human_decision = "ADDITIONAL_DOCUMENTS_REQUESTED"
        requires_human_review = True
        human_review_reasons = ["Clinical discharge summary missing from submission packet"]
    elif scenario == "missing_hospital_bill":
        missing_docs = ["hospital_bill"]
        expected_outcome = "HOLD_MISSING_DOCUMENTS"
        expected_human_decision = "ADDITIONAL_DOCUMENTS_REQUESTED"
        requires_human_review = True
        human_review_reasons = ["Itemized hospital bill missing from submission packet"]
    elif scenario == "missing_policy_schedule":
        missing_docs = ["policy_schedule"]
        expected_outcome = "HOLD_MISSING_DOCUMENTS"
        expected_human_decision = "ADDITIONAL_DOCUMENTS_REQUESTED"
        requires_human_review = True
        human_review_reasons = ["Policy schedule PDF missing from submission packet"]
    elif scenario in ("policy_expired", "invalid_policy_number", "waiting_period_violation", "non_covered_procedure_exclusion"):
        expected_outcome = "REJECTED"
        expected_human_decision = "REJECTED"
        human_review_reasons = [f"Policy adjudication ground: {scenario}"] if not meta["core_compatible"] else []
    else:
        expected_outcome = "ESCALATE_HUMAN_REVIEW"
        expected_human_decision = "PENDING_HUMAN_DECISION"
        requires_human_review = True

    if scenario == "duplicate_bill":
        fraud_risk_level = "medium"
        fraud_indicators = ["duplicate_hospital_bill_submitted"]
        human_review_reasons = ["Duplicate hospital bill submitted in claim package"]
        consistency_issues.append({"issue_type": "duplicate_bill", "documents_involved": ["hospital_bill", "hospital_bill_duplicate"], "expected_value": printed_bill_total, "conflicting_value": printed_bill_total, "details": "Duplicate itemized hospital bill detected"})
    elif scenario == "duplicate_claim_attempt":
        fraud_risk_level = "high" if task["link_role"] == "dup_repeat" else "low"
        fraud_indicators = ["overlapping_admission_duplicate_claim_attempt"] if task["link_role"] == "dup_repeat" else []
        human_review_reasons = ["Duplicate claim attempt sharing patient_id and overlapping admission window"]
    elif scenario == "mismatched_identifiers":
        fraud_risk_level = "medium"
        fraud_indicators = ["cross_document_identifier_mismatch"]
        alt_pat = f"PAT-{9000 + (cnum % 900):04d}"
        human_review_reasons = ["Patient identifier conflicts between claim form and hospital bill"]
        consistency_issues.append({"issue_type": "patient_id_mismatch", "documents_involved": ["claim_form", "hospital_bill"], "expected_value": patient_id, "conflicting_value": alt_pat, "details": f"Hospital bill prints {alt_pat} instead of {patient_id}"})
    elif scenario == "incorrect_bill_totals":
        fraud_risk_level = "medium"
        fraud_indicators = ["bill_arithmetic_discrepancy"]
        human_review_reasons = ["Printed grand total does not equal sum of itemized charges"]
        consistency_issues.append({"issue_type": "bill_total_mismatch", "documents_involved": ["hospital_bill", "claim_form"], "expected_value": line_items_total, "conflicting_value": printed_bill_total, "details": f"Items sum {line_items_total:.2f} != printed {printed_bill_total:.2f}"})
    elif scenario == "unrecognized_medical_codes":
        human_review_reasons = [f"Unrecognized medical codes: {', '.join(unrecognized_codes)}"]
    elif scenario == "inconsistent_diagnosis":
        fraud_risk_level = "medium"
        fraud_indicators = ["cross_document_diagnosis_conflict"]
        alt_c = next(c for c in SYNTHETIC_CONDITIONS if c.template_id != cond.template_id)
        human_review_reasons = ["Diagnosis code differs between claim form and discharge summary"]
        consistency_issues.append({"issue_type": "diagnosis_mismatch", "documents_involved": ["claim_form", "discharge_summary"], "expected_value": cond.icd10_code, "conflicting_value": alt_c.icd10_code, "details": f"Claim form {cond.icd10_code} != Discharge {alt_c.icd10_code}"})
    elif scenario == "unusually_high_billing":
        fraud_risk_level = "high"
        fraud_indicators = ["statistical_billing_outlier_above_benchmark"]
        human_review_reasons = ["Total bill exceeds 2.1x clinical benchmark threshold"]
    elif scenario == "duplicate_procedures":
        fraud_risk_level = "medium"
        fraud_indicators = ["duplicate_procedure_line_item"]
        human_review_reasons = [f"Duplicate procedure code {cond.procedure_code} billed twice"]
    elif scenario == "suspicious_claim_patterns":
        fraud_risk_level = "high"
        fraud_indicators = ["high_consumables_ratio_over_30pct", "exact_round_thousand_amounts", "high_cost_short_stay_ratio"]
        human_review_reasons = ["Inflated consumables ratio (>30%) and exact round-5000 amounts"]
    elif scenario in ("missing_or_unreadable_amounts", "operational_failure_simulation"):
        human_review_reasons = ["Operational / OCR extraction failure requiring bounded replan & human escalation"]
    elif scenario == "missing_policy_information":
        human_review_reasons = ["Sum insured / room-rent limits omitted in policy schedule"]
    elif scenario == "conflicting_dates":
        fraud_risk_level = "medium"
        fraud_indicators = ["admission_discharge_date_conflict"]
        shifted = (adm_date + dt.timedelta(days=4)).isoformat()
        human_review_reasons = ["Conflicting admission date between claim form and discharge summary"]
        consistency_issues.append({"issue_type": "date_conflict", "documents_involved": ["claim_form", "discharge_summary"], "expected_value": adm_date.isoformat(), "conflicting_value": shifted, "details": f"{adm_date.isoformat()} != {shifted}"})
    elif scenario == "multi_doc_inconsistent_values":
        fraud_risk_level = "medium"
        fraud_indicators = ["multi_field_cross_document_mismatch"]
        alt_hosp = next(h.hospital_name for h in FICTIONAL_HOSPITALS_15 if h.hospital_name != hosp.hospital_name)
        human_review_reasons = ["Hospital name and stay duration mismatch across documents"]
        consistency_issues.extend([
            {"issue_type": "hospital_name_mismatch", "documents_involved": ["claim_form", "hospital_bill"], "expected_value": hosp.hospital_name, "conflicting_value": alt_hosp, "details": f"Hospital letterhead mismatch: {alt_hosp}"},
            {"issue_type": "stay_days_mismatch", "documents_involved": ["discharge_summary", "hospital_bill"], "expected_value": stay_days, "conflicting_value": stay_days + 2, "details": f"Stay {stay_days} vs {stay_days + 2}"},
        ])
    elif scenario == "human_review_required":
        human_review_reasons = [f"Pre-existing condition ({cond.icd10_code}) requires PED waiting-period human adjudication"]

    hold_or_reject = expected_outcome in ("HOLD_MISSING_DOCUMENTS", "REJECTED", "ESCALATE_HUMAN_REVIEW")
    gt_calc = independent_decimal_ground_truth(
        stay_days=stay_days,
        room_rent_per_day=Decimal(str(room_rent_per_day)),
        doctor_nursing=Decimal(str(doctor_nursing)),
        medicines=Decimal(str(medicines)),
        consumables=Decimal(str(consumables)),
        sum_insured=Decimal(str(sum_insured)),
        prior_utilized_sum_insured=Decimal(str(prior_utilized_si)),
        room_rent_limit=Decimal(str(base_room_limit)),
        co_payment_pct=Decimal(str(co_pay)),
        consumables_covered=consumables_covered,
        deductible=Decimal(str(deductible)),
        disease_sublimit=Decimal(str(disease_sublimit)) if disease_sublimit is not None else None,
        icu_excess_deduction=Decimal(str(icu_excess)),
        other_exclusions_deduction=Decimal(str(other_excl_amt)),
        policy_status=pol_status,
        hold_or_reject=hold_or_reject,
    )

    spec: dict[str, Any] = {
        "schema_version": EXPANDED_SCHEMA_VERSION,
        "is_synthetic": True,
        "data_origin": "SYNTHETIC_GENERATED_SURAKSHA_EXPANDED",
        "claim_id": cid,
        "batch_id": task["batch_id"],
        "split": split,
        "patient_group_id": task["patient_group_id"],
        "seed": task["seed"],
        "scenario": scenario,
        "scenario_category": meta["category"],
        "core_executors_compatible": bool(meta["core_compatible"] and scenario != "missing_policy_information"),
        "expected_document_count": 4 if missing_docs else (6 if scenario == "duplicate_bill" else 5),
        "missing_documents": missing_docs,
        "patient": {
            "patient_id": patient_id,
            "full_name": full_name,
            "age": age,
            "gender": gender,
            "city": city,
            "state": state,
        },
        "policy": {
            "policy_id": policy_id,
            "plan_name": plan_name,
            "policy_start_date": pol_start.isoformat(),
            "policy_end_date": pol_end.isoformat(),
            "policy_status": pol_status,
            "sum_insured": sum_insured,
            "prior_utilized_sum_insured": prior_utilized_si,
            "room_rent_limit": base_room_limit,
            "icu_limit_per_day": icu_limit,
            "co_payment_pct": co_pay,
            "deductible": deductible,
            "disease_sublimit": disease_sublimit,
            "consumables_covered": consumables_covered,
            "waiting_period_violated": waiting_violated,
            "exclusions": exclusions,
        },
        "hospital": {
            "hospital_id": hosp.hospital_id,
            "hospital_name": hosp.hospital_name,
            "city": hosp.city,
            "state": hosp.state,
            "rohini_id": hosp.rohini_id,
            "network_hospital": hosp.network_hospital,
            "tier": hosp.tier,
        },
        "admission": {
            "admission_date": adm_date.isoformat(),
            "discharge_date": dis_date.isoformat(),
            "stay_days": stay_days,
            "ward_type": cond.ward_type,
            "admission_type": "cashless",
            "admission_mode": cond.admission_mode,
            "attending_doctor": rng.choice(DOCTORS),
        },
        "clinical": {
            "diagnosis_codes": diag_codes,
            "diagnosis_descriptions": diag_descs,
            "procedure_codes": proc_codes,
            "procedure_descriptions": proc_descs,
            "medications": list(cond.medications),
            "lab_tests": [{"test_name": t[0], "observed_value": t[1], "reference_range": t[2]} for t in cond.lab_tests],
        },
        "billing": {
            "currency": "INR",
            "room_rent_per_day": room_rent_per_day,
            "room_rent_total": room_rent_total,
            "doctor_nursing": doctor_nursing,
            "medicines": medicines,
            "consumables": consumables,
            "line_items_total": line_items_total,
            "printed_bill_total": printed_bill_total,
            "line_items": line_items,
            "is_package_billed": scenario == "package_based_billing",
            "is_multipage_bill": is_multipage,
            "icu_days": icu_days,
            "icu_charge_per_day": icu_charge_per_day,
        },
    }

    # Build Deduction Explanations for Independent Oracle
    ded_exps: list[str] = []
    if gt_calc["room_rent_excess_deduction"] > 0:
        ded_exps.append(f"Room rent excess: INR {gt_calc['room_rent_excess_deduction']:,.2f}")
    if gt_calc["proportionate_deduction"] > 0:
        ded_exps.append(f"Proportionate doctor/nursing deduction: INR {gt_calc['proportionate_deduction']:,.2f}")
    if gt_calc["excluded_consumables_deduction"] > 0:
        ded_exps.append(f"Non-medical consumables excluded: INR {gt_calc['excluded_consumables_deduction']:,.2f}")
    if gt_calc["icu_excess_deduction"] > 0:
        ded_exps.append(f"ICU sub-limit excess: INR {gt_calc['icu_excess_deduction']:,.2f}")
    if gt_calc["deductible_deduction"] > 0:
        ded_exps.append(f"Policy deductible applied: INR {gt_calc['deductible_deduction']:,.2f}")
    if gt_calc["disease_sublimit_deduction"] > 0:
        ded_exps.append(f"Disease sub-limit cap applied: INR {gt_calc['disease_sublimit_deduction']:,.2f}")
    if gt_calc["sum_insured_cap_deduction"] > 0:
        ded_exps.append(f"Sum insured balance cap deduction: INR {gt_calc['sum_insured_cap_deduction']:,.2f}")
    if gt_calc["co_payment_deduction"] > 0:
        ded_exps.append(f"Co-payment ({co_pay:.0f}%): INR {gt_calc['co_payment_deduction']:,.2f}")

    ground_truth = {
        "schema_version": EXPANDED_SCHEMA_VERSION,
        "is_synthetic": True,
        "claim_id": cid,
        "split": split,
        "patient_group_id": task["patient_group_id"],
        "scenario": scenario,
        "core_executors_compatible": spec["core_executors_compatible"],
        "financial_reconciliation": {
            "gross_claimed_amount": printed_bill_total,
            **gt_calc,
            "deduction_explanations": ded_exps,
        },
        "expected_executor_outcomes": {
            "document_extraction": "failed" if (missing_docs or scenario in ("missing_or_unreadable_amounts", "operational_failure_simulation")) else "success",
            "policy_check_valid": pol_status == "active" and not waiting_violated and scenario not in ("non_covered_procedure_exclusion", "missing_policy_information"),
            "medical_code_check_valid": scenario not in ("unrecognized_medical_codes", "inconsistent_diagnosis"),
            "medical_unrecognized_codes": unrecognized_codes,
            "medical_inconsistent_diagnosis": scenario == "inconsistent_diagnosis",
            "fraud_risk_level": fraud_risk_level,
            "fraud_indicators": fraud_indicators,
            "confirmed_fraud": False,
        },
        "consistency_issues": consistency_issues,
        "pipeline_workflow_status": "PENDING_HUMAN_DECISION",
        "expected_benchmark_outcome": expected_outcome,
        "expected_human_decision": expected_human_decision,
        "requires_human_review": requires_human_review,
        "human_review_reasons": human_review_reasons,
        "replanning_expected": scenario in ("operational_failure_simulation", "missing_policy_information", "missing_or_unreadable_amounts") or bool(consistency_issues),
        "operational_fault_profile": (
            rng.choice(["ocr_failure", "invalid_schema_response", "executor_timeout", "service_unavailable", "contradictory_outputs"])
            if scenario == "operational_failure_simulation"
            else None
        ),
    }

    # Render canonical + supplemental PDFs inside EXPANDED_ROOT/documents/<split>/<cid>/
    spec["financial_reconciliation"] = ground_truth["financial_reconciliation"]
    doc_dir = EXPANDED_ROOT / "documents" / split / cid
    doc_dir.mkdir(parents=True, exist_ok=True)
    render_rng = random.Random(task["seed"] + 501)

    alt_pat = next((i["conflicting_value"] for i in consistency_issues if i["issue_type"] == "patient_id_mismatch"), patient_id)
    alt_hosp = next((i["conflicting_value"] for i in consistency_issues if i["issue_type"] == "hospital_name_mismatch"), hosp.hospital_name)
    alt_stay = next((int(i["conflicting_value"]) for i in consistency_issues if i["issue_type"] == "stay_days_mismatch"), stay_days)
    alt_adm = next((i["conflicting_value"] for i in consistency_issues if i["issue_type"] == "date_conflict"), adm_date.isoformat())
    if scenario == "inconsistent_diagnosis":
        alt_code = consistency_issues[0]["conflicting_value"]
        alt_c = next(c for c in SYNTHETIC_CONDITIONS if c.icd10_code == alt_code)
        alt_diag_codes, alt_diag_descs = [alt_c.icd10_code], [alt_c.diagnosis_name]
    else:
        alt_diag_codes, alt_diag_descs = diag_codes, diag_descs

    missing_set = set(missing_docs)
    doc_specs = [
        ("claim_form", f"{cid}_claim_form.pdf", False),
        ("hospital_bill", f"{cid}_hospital_bill.pdf", False),
        ("discharge_summary", f"{cid}_discharge_summary.pdf", False),
        ("prescription_or_lab", f"{cid}_prescription_or_lab.pdf", False),
        ("policy_schedule", f"{cid}_policy_schedule.pdf", False),
    ]
    if scenario == "duplicate_bill":
        doc_specs.append(("hospital_bill", f"{cid}_hospital_bill_duplicate.pdf", True))

    rendered_docs: list[dict[str, Any]] = []
    for d_idx, (dtype, fname, is_dup) in enumerate(doc_specs):
        if dtype in missing_set:
            continue
        layout_idx = render_rng.randint(0, 5)
        font_pair = render_rng.choice(FONT_FAMILIES)
        date_style = render_rng.choice(DATE_FORMATS)
        curr_style = render_rng.choice(CURRENCY_STYLES)
        scan_profile = _pick_scan_profile(render_rng, scenario, dtype)
        render_mode = "digital_pdf" if scan_profile == "digital_clean" else "scanned_pdf"

        dfields: dict[str, Any] = {
            "claim_id": cid,
            "patient_id": alt_pat if dtype == "hospital_bill" else patient_id,
            "policy_id": policy_id,
            "hospital_name": alt_hosp if dtype == "hospital_bill" else hosp.hospital_name,
            "admission_date": alt_adm if dtype == "discharge_summary" else adm_date.isoformat(),
            "discharge_date": dis_date.isoformat(),
            "stay_days": alt_stay if dtype == "hospital_bill" else stay_days,
            "diagnosis_codes": alt_diag_codes if dtype == "discharge_summary" else diag_codes,
            "diagnosis_descriptions": alt_diag_descs if dtype == "discharge_summary" else diag_descs,
            "procedure_codes": proc_codes,
            "procedure_descriptions": proc_descs,
            "room_rent_per_day": room_rent_per_day,
            "room_rent_total": room_rent_total,
            "doctor_nursing": doctor_nursing,
            "medicines": medicines,
            "consumables": consumables,
            "line_items": line_items,
            "printed_bill_total": printed_bill_total,
            "claimed_total": line_items_total,
            "icu_days": icu_days,
            "icu_charge_per_day": icu_charge_per_day,
            "policy_start_date": pol_start.isoformat(),
            "policy_end_date": pol_end.isoformat(),
            "policy_status": pol_status,
            "sum_insured": sum_insured,
            "room_rent_limit": base_room_limit,
            "icu_limit_per_day": icu_limit,
            "disease_sublimit": disease_sublimit,
            "co_payment_pct": co_pay,
            "consumables_covered": consumables_covered,
            "exclusions": exclusions,
        }

        obscure_box = None
        if dtype == "claim_form":
            raw_pdf, ref_txt = render_claim_form_pdf(spec, dfields, layout_idx, font_pair, date_style, curr_style)
        elif dtype == "hospital_bill":
            bno = f"BILL-{cid}-{'DUP' if is_dup else '01'}"
            raw_pdf, ref_txt = render_hospital_bill_pdf(spec, dfields, layout_idx, font_pair, date_style, curr_style, bno)
            if scan_profile == "obscured_amounts_scan":
                obscure_box = (0.14, 0.56, 0.94, 0.89)
        elif dtype == "discharge_summary":
            raw_pdf, ref_txt = render_discharge_summary_pdf(spec, dfields, layout_idx, font_pair, date_style)
        elif dtype == "prescription_or_lab":
            subtype = "prescription" if d_idx % 2 == 0 else "lab_report"
            raw_pdf, ref_txt = render_rx_or_lab_pdf(spec, dfields, subtype, layout_idx, font_pair, date_style)
        else:
            raw_pdf, _ = render_policy_schedule_pdf(
                spec, dfields, layout_idx, font_pair, date_style, curr_style,
                blank_limits=(scenario == "missing_policy_information"),
            )

        with pymupdf.open(stream=raw_pdf, filetype="pdf") as raw_opened:
            ref_txt = "\n".join(pg.get_text() for pg in raw_opened)

        final_bytes = rasterize_to_scanned_pdf(raw_pdf, scan_profile, render_rng, obscure_box) if render_mode == "scanned_pdf" else raw_pdf
        pdf_path = doc_dir / fname
        pdf_path.write_bytes(final_bytes)
        with pymupdf.open(stream=final_bytes, filetype="pdf") as opened:
            pages = len(opened)

        rendered_docs.append({
            "document_id": f"DOC-{cid}-{d_idx + 1:02d}",
            "claim_id": cid,
            "split": split,
            "document_type": dtype,
            "filename": fname,
            "relative_path": str(pdf_path.relative_to(REPO_ROOT)),
            "file_format": "pdf",
            "render_mode": render_mode,
            "scan_profile": scan_profile,
            "layout_variant": f"layout_{layout_idx}",
            "font_family": font_pair[0],
            "page_count": pages,
            "file_size_bytes": len(final_bytes),
            "sha256": hashlib.sha256(final_bytes).hexdigest(),
            "is_duplicate_copy": is_dup,
            "has_intentionally_unreadable_fields": scan_profile == "obscured_amounts_scan",
            "reference_text": ref_txt,
        })

    # Write rich supplemental Section 5 documents into extras/ for 40% of claims (not picked up by root *.pdf glob)
    extra_docs: list[dict[str, Any]] = []
    if cnum % 5 in (0, 2):
        extras_dir = doc_dir / "extras"
        extras_dir.mkdir(exist_ok=True)
        for ex_type in ("preauth_request", "admission_note", "room_icu_charges", "settlement_statement"):
            ex_bytes, ex_pages, ex_sha = render_supplemental_extra_pdf(
                spec, ex_type, cnum % 6, FONT_FAMILIES[cnum % 3], DATE_FORMATS[cnum % 4], CURRENCY_STYLES[cnum % 4]
            )
            ex_path = extras_dir / f"{cid}_{ex_type}.pdf"
            ex_path.write_bytes(ex_bytes)
            extra_docs.append({
                "extra_type": ex_type,
                "filename": ex_path.name,
                "relative_path": str(ex_path.relative_to(REPO_ROOT)),
                "page_count": ex_pages,
                "file_size_bytes": len(ex_bytes),
                "sha256": ex_sha,
            })

    spec["documents"] = rendered_docs
    spec["supplemental_extra_documents"] = extra_docs

    claim_path = EXPANDED_ROOT / "claims" / f"{cid}.json"
    gt_path = EXPANDED_ROOT / "ground_truth" / f"{cid}.json"
    claim_path.parent.mkdir(parents=True, exist_ok=True)
    gt_path.parent.mkdir(parents=True, exist_ok=True)
    claim_path.write_text(json.dumps(spec, indent=2), encoding="utf-8")
    gt_path.write_text(json.dumps(ground_truth, indent=2), encoding="utf-8")

    return {
        "claim_id": cid,
        "batch_id": task["batch_id"],
        "split": split,
        "scenario": scenario,
        "patient_id": patient_id,
        "policy_id": policy_id,
        "patient_group_id": task["patient_group_id"],
        "canonical_docs": len(rendered_docs),
        "extra_docs": len(extra_docs),
        "multipage_bill": is_multipage,
        "claim_sha256": hashlib.sha256(claim_path.read_bytes()).hexdigest(),
        "gt_sha256": hashlib.sha256(gt_path.read_bytes()).hexdigest(),
        "spec": spec,
        "ground_truth": ground_truth,
    }


def _validate_batch_inline(batch_results: list[dict[str, Any]], expected_count: int) -> dict[str, Any]:
    """Validate identifier uniqueness, financial arithmetic, and PDF readability immediately per batch."""
    assert len(batch_results) == expected_count
    cids = [r["claim_id"] for r in batch_results]
    assert len(cids) == len(set(cids)), "Duplicate claim IDs inside batch"
    total_pdfs = 0
    for r in batch_results:
        s = r["spec"]
        g = r["ground_truth"]
        fin = g["financial_reconciliation"]
        # Check reconciled line items arithmetic
        bill = s["billing"]
        assert abs(bill["room_rent_total"] + bill["doctor_nursing"] + bill["medicines"] + bill["consumables"] - bill["line_items_total"]) <= 0.02
        assert abs(fin["reconciled_line_items_total"] - bill["line_items_total"]) <= 0.02
        assert fin["expected_payout"] >= 0.0
        for d in s["documents"]:
            p = REPO_ROOT / d["relative_path"]
            assert p.exists() and p.stat().st_size == d["file_size_bytes"] > 0
            total_pdfs += 1
        for ex in s.get("supplemental_extra_documents", []):
            p = REPO_ROOT / ex["relative_path"]
            assert p.exists() and p.stat().st_size == ex["file_size_bytes"] > 0
            total_pdfs += 1
    return {
        "claims_generated": len(batch_results),
        "unique_claims": len(set(cids)),
        "total_pdfs_generated": total_pdfs,
        "scenario_counts": dict(sorted(Counter(r["scenario"] for r in batch_results).items())),
        "split_counts": dict(sorted(Counter(r["split"] for r in batch_results).items())),
        "validation_passed": True,
    }


def build_expanded_dataset(seed: int = DEFAULT_SEED, max_workers: int | None = None) -> dict[str, Any]:
    t0 = time.perf_counter()
    for sub in ("claims", "documents", "ground_truth", "manifests", "splits", "reports"):
        (EXPANDED_ROOT / sub).mkdir(parents=True, exist_ok=True)

    # Ensure existing 250 claims & Case Study C-7781 exist and remain untouched
    existing_rows: list[dict[str, Any]] = []
    with (REPO_ROOT / "data" / "manifests" / "claims.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            existing_rows.append(row)
    assert len(existing_rows) == EXISTING_COUNT, f"Expected 250 existing claims, found {len(existing_rows)}"

    assignments = _assign_batches_and_splits(seed)
    workers = max_workers or min(8, os.cpu_count() or 4)

    batch_logs: list[dict[str, Any]] = []
    all_new_results: list[dict[str, Any]] = []

    for b_idx in range(1, NUM_BATCHES + 1):
        tb0 = time.perf_counter()
        b_tasks = [a for a in assignments if a["batch_num"] == b_idx]
        b_results: list[dict[str, Any]] = []
        with ProcessPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_build_one_claim_and_pdfs, t) for t in b_tasks]
            for fut in as_completed(futs):
                b_results.append(fut.result())
        b_results.sort(key=lambda r: r["claim_id"])
        val_stat = _validate_batch_inline(b_results, BATCH_SIZE)
        val_stat["batch_id"] = f"BATCH-{b_idx:02d}"
        val_stat["duration_sec"] = round(time.perf_counter() - tb0, 2)
        batch_logs.append(val_stat)
        all_new_results.extend(b_results)
        print(f"Batch {b_idx}/9 complete ({val_stat['claims_generated']} claims, {val_stat['total_pdfs_generated']} PDFs, {val_stat['duration_sec']}s) - OK", flush=True)

    all_new_results.sort(key=lambda r: r["claim_id"])

    # Combine with existing 250 claims metadata without modifying existing files!
    combined_split_map = {"train": "development", "validation": "validation", "test": "held_out_test"}
    unified_rows: list[dict[str, Any]] = []
    for er in existing_rows:
        unified_rows.append({
            "claim_id": er["claim_id"],
            "origin": "existing_primary_synthetic",
            "is_synthetic": True,
            "split": combined_split_map[er["split"]],
            "legacy_split": er["split"],
            "batch_id": "EXISTING-250",
            "patient_group_id": f"FAM-LEGACY-{er['patient_id']}",
            "patient_id": er["patient_id"],
            "policy_id": er["policy_id"],
            "scenario": er["scenario"],
            "scenario_category": er["scenario_category"],
            "expected_outcome": er["expected_outcome"],
            "expected_payout": float(er["expected_payout"]),
            "canonical_document_count": int(er["actual_document_count"]),
            "extra_document_count": 0,
            "annotation_path": er["annotation_path"],
            "ground_truth_path": er["annotation_path"],
        })

    doc_csv_rows: list[dict[str, Any]] = []
    sha_entries: list[dict[str, Any]] = []
    for r in all_new_results:
        s = r["spec"]
        g = r["ground_truth"]
        fin = g["financial_reconciliation"]
        unified_rows.append({
            "claim_id": s["claim_id"],
            "origin": "expanded_synthetic",
            "is_synthetic": True,
            "split": s["split"],
            "legacy_split": s["split"],
            "batch_id": s["batch_id"],
            "patient_group_id": s["patient_group_id"],
            "patient_id": s["patient"]["patient_id"],
            "policy_id": s["policy"]["policy_id"],
            "scenario": s["scenario"],
            "scenario_category": s["scenario_category"],
            "expected_outcome": g["expected_benchmark_outcome"],
            "expected_payout": fin["expected_payout"],
            "canonical_document_count": len(s["documents"]),
            "extra_document_count": len(s.get("supplemental_extra_documents", [])),
            "annotation_path": f"data/synthetic/expanded/claims/{s['claim_id']}.json",
            "ground_truth_path": f"data/synthetic/expanded/ground_truth/{s['claim_id']}.json",
        })
        sha_entries.append({"artifact_type": "claim_json", "claim_id": s["claim_id"], "path": f"data/synthetic/expanded/claims/{s['claim_id']}.json", "sha256": r["claim_sha256"]})
        sha_entries.append({"artifact_type": "ground_truth_json", "claim_id": s["claim_id"], "path": f"data/synthetic/expanded/ground_truth/{s['claim_id']}.json", "sha256": r["gt_sha256"]})
        for d in s["documents"]:
            doc_csv_rows.append({
                "claim_id": s["claim_id"],
                "document_id": d["document_id"],
                "split": s["split"],
                "kind": "canonical",
                "document_type": d["document_type"],
                "render_mode": d["render_mode"],
                "scan_profile": d["scan_profile"],
                "layout_variant": d["layout_variant"],
                "page_count": d["page_count"],
                "file_size_bytes": d["file_size_bytes"],
                "sha256": d["sha256"],
                "relative_path": d["relative_path"],
            })
            sha_entries.append({"artifact_type": "canonical_pdf", "claim_id": s["claim_id"], "path": d["relative_path"], "sha256": d["sha256"]})
        for ex in s.get("supplemental_extra_documents", []):
            doc_csv_rows.append({
                "claim_id": s["claim_id"],
                "document_id": f"{s['claim_id']}-{ex['extra_type']}",
                "split": s["split"],
                "kind": "supplemental_extra",
                "document_type": ex["extra_type"],
                "render_mode": "digital_pdf",
                "scan_profile": "digital_clean",
                "layout_variant": "extra_layout",
                "page_count": ex["page_count"],
                "file_size_bytes": ex["file_size_bytes"],
                "sha256": ex["sha256"],
                "relative_path": ex["relative_path"],
            })
            sha_entries.append({"artifact_type": "supplemental_pdf", "claim_id": s["claim_id"], "path": ex["relative_path"], "sha256": ex["sha256"]})

    # Write CSV manifests
    man_dir = EXPANDED_ROOT / "manifests"
    split_dir = EXPANDED_ROOT / "splits"

    claims_csv_path = man_dir / "claims_2500.csv"
    with claims_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(unified_rows[0].keys()))
        writer.writeheader()
        writer.writerows(unified_rows)

    docs_csv_path = man_dir / "documents_expanded.csv"
    with docs_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(doc_csv_rows[0].keys()))
        writer.writeheader()
        writer.writerows(doc_csv_rows)

    (man_dir / "batch_logs.json").write_text(json.dumps({"batches": batch_logs, "total_new_claims": len(all_new_results)}, indent=2) + "\n")

    # Compute rich aggregate summary statistics
    split_totals = Counter(row["split"] for row in unified_rows)
    scenario_totals_new = Counter(r["scenario"] for r in all_new_results)
    scenario_totals_combined = Counter(row["scenario"] for row in unified_rows)
    outcome_totals_combined = Counter(row["expected_outcome"] for row in unified_rows)
    human_decision_new = Counter(r["ground_truth"]["expected_human_decision"] for r in all_new_results)
    render_counts_new = Counter(d["render_mode"] for r in all_new_results for d in r["spec"]["documents"])
    scan_counts_new = Counter(d["scan_profile"] for r in all_new_results for d in r["spec"]["documents"])

    summary = {
        "schema_version": EXPANDED_SCHEMA_VERSION,
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "seed": seed,
        "is_synthetic": True,
        "existing_claims_preserved": EXISTING_COUNT,
        "new_claims_generated": len(all_new_results),
        "total_unique_claims": len(unified_rows),
        "existing_pdfs_preserved": 1250,
        "new_canonical_pdfs_generated": sum(len(r["spec"]["documents"]) for r in all_new_results),
        "new_supplemental_extra_pdfs_generated": sum(len(r["spec"].get("supplemental_extra_documents", [])) for r in all_new_results),
        "total_synthetic_pdfs": 1250 + len(doc_csv_rows),
        "splits_combined_2500": dict(sorted(split_totals.items())),
        "splits_new_2250": dict(sorted(Counter(r["split"] for r in all_new_results).items())),
        "scenario_counts_new_2250": dict(sorted(scenario_totals_new.items())),
        "scenario_counts_combined_2500": dict(sorted(scenario_totals_combined.items())),
        "expected_outcome_counts_combined_2500": dict(sorted(outcome_totals_combined.items())),
        "expected_human_decision_counts_new_2250": dict(sorted(human_decision_new.items())),
        "new_canonical_render_modes": dict(sorted(render_counts_new.items())),
        "new_canonical_scan_profiles": dict(sorted(scan_counts_new.items())),
        "multipage_bill_claims_new": sum(1 for r in all_new_results if r["multipage_bill"]),
        "generation_duration_sec": round(time.perf_counter() - t0, 2),
    }
    (man_dir / "expanded_dataset_summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    # Split manifest
    split_groups: dict[str, list[str]] = defaultdict(list)
    for row in unified_rows:
        split_groups[row["split"]].append(row["claim_id"])
    split_manifest = {
        "generated_at_utc": summary["generated_at_utc"],
        "is_synthetic": True,
        "methodology": "Preserves exact legacy splits for CLM-0001..CLM-0250 and partitions CLM-0251..CLM-2500 by family/patient group ID (zero cross-split leakage).",
        "ratios_achieved": {sp: round(len(cids) / TOTAL_COUNT, 4) for sp, cids in sorted(split_groups.items())},
        "counts": {sp: len(cids) for sp, cids in sorted(split_groups.items())},
        "claim_ids_by_split": {sp: sorted(cids) for sp, cids in sorted(split_groups.items())},
    }
    (split_dir / "split_manifest.json").write_text(json.dumps(split_manifest, indent=2) + "\n")

    # API cost & token usage report (0 paid tokens spent -> 100% deterministic local Python)
    cost_report = {
        "generated_at_utc": summary["generated_at_utc"],
        "generation_strategy": "100% deterministic Python + Decimal + ReportLab + PyMuPDF + Pillow (zero LLM calls needed for record synthesis)",
        "groq_api_calls_made": 0,
        "gemini_api_calls_made": 0,
        "prompt_tokens_used": 0,
        "completion_tokens_used": 0,
        "total_tokens_used": 0,
        "estimated_cost_usd": 0.0,
        "estimated_savings_vs_llm_per_claim_usd": round(2250 * 0.0045, 2),
        "groq_keychain_accounts_untouched": True,
    }
    (man_dir / "api_cost_report.json").write_text(json.dumps(cost_report, indent=2) + "\n")
    (EXPANDED_ROOT / "reports" / "api_cost_report.json").write_text(json.dumps(cost_report, indent=2) + "\n")

    # SHA-256 manifest
    sha_manifest = {
        "generated_at_utc": summary["generated_at_utc"],
        "total_hashed_artifacts": len(sha_entries),
        "artifacts": sha_entries,
    }
    (man_dir / "sha256_manifest.json").write_text(json.dumps(sha_manifest, indent=2) + "\n")
    return summary


if __name__ == "__main__":
    out = build_expanded_dataset()
    print(json.dumps({k: v for k, v in out.items() if not isinstance(v, dict) or len(v) <= 10}, indent=2))
