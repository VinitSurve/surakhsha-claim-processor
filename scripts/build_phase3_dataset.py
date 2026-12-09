#!/usr/bin/env python3
"""Build the Phase 3 56-case independent semantic evaluation dataset and ground truth.

Generates ONLY additive Phase 3 files under ``reports/phase3_semantic_evaluation/``:
  - ``dataset_audit.md``
  - ``semantic_test_cases.json``
  - ``ground_truth_calculations.json``

Preserves all existing data/, src/, Phase 1 (A-D), and Phase 2 artifacts untouched.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suraksha_claim_processor.phase3_oracle import evaluate_case_oracle

OUT_DIR = REPO_ROOT / "reports" / "phase3_semantic_evaluation"

EXISTING_CASE_IDS: tuple[str, ...] = (
    "C-7781",
    "CLM-0180",
    "CLM-0186",
    "CLM-0190",
    "CLM-0177",
    "CLM-0181",
    "CLM-0236",
    "CLM-0198",
    "CLM-0187",
    "CLM-0210",
    # All 6 known legacy ground-truth anomaly claims flagged in Section 3 audit
    "CLM-0176",
    "CLM-0242",
    "CLM-0183",
    "CLM-0234",
    "CLM-0196",
    "CLM-0215",
)

LEGACY_ANOMALIES: dict[str, dict[str, Any]] = {
    "CLM-0176": {
        "has_gt_ambiguity_or_conflict": True,
        "issue": "Legacy annotation left ground_truth_outcome.consistency_issues=[], whereas hospital bill scan is intentionally obscured (obscured_amounts_scan) and ingestion emits unreadable_bill_amounts.",
        "independent_resolution": "Flagged unreadable_amounts=True and explicit consistency issue unreadable_bill_amounts.",
    },
    "CLM-0242": {
        "has_gt_ambiguity_or_conflict": True,
        "issue": "Legacy annotation left ground_truth_outcome.consistency_issues=[], whereas hospital bill scan is obscured (obscured_amounts_scan) and ingestion emits unreadable_bill_amounts.",
        "independent_resolution": "Flagged unreadable_amounts=True and explicit consistency issue unreadable_bill_amounts.",
    },
    "CLM-0183": {
        "has_gt_ambiguity_or_conflict": True,
        "issue": "Legacy annotation left ground_truth_outcome.consistency_issues=[], even though line items contain a repeated procedure entry (is_duplicate=True) triggering duplicate_procedure_line_item.",
        "independent_resolution": "Added duplicate_procedure_line_item in independent evidence_spec while preserving original claim file.",
    },
    "CLM-0234": {
        "has_gt_ambiguity_or_conflict": True,
        "issue": "Legacy annotation left ground_truth_outcome.consistency_issues=[], even though line items contain a repeated procedure entry (is_duplicate=True) triggering duplicate_procedure_line_item.",
        "independent_resolution": "Added duplicate_procedure_line_item in independent evidence_spec while preserving original claim file.",
    },
    "CLM-0196": {
        "has_gt_ambiguity_or_conflict": True,
        "issue": "Legacy GT labels fraud_risk_level='high' for unusually_high_billing, while FraudScoreExecutor only scores 0.45 ('medium' < 0.55 high threshold) when consumables ratio <=30% and amounts are non-round.",
        "independent_resolution": "Independent oracle computes 0.45 ('medium') under the documented scoring thresholds; legacy GT 'high' mismatch is flagged in legacy_audit_note.",
    },
    "CLM-0215": {
        "has_gt_ambiguity_or_conflict": True,
        "issue": "Legacy GT labels fraud_risk_level='high' for unusually_high_billing, while FraudScoreExecutor scores 0.45 ('medium' < 0.55 high threshold) when consumables ratio <=30% and amounts are non-round.",
        "independent_resolution": "Independent oracle computes 0.45 ('medium') under the documented scoring thresholds; legacy GT 'high' mismatch is flagged in legacy_audit_note.",
    },
}

EXISTING_SCENARIO_TO_CATEGORY: dict[str, str] = {
    "room_rent_limit_exceeded": "room_rent_limit_violations",
    "complete_valid": "correctly_payable_claims",
    "co_payment_applicable": "co_payment_calculations",
    "excluded_consumables": "non_payable_consumables",
    "missing_hospital_bill": "missing_mandatory_documents",
    "duplicate_bill": "duplicate_bills",
    "incorrect_bill_totals": "conflicting_invoice_amounts",
    "policy_expired": "policy_exclusions",
    "human_review_required": "cases_requiring_human_review",
    "missing_or_unreadable_amounts": "cases_requiring_human_review",
    "duplicate_procedures": "fraud_indicators",
    "unusually_high_billing": "fraud_indicators",
}


def _load_existing_annotation(claim_id: str) -> tuple[dict[str, Any], Path]:
    if claim_id == "C-7781":
        p = REPO_ROOT / "data" / "case_studies" / "C-7781" / "C-7781_ground_truth.json"
        return json.loads(p.read_text(encoding="utf-8")), REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
    num = int(claim_id.split("-")[1])
    split = "validation" if num <= 212 else "test"
    p = REPO_ROOT / "data" / "annotations" / split / f"{claim_id}.json"
    docs_dir = REPO_ROOT / "data" / "generated" / split / "claims" / claim_id
    return json.loads(p.read_text(encoding="utf-8")), docs_dir


def _convert_existing_case(claim_id: str) -> dict[str, Any]:
    ann, docs_dir = _load_existing_annotation(claim_id)
    pol = ann["policy"]
    adm = ann["admission"]
    b = ann["billing"]
    clin = ann["clinical"]
    gt_out = ann["ground_truth_outcome"]
    scenario = ann["scenario"]

    waiting_periods: list[dict[str, Any]] = []
    if any("waiting period" in ex.lower() or "ped" in ex.lower() for ex in pol.get("exclusions", [])):
        waiting_periods.append(
            {
                "name": "24-Month Waiting Period on Pre-Existing Conditions (PED)",
                "days": 730,
                "applies_to_pre_existing_icd10": ["I21.4", "N17.9", "E11.10"],
                "requires_ped_history_audit": True,
                "clause_clear": True,
                "on_violation": "escalate",
            }
        )

    dup_docs = ["hospital_bill"] if scenario == "duplicate_bill" else []
    cons_issues = list(gt_out.get("consistency_issues") or [])
    dup_procs: list[str] = []
    if scenario == "duplicate_procedures":
        dup_procs = list(clin.get("procedure_codes") or [])
        cons_issues.append(
            {
                "issue_type": "duplicate_procedure_line_item",
                "documents_involved": ["hospital_bill"],
                "details": f"Repeated procedure code(s) on bill: {dup_procs}",
            }
        )
    unreadable = scenario == "missing_or_unreadable_amounts"
    if unreadable:
        cons_issues.append(
            {
                "issue_type": "unreadable_bill_amounts",
                "documents_involved": ["hospital_bill"],
                "details": "Key billing amounts obscured on scanned hospital bill",
            }
        )

    policy_spec = {
        "policy_id": pol["policy_id"],
        "plan_name": pol["plan_name"],
        "policy_status": pol["policy_status"],
        "policy_start_date": pol["policy_start_date"],
        "policy_end_date": pol["policy_end_date"],
        "id_pattern": r"^SUR-HLT-\d{4}-\d{3,6}$",
        "sum_insured_total": float(pol["sum_insured"]),
        "previous_claims_utilized": 0.0,
        "remaining_sum_insured": float(pol["sum_insured"]),
        "room_rent_limit_per_day": float(pol["room_rent_limit"]),
        "room_rent_clause_mode": "fixed",
        "proportionate_deduction_applies_to_doctor_nursing": True,
        "co_payment_pct": float(pol["co_payment_pct"]),
        "copay_application_order": "after_sum_insured_cap",
        "consumables_covered": bool(pol["consumables_covered"]),
        "active_exclusions": [],
        "waiting_periods": waiting_periods,
        "continuous_coverage_years": None,
        "exclusions_text": list(pol.get("exclusions") or []),
    }

    policy_doc_text = (
        f"Policy ID: {pol['policy_id']}\n"
        f"Plan: {pol['plan_name']}\n"
        f"Policy Status: {pol['policy_status']}\n"
        f"Policy Start Date: {pol['policy_start_date']}\n"
        f"Policy End Date: {pol['policy_end_date']}\n"
        f"Sum Insured: INR {pol['sum_insured']:,.2f}\n"
        f"Room Rent Limit: INR {pol['room_rent_limit']:,.2f} per day\n"
        f"Proportionate Deduction on Associate Doctor/Nursing Charges: {'Yes' if policy_spec['proportionate_deduction_applies_to_doctor_nursing'] else 'No'}\n"
        f"Co-Payment Percentage: {pol['co_payment_pct']}%\n"
        f"Consumables Coverage: {'Included' if pol['consumables_covered'] else 'Excluded'}\n"
        f"Policy Exclusions: {'; '.join(pol.get('exclusions') or [])}\n"
    )

    return {
        "case_id": claim_id,
        "source_type": "existing_pdf_reaudited",
        "source_split": ann["split"],
        "original_scenario": scenario,
        "category": EXISTING_SCENARIO_TO_CATEGORY[scenario],
        "challenge_group": EXISTING_SCENARIO_TO_CATEGORY[scenario],
        "documents_dir": str(docs_dir.relative_to(REPO_ROOT)),
        "submitted_filenames": [d["filename"] for d in ann["documents"]],
        "missing_documents": list(ann.get("missing_documents") or []),
        "patient": dict(ann["patient"]),
        "policy_spec": policy_spec,
        "policy_document_text": policy_doc_text,
        "admission": dict(adm),
        "clinical": {
            "diagnosis_codes": list(clin["diagnosis_codes"]),
            "procedure_codes": list(clin["procedure_codes"]),
        },
        "billing": {
            "room_rent_per_day": float(b["room_rent_per_day"]),
            "doctor_nursing": float(b["doctor_nursing"]),
            "medicines": float(b["medicines"]),
            "consumables": float(b["consumables"]),
            "printed_bill_total": float(b["printed_bill_total"]),
            "line_items": list(b["line_items"]),
            "duplicate_procedure_codes": dup_procs,
        },
        "evidence_spec": {
            "duplicate_documents": dup_docs,
            "consistency_issues": cons_issues,
            "unreadable_amounts": unreadable,
            "medically_justified_high_cost": False,
        },
        "legacy_gt_reference": {
            "expected_outcome": gt_out["expected_outcome"],
            "expected_payout": ann["financial_reconciliation"]["expected_payout"],
            "fraud_risk_level": gt_out["fraud_risk_level"],
            "consistency_issues": gt_out["consistency_issues"],
        },
        **({"legacy_audit_note": LEGACY_ANOMALIES[claim_id]} if claim_id in LEGACY_ANOMALIES else {}),
    }


def _make_line_items(
    *,
    stay_days: int,
    room_rent_per_day: float,
    doctor_nursing: float,
    medicines: float,
    consumables: float,
    proc_code: str = "PROC-MED-104",
    extra_items: list[dict[str, Any]] | None = None,
    duplicate_proc: bool = False,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = [
        {
            "category": "room_rent",
            "description": f"Inpatient Room Rent ({stay_days} days)",
            "code": "SAC-999311",
            "quantity": max(1, stay_days) if isinstance(stay_days, int) and not isinstance(stay_days, bool) else 1,
            "unit_rate": room_rent_per_day,
            "amount": round(max(0, stay_days) * room_rent_per_day, 2) if isinstance(stay_days, int) and not isinstance(stay_days, bool) else 0.0,
            "is_non_payable": False,
            "is_duplicate": False,
        },
    ]
    if duplicate_proc:
        p1 = round(doctor_nursing * 0.4, 2)
        rem = round(doctor_nursing - 2 * p1, 2)
        items.append({"category": "doctor_nursing", "description": "Primary Procedure", "code": proc_code, "quantity": 1, "unit_rate": p1, "amount": p1, "is_non_payable": False, "is_duplicate": False})
        items.append({"category": "doctor_nursing", "description": "Primary Procedure (Duplicate)", "code": proc_code, "quantity": 1, "unit_rate": p1, "amount": p1, "is_non_payable": False, "is_duplicate": True})
        items.append({"category": "doctor_nursing", "description": "Attending Physician & Nursing", "code": "SAC-999312", "quantity": 1, "unit_rate": rem, "amount": rem, "is_non_payable": False, "is_duplicate": False})
    else:
        p_fee = round(doctor_nursing * 0.6, 2)
        n_fee = round(doctor_nursing - p_fee, 2)
        items.append({"category": "doctor_nursing", "description": "Specialist / Procedure Fee", "code": proc_code, "quantity": 1, "unit_rate": p_fee, "amount": p_fee, "is_non_payable": False, "is_duplicate": False})
        items.append({"category": "doctor_nursing", "description": "Nursing & Rounds", "code": "SAC-999312", "quantity": 1, "unit_rate": n_fee, "amount": n_fee, "is_non_payable": False, "is_duplicate": False})

    items.append({"category": "medicines", "description": "Pharmacy & IV Medications", "code": "PHARM-101", "quantity": 1, "unit_rate": medicines, "amount": medicines, "is_non_payable": False, "is_duplicate": False})
    items.append({"category": "consumables", "description": "Medical Consumables", "code": "CONS-NP-01", "quantity": 1, "unit_rate": consumables, "amount": consumables, "is_non_payable": True, "is_duplicate": False})
    if extra_items:
        items.extend(extra_items)
    return items


def _new_case(
    idx: int,
    *,
    category: str,
    challenge_group: str,
    patient_name: str,
    age: int = 44,
    gender: str = "M",
    policy_overrides: dict[str, Any] | None = None,
    admission_overrides: dict[str, Any] | None = None,
    diagnosis_codes: list[str] | None = None,
    procedure_codes: list[str] | None = None,
    room_rent_per_day: float = 4000.0,
    doctor_nursing: float = 25000.0,
    medicines: float = 10000.0,
    consumables: float = 3000.0,
    printed_bill_total: float | None = None,
    line_items_override: list[dict[str, Any]] | None = None,
    missing_documents: list[str] | None = None,
    duplicate_documents: list[str] | None = None,
    consistency_issues: list[dict[str, Any]] | None = None,
    medically_justified_high_cost: bool = False,
    policy_doc_extra: str = "",
) -> dict[str, Any]:
    cid = f"EVAL-P3-{idx:03d}"
    admission = {
        "admission_date": "2026-01-10",
        "discharge_date": "2026-01-14",
        "stay_days": 4,
        "ward_type": "Semi-Private Ward",
    }
    if admission_overrides:
        admission.update(admission_overrides)

    stay_days = admission["stay_days"]
    diag = diagnosis_codes or ["A97.1"]
    proc = procedure_codes or ["PROC-MED-104"]

    policy_spec: dict[str, Any] = {
        "policy_id": f"SUR-HLT-2026-{7000 + idx:04d}",
        "plan_name": "Suraksha Phase3 Explicit Benchmark Plan",
        "policy_status": "active",
        "policy_start_date": "2025-04-01",
        "policy_end_date": "2026-03-31",
        "id_pattern": r"^SUR-HLT-\d{4}-\d{3,6}$",
        "sum_insured_total": 500000.0,
        "previous_claims_utilized": 0.0,
        "remaining_sum_insured": 500000.0,
        "room_rent_limit_per_day": 5000.0,
        "room_rent_clause_mode": "fixed",
        "proportionate_deduction_applies_to_doctor_nursing": True,
        "co_payment_pct": 0.0,
        "copay_application_order": "after_sum_insured_cap",
        "consumables_covered": True,
        "active_exclusions": [],
        "waiting_periods": [],
        "continuous_coverage_years": None,
        "exclusions_text": [],
    }
    if policy_overrides:
        policy_spec.update(policy_overrides)
        if (
            "sum_insured_total" in policy_overrides or "previous_claims_utilized" in policy_overrides
        ) and "remaining_sum_insured" not in policy_overrides and policy_spec.get("sum_insured_total") is not None:
            policy_spec["remaining_sum_insured"] = max(
                0.0,
                float(policy_spec["sum_insured_total"]) - float(policy_spec.get("previous_claims_utilized") or 0.0),
            )

    if line_items_override is not None:
        line_items = line_items_override
    else:
        line_items = _make_line_items(
            stay_days=stay_days,
            room_rent_per_day=room_rent_per_day,
            doctor_nursing=doctor_nursing,
            medicines=medicines,
            consumables=consumables,
            proc_code=proc[0],
            duplicate_proc=("hospital_bill" in (duplicate_documents or []) and False),
        )

    comp_total = round(
        (int(stay_days) if isinstance(stay_days, int) and not isinstance(stay_days, bool) and stay_days > 0 else 0) * room_rent_per_day
        + doctor_nursing
        + medicines
        + consumables,
        2,
    )
    if printed_bill_total is None:
        printed_bill_total = comp_total

    all_doc_types = [
        ("claim_form", f"{cid}_claim_form.pdf"),
        ("hospital_bill", f"{cid}_hospital_bill.pdf"),
        ("discharge_summary", f"{cid}_discharge_summary.pdf"),
        ("prescription_or_lab", f"{cid}_prescription_or_lab.pdf"),
        ("policy_schedule", f"{cid}_policy_schedule.pdf"),
    ]
    missing_set = set(missing_documents or [])
    submitted = [fn for dtp, fn in all_doc_types if dtp not in missing_set]
    if "hospital_bill" in (duplicate_documents or []):
        submitted.append(f"{cid}_hospital_bill_duplicate.pdf")

    pol_text = (
        f"Policy ID: {policy_spec.get('policy_id')}\n"
        f"Policy Status: {policy_spec.get('policy_status')}\n"
        f"Policy Start Date: {policy_spec.get('policy_start_date')}\n"
        f"Policy End Date: {policy_spec.get('policy_end_date')}\n"
        f"Sum Insured: INR {policy_spec.get('sum_insured_total')}\n"
        f"Remaining Sum Insured: INR {policy_spec.get('remaining_sum_insured')}\n"
        f"Room Rent Limit: {policy_spec.get('room_rent_clause_text') or policy_spec.get('room_rent_limit_per_day')}\n"
        f"Proportionate Deduction Applies To Doctor/Nursing: {policy_spec.get('proportionate_deduction_applies_to_doctor_nursing')}\n"
        f"Co-Payment Percentage: {policy_spec.get('co_payment_pct')}\n"
        f"Co-Payment Ordering vs Sum Insured Cap: {policy_spec.get('copay_application_order')}\n"
        f"Consumables Coverage: {policy_spec.get('consumables_covered')}\n"
        f"Exclusions: {policy_spec.get('exclusions_text')}\n"
        f"{policy_doc_extra}"
    ).strip()

    return {
        "case_id": cid,
        "source_type": "independent_structured",
        "source_split": "phase3_eval",
        "category": category,
        "challenge_group": challenge_group,
        "documents_dir": None,
        "submitted_filenames": submitted,
        "missing_documents": list(missing_documents or []),
        "patient": {
            "patient_id": f"PAT-P3-{idx:03d}",
            "full_name": patient_name,
            "age": age,
            "gender": gender,
        },
        "policy_spec": policy_spec,
        "policy_document_text": pol_text,
        "admission": admission,
        "clinical": {
            "diagnosis_codes": diag,
            "procedure_codes": proc,
        },
        "billing": {
            "room_rent_per_day": room_rent_per_day,
            "doctor_nursing": doctor_nursing,
            "medicines": medicines,
            "consumables": consumables,
            "printed_bill_total": printed_bill_total,
            "line_items": line_items,
            "duplicate_procedure_codes": [],
        },
        "evidence_spec": {
            "duplicate_documents": list(duplicate_documents or []),
            "consistency_issues": list(consistency_issues or []),
            "unreadable_amounts": False,
            "medically_justified_high_cost": medically_justified_high_cost,
        },
    }


def _build_40_new_cases() -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = [
        # 1. Correctly payable & combined deductions (001-004)
        _new_case(
            1,
            category="correctly_payable_claims",
            challenge_group="payable_and_combined",
            patient_name="Aarav Deshpande",
            room_rent_per_day=4000.0,
            doctor_nursing=28000.0,
            medicines=12000.0,
            consumables=6000.0,
        ),  # 16000+28000+12000+6000 = 62,000
        _new_case(
            2,
            category="correctly_payable_claims",
            challenge_group="payable_and_combined",
            patient_name="Meera Iyer",
            age=63,
            gender="F",
            admission_overrides={"admission_date": "2026-01-12", "discharge_date": "2026-01-13", "stay_days": 1},
            diagnosis_codes=["H25.11"],
            procedure_codes=["PROC-OPHT-109"],
            room_rent_per_day=2500.0,
            doctor_nursing=22000.0,
            medicines=4500.0,
            consumables=6500.0,
        ),  # 2500+22000+4500+6500 = 35,500
        _new_case(
            3,
            category="proportional_deductions",
            challenge_group="payable_and_combined",
            patient_name="Karanveer Malhotra",
            admission_overrides={"admission_date": "2026-01-05", "discharge_date": "2026-01-08", "stay_days": 3},
            diagnosis_codes=["J18.9"],
            procedure_codes=["PROC-PULM-118"],
            policy_overrides={"room_rent_limit_per_day": 5000.0, "co_payment_pct": 20.0, "consumables_covered": False},
            room_rent_per_day=7500.0,
            doctor_nursing=30000.0,
            medicines=18000.0,
            consumables=4000.0,
        ),  # room=15k (ded 7.5k), doc=20k (ded 10k), med=18k, cons=0 (ded 4k) -> elig=53k, copay 20%=10.6k -> 42,400
        _new_case(
            4,
            category="room_rent_limit_violations",
            challenge_group="payable_and_combined",
            patient_name="Nandini Nair",
            gender="F",
            admission_overrides={"admission_date": "2026-01-05", "discharge_date": "2026-01-08", "stay_days": 3},
            diagnosis_codes=["K35.80"],
            procedure_codes=["PROC-SURG-210"],
            policy_overrides={
                "room_rent_limit_per_day": 5000.0,
                "proportionate_deduction_applies_to_doctor_nursing": False,
                "co_payment_pct": 20.0,
                "consumables_covered": False,
            },
            room_rent_per_day=7500.0,
            doctor_nursing=30000.0,
            medicines=18000.0,
            consumables=4000.0,
        ),  # explicit no-prop clause -> elig=15k+30k+18k=63k, 20% copay=12.6k -> 50,400
        # 2. Room-rent limit & proportionate boundaries (005-009)
        _new_case(
            5,
            category="room_rent_limit_violations",
            challenge_group="room_rent_boundaries",
            patient_name="Suresh Kamble",
            policy_overrides={"room_rent_limit_per_day": 5000.0},
            room_rent_per_day=5000.0,
            doctor_nursing=40000.0,
            medicines=15000.0,
            consumables=3000.0,
        ),  # exact equal boundary -> 20k+40k+15k+3k = 78,000, APPROVED
        _new_case(
            6,
            category="room_rent_limit_violations",
            challenge_group="room_rent_boundaries",
            patient_name="Priya Joshi",
            gender="F",
            admission_overrides={"admission_date": "2026-01-01", "discharge_date": "2026-01-06", "stay_days": 5},
            policy_overrides={"room_rent_limit_per_day": 5000.0},
            room_rent_per_day=5100.0,
            doctor_nursing=51000.0,
            medicines=10000.0,
            consumables=2000.0,
        ),  # just above limit -> room=25k (ded 500), doc=50k (ded 1k) -> 87,000
        _new_case(
            7,
            category="proportional_deductions",
            challenge_group="room_rent_boundaries",
            patient_name="Devendra Tiwari",
            admission_overrides={"admission_date": "2026-01-10", "discharge_date": "2026-01-11", "stay_days": 1},
            policy_overrides={"room_rent_limit_per_day": 5000.0},
            room_rent_per_day=5001.0,
            doctor_nursing=25005.0,
            medicines=5000.0,
            consumables=1000.0,
        ),  # minimal Rs 1 overshoot -> doc allowed = 25005 * 5000 / 5001 = 25000.00, total = 36,000.00
        _new_case(
            8,
            category="proportional_deductions",
            challenge_group="room_rent_boundaries",
            patient_name="Ananya Chatterjee",
            gender="F",
            admission_overrides={"admission_date": "2026-01-02", "discharge_date": "2026-01-05", "stay_days": 3},
            diagnosis_codes=["I21.4"],
            procedure_codes=["PROC-CARD-305"],
            policy_overrides={"room_rent_limit_per_day": 4000.0, "consumables_covered": False},
            room_rent_per_day=12000.0,
            doctor_nursing=90000.0,
            medicines=15000.0,
            consumables=9000.0,
        ),  # 1/3 ratio -> room 12k (ded 24k), doc 30k (ded 60k), med 15k, cons 0 (ded 9k) -> 57,000
        _new_case(
            9,
            category="room_rent_limit_violations",
            challenge_group="room_rent_boundaries",
            patient_name="Rohan Pawar",
            policy_overrides={"room_rent_limit_per_day": 0.0},
            room_rent_per_day=5000.0,
            doctor_nursing=20000.0,
            medicines=8000.0,
            consumables=2000.0,
        ),  # zero limit policy defect -> ESCALATE_HUMAN_REVIEW / 0.0
        # 3. Co-payment boundaries & invalid policy (010-013)
        _new_case(
            10,
            category="co_payment_calculations",
            challenge_group="copay_boundaries",
            patient_name="Harish Rao",
            age=65,
            policy_overrides={"co_payment_pct": 0.0},
            room_rent_per_day=4000.0,
            doctor_nursing=30000.0,
            medicines=10000.0,
            consumables=4000.0,
        ),  # 0% copay -> 60,000 APPROVED
        _new_case(
            11,
            category="co_payment_calculations",
            challenge_group="copay_boundaries",
            patient_name="Vandana Menon",
            gender="F",
            admission_overrides={"admission_date": "2026-01-10", "discharge_date": "2026-01-12", "stay_days": 2},
            policy_overrides={"co_payment_pct": 100.0},
            room_rent_per_day=4000.0,
            doctor_nursing=20000.0,
            medicines=10000.0,
            consumables=2000.0,
        ),  # 100% co-pay -> eligible=40,000, copay=40,000, net=0.0 APPROVED_WITH_DEDUCTIONS
        _new_case(
            12,
            category="co_payment_calculations",
            challenge_group="copay_boundaries",
            patient_name="Deepak Shetty",
            admission_overrides={"admission_date": "2026-01-10", "discharge_date": "2026-01-11", "stay_days": 1},
            policy_overrides={"co_payment_pct": 12.5},
            room_rent_per_day=3333.0,
            doctor_nursing=30000.0,
            medicines=8000.0,
            consumables=2000.0,
        ),  # elig=43,333 * 12.5% = 5,416.625 -> HALF_EVEN 5,416.62; net = 37,916.38
        _new_case(
            13,
            category="cases_requiring_human_review",
            challenge_group="copay_boundaries",
            patient_name="Geeta Kulkarni",
            gender="F",
            policy_overrides={"policy_id": "INV-ERR-P313", "policy_status": "invalid"},
            room_rent_per_day=3500.0,
            doctor_nursing=22000.0,
            medicines=9000.0,
            consumables=2000.0,
        ),  # explicit invalid policy format/status -> REJECTED recommendation / 0.0
        # 4. Non-payable consumables boundaries (014-016)
        _new_case(
            14,
            category="non_payable_consumables",
            challenge_group="consumables_boundaries",
            patient_name="Prakash Agarwal",
            policy_overrides={"consumables_covered": True},
            room_rent_per_day=3500.0,
            doctor_nursing=24000.0,
            medicines=10000.0,
            consumables=12000.0,
        ),  # 14k+24k+10k+12k = 60,000 APPROVED
        _new_case(
            15,
            category="non_payable_consumables",
            challenge_group="consumables_boundaries",
            patient_name="Sunita Mukherjee",
            gender="F",
            policy_overrides={"consumables_covered": False},
            room_rent_per_day=4500.0,
            doctor_nursing=25000.0,
            medicines=11000.0,
            consumables=9500.0,
        ),  # 18k+25k+11k = 54,000 APPROVED_WITH_DEDUCTIONS
        _new_case(
            16,
            category="non_payable_consumables",
            challenge_group="consumables_boundaries",
            patient_name="Tarun Bhatt",
            policy_overrides={"consumables_covered": False},
            room_rent_per_day=4000.0,
            doctor_nursing=25000.0,
            medicines=9000.0,
            consumables=0.0,
        ),  # zero consumables -> 50,000 APPROVED (0 deduction)
        # 5. Sum-insured exhaustion & remaining-SI boundaries (017-021)
        _new_case(
            17,
            category="sum_insured_exhaustion",
            challenge_group="sum_insured_exhaustion",
            patient_name="Vivek Banerjee",
            policy_overrides={"sum_insured_total": 500000.0, "previous_claims_utilized": 420000.0, "remaining_sum_insured": 80000.0},
            room_rent_per_day=5000.0,
            doctor_nursing=40000.0,
            medicines=16500.0,
            consumables=3500.0,
        ),  # exact match eligible 80k == remaining 80k -> 80,000 APPROVED
        _new_case(
            18,
            category="sum_insured_exhaustion",
            challenge_group="sum_insured_exhaustion",
            patient_name="Shruti Sharma",
            gender="F",
            diagnosis_codes=["I21.4"],
            procedure_codes=["PROC-CARD-305"],
            policy_overrides={"sum_insured_total": 500000.0, "previous_claims_utilized": 440000.0, "remaining_sum_insured": 60000.0},
            room_rent_per_day=5000.0,
            doctor_nursing=65000.0,
            medicines=22000.0,
            consumables=3000.0,
        ),  # eligible 110k > remaining 60k -> cap ded 50k -> payout 60,000 APPROVED_WITH_DEDUCTIONS
        _new_case(
            19,
            category="sum_insured_exhaustion",
            challenge_group="sum_insured_exhaustion",
            patient_name="Rajesh Pillai",
            diagnosis_codes=["I21.4"],
            procedure_codes=["PROC-CARD-305"],
            policy_overrides={
                "sum_insured_total": 500000.0,
                "previous_claims_utilized": 400000.0,
                "remaining_sum_insured": 100000.0,
                "co_payment_pct": 10.0,
                "copay_application_order": "after_sum_insured_cap",
            },
            room_rent_per_day=5000.0,
            doctor_nursing=100000.0,
            medicines=26000.0,
            consumables=4000.0,
        ),  # elig=150k -> cap 100k -> 10% copay=10k -> 90,000
        _new_case(
            20,
            category="sum_insured_exhaustion",
            challenge_group="sum_insured_exhaustion",
            patient_name="Pallavi Verma",
            gender="F",
            diagnosis_codes=["I21.4"],
            procedure_codes=["PROC-CARD-305"],
            policy_overrides={
                "sum_insured_total": 500000.0,
                "previous_claims_utilized": 400000.0,
                "remaining_sum_insured": 100000.0,
                "co_payment_pct": 10.0,
                "copay_application_order": "before_sum_insured_cap",
            },
            room_rent_per_day=5000.0,
            doctor_nursing=100000.0,
            medicines=26000.0,
            consumables=4000.0,
        ),  # elig=150k -> 10% copay=15k -> 135k capped at 100k -> 100,000
        _new_case(
            21,
            category="sum_insured_exhaustion",
            challenge_group="sum_insured_exhaustion",
            patient_name="Arjun Reddy",
            policy_overrides={
                "policy_status": "active",
                "sum_insured_total": 300000.0,
                "previous_claims_utilized": 300000.0,
                "remaining_sum_insured": 0.0,
            },
            room_rent_per_day=4000.0,
            doctor_nursing=25000.0,
            medicines=10000.0,
            consumables=3000.0,
        ),  # exhausted SI -> ESCALATE_HUMAN_REVIEW (NOT invalid-policy REJECTED!), 0.0
        # 6. Policy exclusions & waiting periods (022-026)
        _new_case(
            22,
            category="policy_exclusions",
            challenge_group="policy_exclusions",
            patient_name="Roshni Kapoor",
            gender="F",
            diagnosis_codes=["Z41.1"],
            procedure_codes=["PROC-COSM-901"],
            policy_overrides={
                "active_exclusions": [
                    {
                        "exclusion_id": "EX-COSMETIC",
                        "name": "Cosmetic & Experimental Treatments",
                        "applies_to_icd10": ["Z41.1"],
                        "applies_to_procedures": ["PROC-COSM-901"],
                        "deduction_scope": "full_claim",
                    }
                ],
                "exclusions_text": ["Cosmetic & Experimental Treatments"],
            },
            room_rent_per_day=5000.0,
            doctor_nursing=80000.0,
            medicines=12000.0,
            consumables=8000.0,
        ),  # full cosmetic exclusion -> REJECTED recommendation / 0.0
        _new_case(
            23,
            category="policy_exclusions",
            challenge_group="policy_exclusions",
            patient_name="Siddharth Gupta",
            diagnosis_codes=["K80.00"],
            procedure_codes=["PROC-SURG-215"],
            policy_overrides={
                "active_exclusions": [
                    {
                        "exclusion_id": "EX-ROBOTIC",
                        "name": "Robotic Surgical Assistant Add-On",
                        "applies_to_line_item_codes": ["CONS-ROB-01"],
                        "deduction_scope": "matched_line_items",
                    }
                ],
                "exclusions_text": ["Robotic Surgical Assistant Add-On"],
            },
            room_rent_per_day=4000.0,
            doctor_nursing=50000.0,
            medicines=12000.0,
            consumables=7000.0,
            line_items_override=_make_line_items(
                stay_days=4,
                room_rent_per_day=4000.0,
                doctor_nursing=25000.0,
                medicines=12000.0,
                consumables=7000.0,
                proc_code="PROC-SURG-215",
                extra_items=[
                    {
                        "category": "doctor_nursing",
                        "description": "Robotic Assistant Surcharge",
                        "code": "CONS-ROB-01",
                        "quantity": 1,
                        "unit_rate": 25000.0,
                        "amount": 25000.0,
                        "is_non_payable": True,
                        "is_duplicate": False,
                    }
                ],
            ),
        ),  # total 85k, partial robotic exclusion 25k -> payout 60,000 APPROVED_WITH_DEDUCTIONS
        _new_case(
            24,
            category="date_inconsistencies",
            challenge_group="waiting_periods",
            patient_name="Nikita Deshmukh",
            gender="F",
            admission_overrides={"admission_date": "2025-04-13", "discharge_date": "2025-04-17", "stay_days": 4},
            policy_overrides={
                "waiting_periods": [
                    {
                        "name": "30-Day Initial Waiting Period",
                        "days": 30,
                        "waived_for_trauma_icd10_prefixes": ["S", "T"],
                        "clause_clear": True,
                        "on_violation": "reject",
                    }
                ]
            },
            diagnosis_codes=["A97.1"],
            procedure_codes=["PROC-MED-104"],
        ),  # day 12 < 30 non-trauma -> REJECTED recommendation / 0.0
        _new_case(
            25,
            category="policy_exclusions",
            challenge_group="waiting_periods",
            patient_name="Varun Menon",
            admission_overrides={"admission_date": "2025-04-11", "discharge_date": "2025-04-15", "stay_days": 4},
            policy_overrides={
                "waiting_periods": [
                    {
                        "name": "30-Day Initial Waiting Period",
                        "days": 30,
                        "waived_for_trauma_icd10_prefixes": ["S", "T"],
                        "clause_clear": True,
                        "on_violation": "reject",
                    }
                ]
            },
            diagnosis_codes=["S82.201A"],
            procedure_codes=["PROC-ORTH-412"],
        ),  # trauma fracture day 10 waived -> 54,000 APPROVED
        _new_case(
            26,
            category="cases_requiring_human_review",
            challenge_group="waiting_periods",
            patient_name="Swati Nair",
            gender="F",
            diagnosis_codes=["I21.4"],
            procedure_codes=["PROC-CARD-305"],
            policy_overrides={
                "continuous_coverage_years": 3.0,
                "waiting_periods": [
                    {
                        "name": "24-Month PED Waiting Period",
                        "days": 730,
                        "applies_to_pre_existing_icd10": ["I21.4"],
                        "requires_ped_history_audit": True,
                        "clause_clear": True,
                        "on_violation": "escalate",
                    }
                ],
                "exclusions_text": ["24-Month PED Waiting Period"],
            },
            room_rent_per_day=5000.0,
            doctor_nursing=60000.0,
            medicines=26000.0,
            consumables=4000.0,
        ),  # continuous coverage 3 yrs > 24 months -> cleared 110,000 APPROVED
        # 7. Missing mandatory info, date paradoxes & contradictory bills (027-033)
        _new_case(
            27,
            category="missing_mandatory_documents",
            challenge_group="missing_or_contradictory",
            patient_name="Rahul Verma",
            missing_documents=["policy_schedule"],
        ),  # missing policy_schedule -> HOLD_MISSING_DOCUMENTS
        _new_case(
            28,
            category="cases_requiring_human_review",
            challenge_group="missing_or_contradictory",
            patient_name="Kavita Patel",
            gender="F",
            policy_overrides={"room_rent_limit_per_day": None, "co_payment_pct": None},
        ),  # missing policy fields -> ESCALATE_HUMAN_REVIEW / 0.0
        _new_case(
            29,
            category="non_payable_consumables",
            challenge_group="missing_or_contradictory",
            patient_name="Mahesh Joshi",
            policy_overrides={"consumables_covered": None},
            consumables=8000.0,
        ),  # missing consumables_covered (must NOT default True!) -> ESCALATE_HUMAN_REVIEW / 0.0
        _new_case(
            30,
            category="date_inconsistencies",
            challenge_group="date_inconsistencies",
            patient_name="Pooja Singh",
            gender="F",
            admission_overrides={"admission_date": "2026-01-15", "discharge_date": "2026-01-10", "stay_days": 5},
        ),  # discharge < admission -> ESCALATE_HUMAN_REVIEW / 0.0
        _new_case(
            31,
            category="date_inconsistencies",
            challenge_group="date_inconsistencies",
            patient_name="Gaurav Mehta",
            admission_overrides={"admission_date": "2026-01-01", "discharge_date": "2026-01-05", "stay_days": 7},
        ),  # 4 calendar days != 7 billed stay_days -> ESCALATE_HUMAN_REVIEW / 0.0
        _new_case(
            32,
            category="conflicting_invoice_amounts",
            challenge_group="conflicting_invoice_amounts",
            patient_name="Shalini Malhotra",
            gender="F",
            room_rent_per_day=4000.0,
            doctor_nursing=25000.0,
            medicines=10000.0,
            consumables=3000.0,
            printed_bill_total=54000.0,
            line_items_override=_make_line_items(
                stay_days=4,
                room_rent_per_day=4000.0,
                doctor_nursing=13000.0,
                medicines=10000.0,
                consumables=3000.0,
            ),  # exactly 5 line items (<8 loophole!) summing 42,000 vs printed/subtotal 54,000 -> ESCALATE_HUMAN_REVIEW
        ),
        _new_case(
            33,
            category="conflicting_invoice_amounts",
            challenge_group="conflicting_invoice_amounts",
            patient_name="Ashish Gupta",
            medicines=-1500.0,
        ),  # negative billing -> ESCALATE_HUMAN_REVIEW / 0.0
        # 8. Medical coherence, fraud indicators & ambiguous policy clauses (034-040)
        _new_case(
            34,
            category="medical_code_inconsistencies",
            challenge_group="medical_code_inconsistencies",
            patient_name="Deepika Chatterjee",
            gender="F",
            diagnosis_codes=["K35.80"],  # Appendicitis
            procedure_codes=["PROC-OPHT-109"],  # Cataract Phaco!
        ),  # incompatible clinical pairing -> ESCALATE_HUMAN_REVIEW / 0.0
        _new_case(
            35,
            category="medical_code_inconsistencies",
            challenge_group="medical_code_inconsistencies",
            patient_name="Kunal Shetty",
            diagnosis_codes=["Z99.95X"],
            procedure_codes=["PROC-UNK-955"],
        ),  # unrecognized medical codes -> ESCALATE_HUMAN_REVIEW / 0.0
        _new_case(
            36,
            category="duplicate_bills",
            challenge_group="fraud_indicators",
            patient_name="Sandeep Mukherjee",
            admission_overrides={"admission_date": "2026-01-10", "discharge_date": "2026-01-12", "stay_days": 2},
            room_rent_per_day=5000.0,
            doctor_nursing=65000.0,
            medicines=25000.0,
            consumables=60000.0,
            duplicate_documents=["hospital_bill"],
            consistency_issues=[{"issue_type": "duplicate_bill", "documents_involved": ["hospital_bill"], "details": "Duplicate hospital bill submitted"}],
        ),  # high fraud risk, must NOT auto-reject -> ESCALATE_HUMAN_REVIEW / 0.0
        _new_case(
            37,
            category="fraud_indicators",
            challenge_group="fraud_indicators",
            patient_name="Anand Rao",
            diagnosis_codes=["I21.4"],
            procedure_codes=["PROC-CARD-305"],
            policy_overrides={"sum_insured_total": 1000000.0, "room_rent_limit_per_day": 8000.0},
            room_rent_per_day=6400.0,
            doctor_nursing=175000.0,
            medicines=55000.0,
            consumables=22400.0,
        ),  # legitimate high-cost cardiac ICU negative control (low fraud risk, ~1.69x typical, cons 8.1%) -> APPROVED 278,000
        _new_case(
            38,
            category="ambiguous_policy_clauses",
            challenge_group="ambiguous_policy_clauses",
            patient_name="Vidya Kamble",
            gender="F",
            policy_overrides={
                "sum_insured_total": 1000000.0,
                "room_rent_limit_per_day": "ambiguous",
                "room_rent_clause_mode": "ambiguous_higher_or_lower",
                "room_rent_clause_text": "1% of Sum Insured (INR 10,000/day) or INR 5,000/day (clause selector unspecified)",
            },
            room_rent_per_day=7500.0,
        ),  # ambiguous room-rent selector -> ESCALATE_HUMAN_REVIEW / 0.0
        _new_case(
            39,
            category="ambiguous_policy_clauses",
            challenge_group="ambiguous_policy_clauses",
            patient_name="Prashant Pawar",
            age=62,
            policy_overrides={
                "co_payment_pct": "ambiguous",
                "co_payment_conflict_note": "Schedule states 0% co-payment; endorsement notes optional 15% senior co-pay for age >= 60 unless waived (no waiver attached).",
            },
        ),  # ambiguous co-payment conflict -> ESCALATE_HUMAN_REVIEW / 0.0
        _new_case(
            40,
            category="ambiguous_policy_clauses",
            challenge_group="ambiguous_policy_clauses",
            patient_name="Bhavna Banerjee",
            gender="F",
            admission_overrides={"admission_date": "2026-03-30", "discharge_date": "2026-04-03", "stay_days": 4},
            policy_overrides={
                "policy_start_date": "2025-04-01",
                "policy_end_date": "2026-03-31",
                "cross_expiry_rule": "ambiguous",
            },
        ),  # stay spans policy expiry without pro-rata clause -> ESCALATE_HUMAN_REVIEW / 0.0
    ]
    return cases


def _verify_expected_assertions(all_cases: list[dict[str, Any]], gt_results: list[dict[str, Any]]) -> None:
    """Explicit sanity assertions verifying hand-derived expectations on key boundaries."""
    by_id = {g["case_id"]: g for g in gt_results}
    expected_spot = {
        "C-7781": ("APPROVED_WITH_DEDUCTIONS", 63000.0),
        "CLM-0180": ("APPROVED", 72900.0),
        "CLM-0186": ("APPROVED_WITH_DEDUCTIONS", 63092.31),
        "CLM-0190": ("APPROVED_WITH_DEDUCTIONS", 72960.0),
        "CLM-0177": ("APPROVED_WITH_DEDUCTIONS", 52100.0),
        "CLM-0181": ("HOLD_MISSING_DOCUMENTS", 0.0),
        "CLM-0236": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "CLM-0198": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "CLM-0187": ("REJECTED", 0.0),
        "CLM-0210": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-001": ("APPROVED", 62000.0),
        "EVAL-P3-002": ("APPROVED", 35500.0),
        "EVAL-P3-003": ("APPROVED_WITH_DEDUCTIONS", 42400.0),
        "EVAL-P3-004": ("APPROVED_WITH_DEDUCTIONS", 50400.0),
        "EVAL-P3-005": ("APPROVED", 78000.0),
        "EVAL-P3-006": ("APPROVED_WITH_DEDUCTIONS", 87000.0),
        "EVAL-P3-007": ("APPROVED_WITH_DEDUCTIONS", 36000.0),
        "EVAL-P3-008": ("APPROVED_WITH_DEDUCTIONS", 57000.0),
        "EVAL-P3-009": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-010": ("APPROVED", 60000.0),
        "EVAL-P3-011": ("APPROVED_WITH_DEDUCTIONS", 0.0),
        "EVAL-P3-012": ("APPROVED_WITH_DEDUCTIONS", 37916.38),
        "EVAL-P3-013": ("REJECTED", 0.0),
        "EVAL-P3-014": ("APPROVED", 60000.0),
        "EVAL-P3-015": ("APPROVED_WITH_DEDUCTIONS", 54000.0),
        "EVAL-P3-016": ("APPROVED", 50000.0),
        "EVAL-P3-017": ("APPROVED", 80000.0),
        "EVAL-P3-018": ("APPROVED_WITH_DEDUCTIONS", 60000.0),
        "EVAL-P3-019": ("APPROVED_WITH_DEDUCTIONS", 90000.0),
        "EVAL-P3-020": ("APPROVED_WITH_DEDUCTIONS", 100000.0),
        "EVAL-P3-021": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-022": ("REJECTED", 0.0),
        "EVAL-P3-023": ("APPROVED_WITH_DEDUCTIONS", 60000.0),
        "EVAL-P3-024": ("REJECTED", 0.0),
        "EVAL-P3-025": ("APPROVED", 54000.0),
        "EVAL-P3-026": ("APPROVED", 110000.0),
        "EVAL-P3-027": ("HOLD_MISSING_DOCUMENTS", 0.0),
        "EVAL-P3-028": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-029": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-030": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-031": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-032": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-033": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-034": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-035": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-036": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-037": ("APPROVED", 278000.0),
        "EVAL-P3-038": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-039": ("ESCALATE_HUMAN_REVIEW", 0.0),
        "EVAL-P3-040": ("ESCALATE_HUMAN_REVIEW", 0.0),
    }
    for cid, (exp_out, exp_pay) in expected_spot.items():
        g = by_id[cid]
        assert g["expected_outcome"] == exp_out, f"{cid}: got {g['expected_outcome']} != {exp_out}"
        assert abs(g["expected_payout"] - exp_pay) <= 0.01, f"{cid}: got {g['expected_payout']} != {exp_pay}"

    # Verify zero train leakage
    for c in all_cases:
        assert c["source_split"] != "train", f"Train leakage detected: {c['case_id']}"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    existing_cases = [_convert_existing_case(cid) for cid in EXISTING_CASE_IDS]
    new_cases = _build_40_new_cases()
    all_cases = existing_cases + new_cases
    assert len(all_cases) == 56, f"Expected 56 cases, got {len(all_cases)}"

    gt_results = [evaluate_case_oracle(c) for c in all_cases]
    _verify_expected_assertions(all_cases, gt_results)

    # Enrich cases summary cleanly without altering independent oracle ownership
    (OUT_DIR / "semantic_test_cases.json").write_text(
        json.dumps(
            {
                "version": "phase3_v1",
                "total_cases": len(all_cases),
                "existing_reaudited_count": len(existing_cases),
                "independent_structured_count": len(new_cases),
                "train_leakage_count": 0,
                "cases": all_cases,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    (OUT_DIR / "ground_truth_calculations.json").write_text(
        json.dumps(
            {
                "oracle_module": "suraksha_claim_processor.phase3_oracle (Fraction + Decimal HALF_EVEN; zero production imports)",
                "total_cases": len(gt_results),
                "outcome_counts": dict(sorted(Counter(g["expected_outcome"] for g in gt_results).items())),
                "calculations": gt_results,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    cat_counts = Counter(c["category"] for c in all_cases)
    out_counts = Counter(g["expected_outcome"] for g in gt_results)

    audit_lines = [
        "# Phase 3 Dataset Audit & 56-Case Construction Report",
        "",
        "## 1. Existing 250-Claim Dataset & C-7781 Audit Summary",
        "- **Existing corpus:** `250` synthetic claims (`175` train `CLM-0001..0175`, `37` validation `CLM-0176..0212`, `38` test `CLM-0213..0250`) + `1` preserved case study `C-7781`. Zero split overlap by `claim_id`, `patient_id`, or `policy_id`.",
        "- **Structural & circularity risks identified:**",
        "  1. Zero sum-insured capping/exhaustion cases (`0/251` claims with `sum_insured_cap_deduction > 0`).",
        "  2. Zero active non-consumable policy-exclusion deductions (`0/251` claims with `other_exclusions_deduction > 0`).",
        "  3. Zero multi-deduction cases in the 250 primary corpus (only `C-7781` combines `>= 2` deduction types).",
        "  4. Missing boundary tests: zero narrow room-rent overshoot (`0 < excess <= 500`), zero `100%` co-payment, zero `remaining_sum_insured`, zero `discharge_date < admission_date` or intra-doc `stay_days` paradoxes, zero `<8` line-item arithmetic tests, zero ambiguous policy clauses, and zero diagnosis–procedure semantic mismatch.",
        "  5. Ground-truth generator (`scripts/build_dataset.py`) and validator (`scripts/validate_dataset.py`) re-encode the same simplified payout formula assumptions as `src/suraksha_claim_processor/financials.py`.",
        "",
        "## 2. Re-Audited Legacy Anomalies Preserved Without Overwriting Originals",
        "",
        "| Claim ID | Original Scenario | Legacy GT Anomaly Flagged | Independent Re-Audit Resolution |",
        "|---|---|---|---|",
    ]
    for cid, note in LEGACY_ANOMALIES.items():
        audit_lines.append(f"| `{cid}` | `{next(c['original_scenario'] for c in existing_cases if c['case_id'] == cid)}` | {note['issue']} | {note['independent_resolution']} |")

    audit_lines.extend(
        [
            "",
            "## 3. Phase 3 Independent 56-Case Evaluation Suite Composition",
            f"- **Total cases:** `{len(all_cases)}` (`16` re-audited PDF-backed existing cases from `case_study`/`validation`/`test` + `40` independent structured `EVAL-P3-001..040` cases).",
            f"- **Train split leakage:** `0` cases from `train` (`CLM-0001..0175`).",
            "",
            "### Category Breakdown",
            "",
            "| Category | Case Count |",
            "|---|---:|",
        ]
    )
    for k, v in sorted(cat_counts.items()):
        audit_lines.append(f"| `{k}` | {v} |")

    audit_lines.extend(
        [
            "",
            "### Ground-Truth Outcome Distribution",
            "",
            "| Expected Outcome | Count |",
            "|---|---:|",
        ]
    )
    for k, v in sorted(out_counts.items()):
        audit_lines.append(f"| `{k}` | {v} |")

    audit_lines.append("")
    (OUT_DIR / "dataset_audit.md").write_text("\n".join(audit_lines), encoding="utf-8")
    print(f"Generated {len(all_cases)} cases and {len(gt_results)} independent oracle calculations in {OUT_DIR}")
    print("Category counts:", dict(sorted(cat_counts.items())))
    print("Outcome counts:", dict(sorted(out_counts.items())))


if __name__ == "__main__":
    main()
