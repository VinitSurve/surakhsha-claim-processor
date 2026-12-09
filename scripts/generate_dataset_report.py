#!/usr/bin/env python3
"""Generate human-readable dataset report (data/README.md) from verified manifests."""

from __future__ import annotations

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def generate_report() -> Path:
    manifests = REPO_ROOT / "data" / "manifests"
    summary = json.loads((manifests / "dataset_summary.json").read_text(encoding="utf-8"))
    val_rep = json.loads((manifests / "validation_report.json").read_text(encoding="utf-8"))
    eval_path = manifests / "evaluation_report.json"
    eval_rep = json.loads(eval_path.read_text(encoding="utf-8")) if eval_path.exists() else None

    lines: list[str] = [
        "# Suraksha Health Insurance Synthetic Claim Dataset",
        "",
        "Reproducible benchmark dataset for the **Suraksha Health Insurance — Planner–Executor Cashless Claim Processing** system.",
        "",
        "## 1. Verified Dataset Counts",
        "",
        f"- **Random Seed:** `{summary['seed']}`",
        f"- **Primary Claims:** `{val_rep['actual_primary_claims']}`",
        f"- **Primary Documents (PDF):** `{val_rep['actual_primary_documents']}`",
        f"- **Preserved Case Study:** `C-7781` (`{summary['case_studies'][0]['document_count']}` documents; stored separately under `data/case_studies/C-7781/`)",
        f"- **Automated Validation Passed:** `{val_rep['validation_passed']}` (Schema errors: `{val_rep['schema_errors']}`, File errors: `{val_rep['file_errors']}`, Financial errors: `{val_rep['financial_reconciliation_errors']}`, Split leakage: `{val_rep['split_leakage_detected']}`)",
        "",
        "### Split Breakdown",
        "",
        "| Split | Claims | Documents |",
        "|---|---:|---:|",
    ]
    for sp in ("train", "validation", "test"):
        info = val_rep["splits"][sp]
        lines.append(f"| `{sp}` | {info['claims']} | {info['documents']} |")

    lines.extend(
        [
            "",
            "## 2. Document Format & Scan Profile Distribution",
            "",
            "| Scan / Render Profile | Document Count |",
            "|---|---:|",
        ]
    )
    for prof, cnt in sorted(summary["scan_profile_counts"].items()):
        lines.append(f"| `{prof}` | {cnt} |")

    lines.extend(
        [
            "",
            "## 3. Scenario Matrix (21 Scenarios)",
            "",
            "| Scenario | Claims |",
            "|---|---:|",
        ]
    )
    for sc, cnt in sorted(summary["scenario_counts"].items()):
        lines.append(f"| `{sc}` | {cnt} |")

    if eval_rep:
        m = eval_rep["metrics"]
        cord = eval_rep["supplementary_cord_v2_ocr_benchmark"]
        lines.extend(
            [
                "",
                "## 4. Measured Pipeline Evaluation Results",
                "",
                f"- **Evaluated Splits:** `{', '.join(eval_rep['evaluated_splits'])}` ({eval_rep['claims_evaluated']} claims / {eval_rep['documents_evaluated']} documents)",
                f"- **Document Classification Accuracy:** `{m['document_classification_accuracy']}`",
                f"- **Overall Field Extraction Accuracy:** `{m['overall_field_extraction_accuracy']}`",
                f"- **Missing-Document Detection Accuracy:** `{m['missing_document_detection_accuracy']}`",
                f"- **Cross-Document Consistency Precision / Recall:** `{m['consistency_detection']['precision']}` / `{m['consistency_detection']['recall']}`",
                f"- **Policy Validation Accuracy:** `{m['policy_validation_accuracy']}`",
                f"- **Payout Exact Match Accuracy (±1 INR):** `{m['payout_exact_match_accuracy']}` (MAE: `INR {m['payout_mae_inr']}`)",
                f"- **Human-Review Escalation Accuracy (P / R):** `{m['human_review_escalation']['accuracy']}` (`{m['human_review_escalation']['precision']}` / `{m['human_review_escalation']['recall']}`)",
                f"- **End-to-End Outcome Accuracy:** `{m['end_to_end_outcome_accuracy']}`",
                f"- **Fraud Risk Level Accuracy:** `{m['fraud_risk_level_accuracy']}` (`confirmed_fraud` always False: `{m['confirmed_fraud_never_asserted']}`)",
                "",
                "### OCR Quality by Scan Profile",
                "",
                "| Scan Profile | Docs | Mean CER | Mean WER | Key Token Recall | Mean OCR Confidence |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for prof, stats in sorted(eval_rep["ocr_by_scan_profile"].items()):
            lines.append(
                f"| `{prof}` | {stats['documents']} | {stats['mean_cer']} | {stats['mean_wer']} | {stats['mean_key_token_recall']} | {stats['mean_ocr_confidence']} |"
            )

        if cord.get("available"):
            lines.extend(
                [
                    "",
                    "### Supplementary External OCR Benchmark (CORD v2, CC BY 4.0)",
                    "",
                    f"- **Samples Evaluated:** `{cord['evaluated_samples']}` real receipt images (`{cord['dataset']}`)",
                    f"- **Raw Tesseract Mean CER / WER:** `{cord['mean_cer']}` / `{cord['mean_wer']}` (mean OCR confidence: `{cord['mean_ocr_confidence']}`)",
                ]
            )

    lines.extend(
        [
            "",
            "## 5. Reproducible Commands",
            "",
            "```bash",
            "uv run python scripts/build_dataset.py",
            "uv run python scripts/validate_dataset.py",
            "uv run python scripts/evaluate_pipeline.py --splits validation test",
            "uv run python scripts/generate_dataset_report.py",
            "uv run python scripts/process_claim.py --claim-id C-7781",
            "```",
            "",
            "See [SOURCES_AND_LICENSES.md](sources/SOURCES_AND_LICENSES.md) for external dataset provenance and license compliance.",
        ]
    )

    out_path = REPO_ROOT / "data" / "README.md"
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


if __name__ == "__main__":
    p = generate_report()
    print(f"Wrote dataset report to {p}")
