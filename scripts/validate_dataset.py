#!/usr/bin/env python3
"""Automated integrity, schema, split-leakage, and financial validator for Suraksha dataset."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import jsonschema
import pymupdf
from referencing import Registry, Resource

REPO_ROOT = Path(__file__).resolve().parent.parent

def _independent_reconcile_payout(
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
    """Independent allowed-amount reconciliation check (does not import production financials)."""
    room_total = round(stay_days * room_rent_per_day, 2)
    reconciled_total = round(room_total + doctor_nursing + medicines + consumables, 2)
    if room_rent_limit > 0 and room_rent_per_day > room_rent_limit:
        allowed_room = round(stay_days * room_rent_limit, 2)
        allowed_doc = round(doctor_nursing * (room_rent_limit / room_rent_per_day), 2)
    else:
        allowed_room = room_total
        allowed_doc = round(doctor_nursing, 2)
    allowed_cons = round(consumables, 2) if consumables_covered else 0.0
    eligible_before_cap = round(allowed_room + allowed_doc + medicines + allowed_cons, 2)
    eligible = round(min(eligible_before_cap, sum_insured), 2)
    net_payout = round(eligible * (1.0 - co_payment_pct / 100.0), 2)
    copay_ded = round(eligible - net_payout, 2)
    if policy_status != "active":
        return {
            "reconciled_line_items_total": reconciled_total,
            "room_rent_excess_deduction": round(room_total - allowed_room, 2),
            "proportionate_deduction": round(doctor_nursing - allowed_doc, 2),
            "excluded_consumables_deduction": round(consumables - allowed_cons, 2),
            "expected_eligible_amount": 0.0,
            "co_payment_deduction": copay_ded,
            "expected_deductions": reconciled_total,
            "net_calculated_payout": net_payout,
            "expected_payout": 0.0,
        }
    return {
        "reconciled_line_items_total": reconciled_total,
        "room_rent_excess_deduction": round(room_total - allowed_room, 2),
        "proportionate_deduction": round(doctor_nursing - allowed_doc, 2),
        "excluded_consumables_deduction": round(consumables - allowed_cons, 2),
        "expected_eligible_amount": eligible,
        "co_payment_deduction": copay_ded,
        "expected_deductions": round(reconciled_total - net_payout, 2),
        "net_calculated_payout": net_payout,
        "expected_payout": 0.0 if hold_or_reject else net_payout,
    }

EXPECTED_SPLITS = {"train": (175, 875), "validation": (37, 185), "test": (38, 190)}
EXPECTED_SCENARIOS = {
    "complete_valid",
    "missing_claim_form",
    "missing_discharge_summary",
    "missing_hospital_bill",
    "duplicate_bill",
    "mismatched_identifiers",
    "incorrect_bill_totals",
    "invalid_policy_number",
    "policy_expired",
    "room_rent_limit_exceeded",
    "co_payment_applicable",
    "excluded_consumables",
    "unrecognized_medical_codes",
    "inconsistent_diagnosis",
    "unusually_high_billing",
    "duplicate_procedures",
    "suspicious_claim_patterns",
    "missing_or_unreadable_amounts",
    "conflicting_dates",
    "multi_doc_inconsistent_values",
    "human_review_required",
}


def validate_dataset() -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    claim_schema_path = REPO_ROOT / "data" / "schemas" / "claim.schema.json"
    doc_schema_path = REPO_ROOT / "data" / "schemas" / "document.schema.json"
    claim_schema = json.loads(claim_schema_path.read_text(encoding="utf-8"))
    doc_schema = json.loads(doc_schema_path.read_text(encoding="utf-8"))

    registry = Registry().with_resources(
        [
            (doc_schema["$id"], Resource.from_contents(doc_schema)),
            ("document.schema.json", Resource.from_contents(doc_schema)),
            (claim_schema["$id"], Resource.from_contents(claim_schema)),
        ]
    )
    validator = jsonschema.Draft202012Validator(claim_schema, registry=registry)

    # 1. Source & license attribution checks
    sources_md = REPO_ROOT / "data" / "sources" / "SOURCES_AND_LICENSES.md"
    if not sources_md.exists() or sources_md.stat().st_size == 0:
        errors.append("Missing or empty data/sources/SOURCES_AND_LICENSES.md")

    raw_base = REPO_ROOT / "data" / "raw" / "permitted_public_datasets"
    for req_sub in ("synthea_100_csv", "cms_de_synpuf_sample1", "cord_v2_sample"):
        if not (raw_base / req_sub).exists():
            warnings.append(f"Optional raw seed directory missing: {req_sub}")
    cord_attr = raw_base / "cord_v2_sample" / "ATTRIBUTION.md"
    if (raw_base / "cord_v2_sample").exists() and not cord_attr.exists():
        errors.append("Missing CORD v2 ATTRIBUTION.md")
    for forbidden_dir in ("sroie", "funsd"):
        if (raw_base / forbidden_dir).exists():
            errors.append(f"Restricted dataset directory unexpectedly present: {forbidden_dir}")

    # 2. Load annotation files across splits + case study
    all_claims: list[dict[str, Any]] = []
    split_claim_ids: dict[str, set[str]] = defaultdict(set)
    split_patient_ids: dict[str, set[str]] = defaultdict(set)
    split_policy_ids: dict[str, set[str]] = defaultdict(set)
    split_doc_counts: Counter[str] = Counter()
    split_claim_counts: Counter[str] = Counter()
    seen_doc_ids: set[str] = set()
    seen_filenames: set[str] = set()
    seen_relpaths: set[str] = set()
    scenario_counts: Counter[str] = Counter()
    scenario_by_split: dict[str, set[str]] = defaultdict(set)

    schema_errors = 0
    financial_errors = 0
    file_errors = 0

    for split in ("train", "validation", "test"):
        ann_dir = REPO_ROOT / "data" / "annotations" / split
        gen_claims_dir = REPO_ROOT / "data" / "generated" / split / "claims"
        ann_files = sorted(ann_dir.glob("*.json"))
        disk_claim_dirs = {d.name for d in gen_claims_dir.iterdir() if d.is_dir()} if gen_claims_dir.exists() else set()
        ann_claim_ids = {p.stem for p in ann_files}
        if disk_claim_dirs != ann_claim_ids:
            errors.append(
                f"Split '{split}' mismatch between generated dirs ({len(disk_claim_dirs)}) and annotations ({len(ann_claim_ids)})"
            )

        for p in ann_files:
            try:
                rec = json.loads(p.read_text(encoding="utf-8"))
            except Exception as exc:
                errors.append(f"Invalid JSON in {p}: {exc}")
                continue
            all_claims.append(rec)

            # Schema validation
            errs = list(validator.iter_errors(rec))
            if errs:
                schema_errors += len(errs)
                errors.append(f"Schema error in {p.name}: {errs[0].message}")

            cid = rec["claim_id"]
            if rec["split"] != split:
                errors.append(f"Claim {cid} split mismatch: {rec['split']} != {split}")
            if rec.get("is_case_study"):
                errors.append(f"Case study claim {cid} leaked into split {split}")

            split_claim_counts[split] += 1
            split_claim_ids[split].add(cid)
            split_patient_ids[split].add(rec["patient"]["patient_id"])
            split_policy_ids[split].add(rec["policy"]["policy_id"])
            scenario_counts[rec["scenario"]] += 1
            scenario_by_split[split].add(rec["scenario"])

            # Document count and actual files on disk
            docs = rec["documents"]
            if len(docs) != rec["expected_document_count"]:
                errors.append(
                    f"Claim {cid} expected {rec['expected_document_count']} docs, annotation lists {len(docs)}"
                )
            claim_disk_pdfs = sorted((gen_claims_dir / cid).glob("*.pdf")) if (gen_claims_dir / cid).exists() else []
            if {f.name for f in claim_disk_pdfs} != {d["filename"] for d in docs}:
                errors.append(f"Claim {cid} disk PDFs do not match annotation documents")

            split_doc_counts[split] += len(docs)

            for d in docs:
                if d["document_id"] in seen_doc_ids:
                    errors.append(f"Duplicate document_id: {d['document_id']}")
                seen_doc_ids.add(d["document_id"])
                if d["filename"] in seen_filenames:
                    errors.append(f"Duplicate filename: {d['filename']}")
                seen_filenames.add(d["filename"])
                if d["relative_path"] in seen_relpaths:
                    errors.append(f"Duplicate relative_path: {d['relative_path']}")
                seen_relpaths.add(d["relative_path"])

                fpath = REPO_ROOT / d["relative_path"]
                if not fpath.exists():
                    file_errors += 1
                    errors.append(f"Missing document file: {d['relative_path']}")
                    continue
                raw_bytes = fpath.read_bytes()
                if len(raw_bytes) == 0 or not raw_bytes.startswith(b"%PDF-"):
                    file_errors += 1
                    errors.append(f"Empty or invalid PDF header: {d['relative_path']}")
                    continue
                if hashlib.sha256(raw_bytes).hexdigest() != d["sha256"]:
                    file_errors += 1
                    errors.append(f"SHA256 mismatch for {d['relative_path']}")
                try:
                    pdf_doc = pymupdf.open(fpath)
                    if len(pdf_doc) != d["page_count"]:
                        file_errors += 1
                        errors.append(f"Page count mismatch for {d['relative_path']}")
                    pdf_doc.close()
                except Exception as exc:
                    file_errors += 1
                    errors.append(f"Corrupted PDF {d['relative_path']}: {exc}")

            # Financial reconciliation verification
            b = rec["billing"]
            pol = rec["policy"]
            adm = rec["admission"]
            fin = rec["financial_reconciliation"]

            expected_items_sum = round(sum(it["amount"] for it in b["line_items"]), 2)
            if abs(expected_items_sum - b["line_items_total"]) > 0.01:
                financial_errors += 1
                errors.append(f"Claim {cid} line_items_total mismatch: {expected_items_sum} != {b['line_items_total']}")

            hold_or_reject = rec["ground_truth_outcome"]["expected_outcome"] in (
                "HOLD_MISSING_DOCUMENTS",
                "REJECTED",
                "ESCALATE_HUMAN_REVIEW",
            )
            recalc = _independent_reconcile_payout(
                stay_days=adm["stay_days"],
                room_rent_per_day=b["room_rent_per_day"],
                doctor_nursing=b["doctor_nursing"],
                medicines=b["medicines"],
                consumables=b["consumables"],
                sum_insured=pol["sum_insured"],
                room_rent_limit=pol["room_rent_limit"],
                co_payment_pct=pol["co_payment_pct"],
                consumables_covered=pol["consumables_covered"],
                policy_status=pol["policy_status"],
                hold_or_reject=hold_or_reject,
            )
            for k in (
                "reconciled_line_items_total",
                "room_rent_excess_deduction",
                "proportionate_deduction",
                "excluded_consumables_deduction",
                "expected_eligible_amount",
                "co_payment_deduction",
                "expected_deductions",
                "net_calculated_payout",
                "expected_payout",
            ):
                if abs(recalc[k] - fin[k]) > 0.02:
                    financial_errors += 1
                    errors.append(f"Claim {cid} financial mismatch on {k}: {recalc[k]} != {fin[k]}")

            if rec["ground_truth_outcome"]["confirmed_fraud"] is not False:
                errors.append(f"Claim {cid} violates confirmed_fraud=false rule")

    # 3. Check split counts and leakage
    for sp, (exp_claims, exp_docs) in EXPECTED_SPLITS.items():
        if split_claim_counts[sp] != exp_claims:
            errors.append(f"Split {sp} claim count {split_claim_counts[sp]} != {exp_claims}")
        if split_doc_counts[sp] != exp_docs:
            errors.append(f"Split {sp} document count {split_doc_counts[sp]} != {exp_docs}")

    splits_list = ["train", "validation", "test"]
    leakage_detected = False
    for i in range(len(splits_list)):
        for j in range(i + 1, len(splits_list)):
            s1, s2 = splits_list[i], splits_list[j]
            for label, mapping in [
                ("claim_id", split_claim_ids),
                ("patient_id", split_patient_ids),
                ("policy_id", split_policy_ids),
            ]:
                overlap = mapping[s1] & mapping[s2]
                if overlap:
                    leakage_detected = True
                    errors.append(f"Split leakage ({label}) between {s1} and {s2}: {sorted(overlap)[:5]}")

    # 4. Scenario coverage across all splits
    missing_scenarios = EXPECTED_SCENARIOS - set(scenario_counts.keys())
    if missing_scenarios:
        errors.append(f"Missing required scenarios: {sorted(missing_scenarios)}")
    for sp in splits_list:
        miss_sp = EXPECTED_SCENARIOS - scenario_by_split[sp]
        if miss_sp:
            warnings.append(f"Split {sp} missing scenarios: {sorted(miss_sp)}")

    # 5. Manifest consistency
    claims_csv_path = REPO_ROOT / "data" / "manifests" / "claims.csv"
    docs_csv_path = REPO_ROOT / "data" / "manifests" / "documents.csv"
    with open(claims_csv_path, newline="", encoding="utf-8") as f:
        csv_claims = list(csv.DictReader(f))
    with open(docs_csv_path, newline="", encoding="utf-8") as f:
        csv_docs = list(csv.DictReader(f))

    if len(csv_claims) != len(all_claims):
        errors.append(f"claims.csv rows ({len(csv_claims)}) != annotation count ({len(all_claims)})")
    total_primary_docs = sum(split_doc_counts.values())
    if len(csv_docs) != total_primary_docs:
        errors.append(f"documents.csv rows ({len(csv_docs)}) != document count ({total_primary_docs})")

    # 6. Case study C-7781 verification
    c7781_gt = REPO_ROOT / "data" / "case_studies" / "C-7781" / "C-7781_ground_truth.json"
    c7781_valid = False
    if c7781_gt.exists():
        c7781_rec = json.loads(c7781_gt.read_text(encoding="utf-8"))
        c7781_errs = list(validator.iter_errors(c7781_rec))
        if c7781_errs:
            errors.append(f"C-7781 schema error: {c7781_errs[0].message}")
        else:
            for d in c7781_rec["documents"]:
                if not (REPO_ROOT / d["relative_path"]).exists():
                    errors.append(f"Missing C-7781 document: {d['relative_path']}")
            # Verify C-7781 against independent hand-calculated assignment figures
            c7781_fin = c7781_rec["financial_reconciliation"]
            if (
                abs(c7781_fin["gross_claimed_amount"] - 103000.0) > 0.01
                or abs(c7781_fin["expected_eligible_amount"] - 70000.0) > 0.01
                or abs(c7781_fin["expected_deductions"] - 40000.0) > 0.01
                or abs(c7781_fin["expected_payout"] - 63000.0) > 0.01
            ):
                errors.append(f"C-7781 financial mismatch against assignment expectation (63000.0): {c7781_fin}")
            c7781_valid = True
    else:
        warnings.append("Case study C-7781 ground truth file not found")

    report = {
        "validation_passed": len(errors) == 0,
        "actual_primary_claims": len(all_claims),
        "actual_primary_documents": total_primary_docs,
        "case_study_c7781_valid": c7781_valid,
        "splits": {
            sp: {"claims": split_claim_counts[sp], "documents": split_doc_counts[sp]}
            for sp in splits_list
        },
        "scenario_count_distinct": len(scenario_counts),
        "scenario_counts": dict(sorted(scenario_counts.items())),
        "split_leakage_detected": leakage_detected,
        "schema_errors": schema_errors,
        "file_errors": file_errors,
        "financial_reconciliation_errors": financial_errors,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
    }

    out_path = REPO_ROOT / "data" / "manifests" / "validation_report.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    rep = validate_dataset()
    print(json.dumps(rep, indent=2))
    if not rep["validation_passed"]:
        sys.exit(1)
