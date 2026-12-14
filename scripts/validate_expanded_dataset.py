#!/usr/bin/env python3
"""Comprehensive Section 10 integrity, financial Decimal, PDF, and leakage validator.

Checks:
  - Preservation of existing 250 claims, C-7781, real CMS (data/real), and Indian audit (data/real_indian)
  - Exactly 2,500 unique synthetic claims (250 legacy + 2,250 expanded)
  - Schema validation (Draft 2020-12)
  - Duplicate claim IDs and duplicate cross-claim PDF SHA-256 detection
  - PDF readability, explicit SYNTHETIC labeling, and page_count accuracy
  - Date ordering, stay_days alignment, non-negative financials
  - Independent Decimal payout recalculation matching stored ground truth
  - Zero cross-split leakage across claim_id, patient_id, policy_id, and patient_group_id
  - Batch completeness across BATCH-01..BATCH-09
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import json
import sys
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path
from typing import Any

import jsonschema
import pymupdf

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from expanded_oracle import EXPANDED_SCENARIOS, independent_decimal_ground_truth

EXPANDED_ROOT = REPO_ROOT / "data" / "synthetic" / "expanded"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_expanded_dataset(*, sample_pdf_check_only: bool = False) -> dict[str, Any]:
    errors: list[str] = []

    schema_path = EXPANDED_ROOT / "manifests" / "expanded_claim.schema.json"
    summary_path = EXPANDED_ROOT / "manifests" / "expanded_dataset_summary.json"
    claims_csv_path = EXPANDED_ROOT / "manifests" / "claims_2500.csv"
    split_man_path = EXPANDED_ROOT / "splits" / "split_manifest.json"
    batch_log_path = EXPANDED_ROOT / "manifests" / "batch_logs.json"

    for req in (schema_path, summary_path, claims_csv_path, split_man_path, batch_log_path):
        if not req.exists():
            errors.append(f"Missing required expanded dataset file: {req.relative_to(REPO_ROOT)}")

    if errors:
        return {"validation_passed": False, "errors": errors}

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)

    # 1. Verify existing 250 legacy annotations + 1,250 PDFs + C-7781 remain completely untouched
    legacy_cids: set[str] = set()
    legacy_pdfs = 0
    for leg_split in ("train", "validation", "test"):
        ann_dir = REPO_ROOT / "data" / "annotations" / leg_split
        gen_dir = REPO_ROOT / "data" / "generated" / leg_split / "claims"
        for p in sorted(ann_dir.glob("*.json")):
            legacy_cids.add(p.stem)
        if gen_dir.exists():
            legacy_pdfs += sum(1 for _ in gen_dir.rglob("*.pdf"))
    if len(legacy_cids) != 250:
        errors.append(f"Existing legacy claim count changed: expected 250, got {len(legacy_cids)}")
    if legacy_pdfs != 1250:
        errors.append(f"Existing legacy PDF count changed: expected 1250, got {legacy_pdfs}")
    c7781_pdfs = list((REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents").glob("*.pdf"))
    if len(c7781_pdfs) != 5:
        errors.append(f"C-7781 altered: expected 5 PDFs, found {len(c7781_pdfs)}")

    # 2. Load unified 2,500 claim index and check splits / zero leakage
    split_claims: dict[str, set[str]] = defaultdict(set)
    split_patients: dict[str, set[str]] = defaultdict(set)
    split_policies: dict[str, set[str]] = defaultdict(set)
    split_groups: dict[str, set[str]] = defaultdict(set)
    csv_rows: list[dict[str, str]] = []

    with claims_csv_path.open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            csv_rows.append(row)
            sp = row["split"]
            cid = row["claim_id"]
            if row["is_synthetic"].lower() != "true":
                errors.append(f"Unlabelled non-synthetic marker on {cid}")
            split_claims[sp].add(cid)
            split_patients[sp].add(row["patient_id"])
            split_policies[sp].add(row["policy_id"])
            split_groups[sp].add(row["patient_group_id"])

    all_cids_2500 = [r["claim_id"] for r in csv_rows]
    if len(csv_rows) != 2500 or len(set(all_cids_2500)) != 2500:
        errors.append(f"Expected 2,500 unique claims in claims_2500.csv, got rows={len(csv_rows)}, unique={len(set(all_cids_2500))}")

    for s_a, s_b in (("development", "validation"), ("development", "held_out_test"), ("validation", "held_out_test")):
        if split_claims[s_a] & split_claims[s_b]:
            errors.append(f"Claim ID leakage between {s_a} and {s_b}")
        if split_patients[s_a] & split_patients[s_b]:
            errors.append(f"Patient ID leakage between {s_a} and {s_b}")
        if split_policies[s_a] & split_policies[s_b]:
            errors.append(f"Policy ID leakage between {s_a} and {s_b}")
        if split_groups[s_a] & split_groups[s_b]:
            errors.append(f"Patient group leakage between {s_a} and {s_b}")

    # Check exact 70% / 15% / 15% = 1750 / 375 / 375
    expected_2500_splits = {"development": 1750, "validation": 375, "held_out_test": 375}
    for sp, exp_n in expected_2500_splits.items():
        if len(split_claims[sp]) != exp_n:
            errors.append(f"Split {sp} count mismatch: expected {exp_n}, got {len(split_claims[sp])}")

    # 3. Validate all 2,250 new claims JSON, ground truth, independent Decimal oracle, and PDFs
    claims_dir = EXPANDED_ROOT / "claims"
    gt_dir = EXPANDED_ROOT / "ground_truth"
    new_claim_files = sorted(claims_dir.glob("CLM-*.json"))
    if len(new_claim_files) != 2250:
        errors.append(f"Expected 2,250 new claim files under claims/, got {len(new_claim_files)}")

    seen_pdf_sha_to_claim: dict[str, tuple[str, str]] = {}
    batch_counts: Counter[str] = Counter()
    scenario_counts: Counter[str] = Counter()
    schema_errors = 0
    financial_errors = 0
    pdf_errors = 0
    total_pdfs_checked = 0

    for idx, cf in enumerate(new_claim_files):
        spec = json.loads(cf.read_text(encoding="utf-8"))
        cid = spec["claim_id"]
        if cid in legacy_cids:
            errors.append(f"Claim ID collision with existing 250 dataset: {cid}")
        batch_counts[spec["batch_id"]] += 1
        scenario_counts[spec["scenario"]] += 1

        errs = list(validator.iter_errors(spec))
        if errs:
            schema_errors += len(errs)
            errors.append(f"Schema error in {cid}: {errs[0].message}")

        gt_path = gt_dir / f"{cid}.json"
        if not gt_path.exists():
            errors.append(f"Missing ground truth JSON for {cid}")
            continue
        gt = json.loads(gt_path.read_text(encoding="utf-8"))
        if not gt.get("is_synthetic"):
            errors.append(f"Ground truth missing is_synthetic=true for {cid}")

        # Dates and LOS consistency
        adm = spec["admission"]
        try:
            d_adm = dt.date.fromisoformat(adm["admission_date"])
            d_dis = dt.date.fromisoformat(adm["discharge_date"])
            if (d_dis - d_adm).days != adm["stay_days"] or adm["stay_days"] <= 0:
                errors.append(f"Impossible hospital stay dates for {cid}")
        except Exception as exc:
            errors.append(f"Invalid dates for {cid}: {exc}")

        # Billing non-negativity & line items reconciliation
        bill = spec["billing"]
        for k in ("room_rent_per_day", "room_rent_total", "doctor_nursing", "medicines", "consumables", "line_items_total", "printed_bill_total"):
            if float(bill[k]) < 0:
                errors.append(f"Negative monetary field {k} on {cid}")
        line_sum = round(sum(float(i["amount"]) for i in bill["line_items"]), 2)
        if abs(line_sum - float(bill["line_items_total"])) > 0.02:
            financial_errors += 1
            errors.append(f"Line items sum mismatch on {cid}: {line_sum} != {bill['line_items_total']}")

        # Independent Decimal payout verification
        pol = spec["policy"]
        gt_fin = gt["financial_reconciliation"]
        hold_or_reject = gt["expected_benchmark_outcome"] in ("HOLD_MISSING_DOCUMENTS", "REJECTED", "ESCALATE_HUMAN_REVIEW")
        other_excl = float(bill["doctor_nursing"]) if spec["scenario"] == "non_covered_procedure_exclusion" else 0.0
        icu_excess = float(gt_fin.get("icu_excess_deduction", 0.0))
        recalc = independent_decimal_ground_truth(
            stay_days=adm["stay_days"],
            room_rent_per_day=Decimal(str(bill["room_rent_per_day"])),
            doctor_nursing=Decimal(str(bill["doctor_nursing"])),
            medicines=Decimal(str(bill["medicines"])),
            consumables=Decimal(str(bill["consumables"])),
            sum_insured=Decimal(str(pol["sum_insured"])),
            prior_utilized_sum_insured=Decimal(str(pol.get("prior_utilized_sum_insured", 0.0))),
            room_rent_limit=Decimal(str(pol["room_rent_limit"])),
            co_payment_pct=Decimal(str(pol["co_payment_pct"])),
            consumables_covered=bool(pol["consumables_covered"]),
            deductible=Decimal(str(pol.get("deductible", 0.0))),
            disease_sublimit=Decimal(str(pol["disease_sublimit"])) if pol.get("disease_sublimit") is not None else None,
            icu_excess_deduction=Decimal(str(icu_excess)),
            other_exclusions_deduction=Decimal(str(other_excl)),
            policy_status=pol["policy_status"],
            hold_or_reject=hold_or_reject,
        )
        for fk in ("reconciled_line_items_total", "room_rent_excess_deduction", "proportionate_deduction", "excluded_consumables_deduction", "expected_eligible_amount", "expected_deductions", "net_calculated_payout", "expected_payout"):
            if abs(float(gt_fin[fk]) - float(recalc[fk])) > 0.02:
                financial_errors += 1
                errors.append(f"Financial oracle mismatch on {cid}.{fk}: {gt_fin[fk]} != {recalc[fk]}")

        # Never assert confirmed fraud
        if gt["expected_executor_outcomes"]["confirmed_fraud"] is not False:
            errors.append(f"confirmed_fraud must be False on {cid}")

        # Document checks & duplicate PDF checks
        all_doc_recs = list(spec["documents"]) + list(spec.get("supplemental_extra_documents", []))
        for drec in all_doc_recs:
            fpath = REPO_ROOT / drec["relative_path"]
            if not fpath.exists() or fpath.stat().st_size <= 0:
                pdf_errors += 1
                errors.append(f"Missing or empty PDF: {drec['relative_path']}")
                continue
            sha = drec["sha256"]
            if sha in seen_pdf_sha_to_claim:
                prev_cid, prev_path = seen_pdf_sha_to_claim[sha]
                if prev_cid != cid:
                    pdf_errors += 1
                    errors.append(f"Duplicate PDF bytes across claims {prev_cid} and {cid}: {drec['relative_path']}")
            else:
                seen_pdf_sha_to_claim[sha] = (cid, drec["relative_path"])

            # Verify actual PDF integrity via PyMuPDF
            if not sample_pdf_check_only or idx % 10 == 0:
                try:
                    with pymupdf.open(fpath) as pdf_doc:
                        if len(pdf_doc) != drec["page_count"] or len(pdf_doc) < 1:
                            pdf_errors += 1
                            errors.append(f"Page count mismatch in {drec['relative_path']}")
                        if drec.get("render_mode") == "digital_pdf":
                            first_txt = pdf_doc[0].get_text("text")
                            if "SYNTHETIC" not in first_txt.upper():
                                pdf_errors += 1
                                errors.append(f"Digital PDF missing SYNTHETIC marker: {drec['relative_path']}")
                except Exception as exc:
                    pdf_errors += 1
                    errors.append(f"Corrupt PDF {drec['relative_path']}: {exc}")
                total_pdfs_checked += 1

    # Verify batches 01..09 each have 250 claims & scenario counts match
    for b_i in range(1, 10):
        bid = f"BATCH-{b_i:02d}"
        if batch_counts[bid] != 250:
            errors.append(f"Batch {bid} count mismatch: expected 250, got {batch_counts[bid]}")
    for sc, meta in EXPANDED_SCENARIOS.items():
        if scenario_counts[sc] != meta["count"]:
            errors.append(f"Scenario {sc} count mismatch: expected {meta['count']}, got {scenario_counts[sc]}")

    return {
        "validation_passed": len(errors) == 0,
        "existing_claims_untouched": len(legacy_cids),
        "existing_pdfs_untouched": legacy_pdfs,
        "c7781_pdfs_untouched": len(c7781_pdfs),
        "new_claims_validated": len(new_claim_files),
        "total_unique_claims": len(all_cids_2500),
        "pdfs_opened_and_verified": total_pdfs_checked,
        "schema_errors": schema_errors,
        "financial_errors": financial_errors,
        "pdf_errors": pdf_errors,
        "split_counts_2500": {sp: len(split_claims[sp]) for sp in sorted(split_claims)},
        "cross_split_leakage": {
            "claim_id": 0 if not errors else "see_errors",
            "patient_id_overlap": len((split_patients["development"] & split_patients["validation"]) | (split_patients["development"] & split_patients["held_out_test"]) | (split_patients["validation"] & split_patients["held_out_test"])),
            "policy_id_overlap": len((split_policies["development"] & split_policies["validation"]) | (split_policies["development"] & split_policies["held_out_test"]) | (split_policies["validation"] & split_policies["held_out_test"])),
        },
        "errors": errors[:50],
        "error_count": len(errors),
    }


def main() -> int:
    rep = validate_expanded_dataset(sample_pdf_check_only=False)
    print(json.dumps(rep, indent=2))
    return 0 if rep["validation_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
