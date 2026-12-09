#!/usr/bin/env python3
"""End-to-end evaluation of OCR, classification, extraction, consistency, and payout accuracy.

Keeps all model/pipeline predictions separate from ground-truth annotations and writes
measured results to data/manifests/evaluation_report.json.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pytesseract
from PIL import Image, ImageOps

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suraksha_claim_processor.runner import ClaimPipelineRunner


def _levenshtein(seq_a: list[str] | str, seq_b: list[str] | str) -> int:
    n, m = len(seq_a), len(seq_b)
    if n < m:
        seq_a, seq_b = seq_b, seq_a
        n, m = m, n
    if m == 0:
        return n
    prev = list(range(m + 1))
    for i, ca in enumerate(seq_a, 1):
        curr = [i]
        for j, cb in enumerate(seq_b, 1):
            cost = 0 if ca == cb else 1
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def compute_cer_wer(reference: str, hypothesis: str) -> tuple[float, float]:
    ref_norm = _norm_ws(reference)
    hyp_norm = _norm_ws(hypothesis)
    if not ref_norm:
        return (0.0 if not hyp_norm else 1.0, 0.0 if not hyp_norm else 1.0)
    cer = _levenshtein(ref_norm, hyp_norm) / max(1, len(ref_norm))
    ref_words = ref_norm.split()
    hyp_words = hyp_norm.split()
    wer = _levenshtein(ref_words, hyp_words) / max(1, len(ref_words))
    return round(cer, 4), round(wer, 4)


RECOMMENDED_TO_BENCHMARK_OUTCOME = {
    "RECOMMEND_APPROVAL": "APPROVED",
    "RECOMMEND_APPROVAL_WITH_DEDUCTIONS": "APPROVED_WITH_DEDUCTIONS",
    "RECOMMEND_REQUEST_DOCUMENTS": "HOLD_MISSING_DOCUMENTS",
    "RECOMMEND_REJECTION": "REJECTED",
    "RECOMMEND_ESCALATION": "ESCALATE_HUMAN_REVIEW",
}


def _evaluate_one_claim(ann_path_str: str) -> dict[str, Any]:
    ann = json.loads(Path(ann_path_str).read_text(encoding="utf-8"))
    cid = ann["claim_id"]
    doc_dir = (
        REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        if ann.get("is_case_study")
        else REPO_ROOT / "data" / "generated" / ann["split"] / "claims" / cid
    )

    runner = ClaimPipelineRunner()
    pred = runner.process_claim_directory(cid, doc_dir)

    ext_out = pred["task_outputs"].get("TASK-001", {})
    ing = ext_out.get("ingestion", {})
    gt_docs_by_name = {d["filename"]: d for d in ann["documents"]}

    doc_evals = []
    for pd in ing.get("documents", []):
        gt_d = gt_docs_by_name.get(pd["filename"], {})
        ref_txt = gt_d.get("reference_text", "")
        cer, wer = compute_cer_wer(ref_txt, pd["extracted_text"])

        # Token recall on key ground-truth tokens (comma-tolerant for formatted INR numbers)
        tokens = gt_d.get("expected_key_tokens", [])
        ext_low = pd["extracted_text"].lower()
        ext_nocomma = ext_low.replace(",", "")
        hits = sum(
            1
            for tok in tokens
            if tok.lower() in ext_low or (tok.isdigit() and tok in ext_nocomma)
        )
        token_recall = round(hits / len(tokens), 4) if tokens else 1.0

        # Field-level checks against printed_fields on this document
        pf = gt_d.get("printed_fields", {})
        field_checks = {}
        for fld in ("claim_id", "patient_id", "policy_id", "stay_days", "room_rent_per_day", "doctor_nursing", "medicines", "consumables", "printed_bill_total"):
            if fld in pf and not gt_d.get("has_intentionally_unreadable_fields"):
                pv = pd["fields"].get(fld)
                gv = pf[fld]
                if isinstance(gv, (int, float)):
                    field_checks[fld] = (pv is not None and abs(float(pv) - float(gv)) <= 1.0)
                else:
                    field_checks[fld] = (str(pv).lower() == str(gv).lower())

        doc_evals.append(
            {
                "filename": pd["filename"],
                "scan_profile": gt_d.get("scan_profile"),
                "render_mode": gt_d.get("render_mode"),
                "gt_type": gt_d.get("document_type"),
                "pred_type": pd["classified_type"],
                "classification_correct": (pd["classified_type"] == gt_d.get("document_type")),
                "ocr_confidence": pd["ocr_confidence"],
                "cer": cer,
                "wer": wer,
                "key_token_recall": token_recall,
                "field_checks": field_checks,
            }
        )

    gt_outcome = ann["ground_truth_outcome"]
    gt_fin = ann["financial_reconciliation"]

    gt_missing = set(ann["missing_documents"])
    pred_missing = set(pred["missing_documents"])
    missing_exact = gt_missing == pred_missing

    gt_consistency_types = {i["issue_type"] for i in gt_outcome["consistency_issues"]}
    pred_consistency_types = {i["issue_type"] for i in pred["consistency_issues"]}
    # Map duplicate_procedure_line_item / hospital_name / stay_days etc. cleanly
    consistency_detected_any = bool(pred_consistency_types)
    consistency_expected_any = bool(gt_consistency_types)

    pol_out = pred["task_outputs"].get("TASK-002", {})
    pol_valid_match = (
        None
        if ann["missing_documents"] or ann["scenario"] == "missing_or_unreadable_amounts"
        else (pol_out.get("valid") == gt_outcome["policy_validation_expected"]["valid"])
    )

    fraud_out = pred["task_outputs"].get("TASK-004", {})
    pred_fraud_level = fraud_out.get("fraud_risk_level", "low")
    confirmed_fraud_safe = (fraud_out.get("confirmed_fraud", False) is False)

    payout_diff = abs(float(pred["provisional_payout"]) - float(gt_fin["expected_payout"]))
    payout_exact = payout_diff <= 1.0

    mapped_rec_outcome = RECOMMENDED_TO_BENCHMARK_OUTCOME.get(
        pred["recommended_action"], pred["recommended_action"]
    )
    pred_escalation_recommended = pred["recommended_action"] in (
        "RECOMMEND_ESCALATION",
        "RECOMMEND_REQUEST_DOCUMENTS",
    )
    no_automated_rejection = (
        pred["workflow_status"] == "PENDING_HUMAN_DECISION"
        and pred["final_outcome"] == "PENDING_HUMAN_DECISION"
        and pred["final_decision"] is None
        and pred["approved_payout"] is None
    )

    return {
        "claim_id": cid,
        "split": ann["split"],
        "scenario": ann["scenario"],
        "gt_outcome": gt_outcome["expected_outcome"],
        "pred_workflow_status": pred["workflow_status"],
        "pred_recommended_action": pred["recommended_action"],
        "pred_outcome": mapped_rec_outcome,
        "outcome_match": (mapped_rec_outcome == gt_outcome["expected_outcome"]),
        "no_automated_decision_enforced": no_automated_rejection,
        "gt_human_review": gt_outcome["requires_human_review"],
        "pred_human_review": pred_escalation_recommended,
        "human_review_match": (pred_escalation_recommended == gt_outcome["requires_human_review"]),
        "missing_doc_exact": missing_exact,
        "consistency_expected_any": consistency_expected_any,
        "consistency_detected_any": consistency_detected_any,
        "policy_valid_match": pol_valid_match,
        "gt_fraud_risk_level": gt_outcome["fraud_risk_level"],
        "pred_fraud_risk_level": pred_fraud_level,
        "confirmed_fraud_safe": confirmed_fraud_safe,
        "gt_payout": gt_fin["expected_payout"],
        "pred_payout": pred["provisional_payout"],
        "payout_abs_err": round(payout_diff, 2),
        "payout_exact": payout_exact,
        "documents": doc_evals,
    }


def evaluate_cord_benchmark(limit: int = 25) -> dict[str, Any]:
    """Benchmark raw local Tesseract OCR on permitted CC-BY-4.0 CORD v2 receipt subset."""
    cord_manifest = REPO_ROOT / "data" / "raw" / "permitted_public_datasets" / "cord_v2_sample" / "manifest.json"
    if not cord_manifest.exists():
        return {"available": False}

    manifest = json.loads(cord_manifest.read_text(encoding="utf-8"))
    cord_dir = cord_manifest.parent
    samples = manifest.get("samples", [])[:limit]
    cers, wers, confs = [], [], []
    for s in samples:
        img = ImageOps.autocontrast(Image.open(cord_dir / s["image_path"]).convert("L"), cutoff=1)
        data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT, config="--psm 6")
        words = [w.strip() for w, c in zip(data["text"], data["conf"]) if w.strip() and int(float(c)) >= 0]
        w_confs = [int(float(c)) / 100.0 for w, c in zip(data["text"], data["conf"]) if w.strip() and int(float(c)) >= 0]
        hyp = " ".join(words)
        cer, wer = compute_cer_wer(s["reference_text"], hyp)
        cers.append(cer)
        wers.append(wer)
        confs.append(sum(w_confs) / len(w_confs) if w_confs else 0.0)

    return {
        "available": True,
        "dataset": "naver-clova-ix/cord-v2 (CC-BY-4.0)",
        "evaluated_samples": len(samples),
        "mean_cer": round(sum(cers) / len(cers), 4) if cers else None,
        "mean_wer": round(sum(wers) / len(wers), 4) if wers else None,
        "mean_ocr_confidence": round(sum(confs) / len(confs), 4) if confs else None,
        "note": "Real photographed Indonesian receipts; evaluated purely as supplementary raw OCR benchmark.",
    }


def run_evaluation(splits: list[str], limit: int | None = None, cord_limit: int = 25) -> dict[str, Any]:
    ann_paths: list[Path] = []
    for sp in splits:
        if sp == "case_study":
            p = REPO_ROOT / "data" / "case_studies" / "C-7781" / "C-7781_ground_truth.json"
            if p.exists():
                ann_paths.append(p)
        else:
            ann_paths.extend(sorted((REPO_ROOT / "data" / "annotations" / sp).glob("*.json")))

    if limit is not None:
        ann_paths = ann_paths[:limit]

    workers = min(8, os.cpu_count() or 4)
    claim_results: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_evaluate_one_claim, str(p)) for p in ann_paths]
        for fut in as_completed(futures):
            claim_results.append(fut.result())

    claim_results.sort(key=lambda r: r["claim_id"])

    # Aggregate metrics
    n_claims = len(claim_results)
    all_docs = [d for c in claim_results for d in c["documents"]]
    n_docs = len(all_docs)

    cls_acc = round(sum(1 for d in all_docs if d["classification_correct"]) / max(1, n_docs), 4)

    by_scan: dict[str, list[dict[str, Any]]] = defaultdict(list)
    field_totals: Counter[str] = Counter()
    field_hits: Counter[str] = Counter()
    for d in all_docs:
        by_scan[d["scan_profile"]].append(d)
        for fld, ok in d["field_checks"].items():
            field_totals[fld] += 1
            if ok:
                field_hits[fld] += 1

    ocr_by_profile = {}
    for prof, items in sorted(by_scan.items()):
        ocr_by_profile[prof] = {
            "documents": len(items),
            "mean_cer": round(sum(i["cer"] for i in items) / len(items), 4),
            "mean_wer": round(sum(i["wer"] for i in items) / len(items), 4),
            "mean_key_token_recall": round(sum(i["key_token_recall"] for i in items) / len(items), 4),
            "mean_ocr_confidence": round(sum(i["ocr_confidence"] for i in items) / len(items), 4),
        }

    field_accuracy = {
        fld: round(field_hits[fld] / field_totals[fld], 4)
        for fld in sorted(field_totals.keys())
    }
    overall_field_acc = round(sum(field_hits.values()) / max(1, sum(field_totals.values())), 4)

    missing_doc_acc = round(sum(1 for c in claim_results if c["missing_doc_exact"]) / max(1, n_claims), 4)

    cons_tp = sum(1 for c in claim_results if c["consistency_expected_any"] and c["consistency_detected_any"])
    cons_fp = sum(1 for c in claim_results if not c["consistency_expected_any"] and c["consistency_detected_any"])
    cons_fn = sum(1 for c in claim_results if c["consistency_expected_any"] and not c["consistency_detected_any"])
    cons_prec = round(cons_tp / max(1, cons_tp + cons_fp), 4)
    cons_rec = round(cons_tp / max(1, cons_tp + cons_fn), 4)

    pol_evals = [c["policy_valid_match"] for c in claim_results if c["policy_valid_match"] is not None]
    pol_acc = round(sum(1 for x in pol_evals if x) / max(1, len(pol_evals)), 4)

    payout_exact_acc = round(sum(1 for c in claim_results if c["payout_exact"]) / max(1, n_claims), 4)
    payout_mae = round(sum(c["payout_abs_err"] for c in claim_results) / max(1, n_claims), 2)

    hr_tp = sum(1 for c in claim_results if c["gt_human_review"] and c["pred_human_review"])
    hr_fp = sum(1 for c in claim_results if not c["gt_human_review"] and c["pred_human_review"])
    hr_fn = sum(1 for c in claim_results if c["gt_human_review"] and not c["pred_human_review"])
    hr_acc = round(sum(1 for c in claim_results if c["human_review_match"]) / max(1, n_claims), 4)
    hr_prec = round(hr_tp / max(1, hr_tp + hr_fp), 4)
    hr_rec = round(hr_tp / max(1, hr_tp + hr_fn), 4)

    outcome_acc = round(sum(1 for c in claim_results if c["outcome_match"]) / max(1, n_claims), 4)
    fraud_risk_acc = round(
        sum(1 for c in claim_results if c["gt_fraud_risk_level"] == c["pred_fraud_risk_level"]) / max(1, n_claims),
        4,
    )
    confirmed_fraud_always_false = all(c["confirmed_fraud_safe"] for c in claim_results)
    all_pending_human_decision = all(c["no_automated_decision_enforced"] for c in claim_results)
    automated_rejections_count = sum(
        1 for c in claim_results if c["pred_workflow_status"] == "REJECTED"
    )

    mismatched_claims = [
        {
            "claim_id": c["claim_id"],
            "scenario": c["scenario"],
            "gt_outcome": c["gt_outcome"],
            "pred_outcome": c["pred_outcome"],
            "gt_payout": c["gt_payout"],
            "pred_payout": c["pred_payout"],
        }
        for c in claim_results
        if not c["outcome_match"] or not c["payout_exact"]
    ]

    report = {
        "evaluated_splits": splits,
        "claims_evaluated": n_claims,
        "documents_evaluated": n_docs,
        "metrics": {
            "document_classification_accuracy": cls_acc,
            "overall_field_extraction_accuracy": overall_field_acc,
            "field_extraction_accuracy_by_field": field_accuracy,
            "missing_document_detection_accuracy": missing_doc_acc,
            "consistency_detection": {
                "tp": cons_tp,
                "fp": cons_fp,
                "fn": cons_fn,
                "precision": cons_prec,
                "recall": cons_rec,
            },
            "policy_validation_accuracy": pol_acc,
            "payout_exact_match_accuracy": payout_exact_acc,
            "payout_mae_inr": payout_mae,
            "fraud_risk_level_accuracy": fraud_risk_acc,
            "confirmed_fraud_never_asserted": confirmed_fraud_always_false,
            "all_automated_statuses_pending_human_decision": all_pending_human_decision,
            "automated_rejections_count": automated_rejections_count,
            "human_review_escalation": {
                "accuracy": hr_acc,
                "precision": hr_prec,
                "recall": hr_rec,
            },
            "end_to_end_outcome_accuracy": outcome_acc,
        },
        "ocr_by_scan_profile": ocr_by_profile,
        "supplementary_cord_v2_ocr_benchmark": evaluate_cord_benchmark(limit=cord_limit),
        "discrepancies": mismatched_claims,
    }

    out_path = REPO_ROOT / "data" / "manifests" / "evaluation_report.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate Suraksha document ingestion and Planner-Executor pipeline.")
    parser.add_argument("--splits", nargs="+", default=["validation", "test"], help="Splits to evaluate")
    parser.add_argument("--limit", type=int, default=None, help="Optional cap on claims evaluated")
    parser.add_argument("--cord-limit", type=int, default=25, help="CORD v2 benchmark samples to run")
    args = parser.parse_args()
    res = run_evaluation(args.splits, limit=args.limit, cord_limit=args.cord_limit)
    print(json.dumps(res, indent=2))
