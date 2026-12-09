#!/usr/bin/env python3
"""Interactive / CLI demonstrator for processing a claim package end-to-end."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suraksha_claim_processor.runner import ClaimPipelineRunner


def resolve_claim_paths(claim_id: str) -> tuple[Path, Path | None]:
    if claim_id == "C-7781":
        docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        gt = REPO_ROOT / "data" / "case_studies" / "C-7781" / "C-7781_ground_truth.json"
        return docs, gt if gt.exists() else None

    for split in ("train", "validation", "test"):
        docs = REPO_ROOT / "data" / "generated" / split / "claims" / claim_id
        gt = REPO_ROOT / "data" / "annotations" / split / f"{claim_id}.json"
        if docs.exists():
            return docs, gt if gt.exists() else None
    raise FileNotFoundError(f"Claim directory not found for {claim_id}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Suraksha Planner-Executor pipeline on a claim package and inspect human-review bundle."
    )
    parser.add_argument("--claim-id", default="C-7781", help="Claim ID (e.g. C-7781, CLM-0213)")
    parser.add_argument("--json", action="store_true", help="Emit complete JSON bundle instead of text summary")
    args = parser.parse_args()

    docs_dir, gt_path = resolve_claim_paths(args.claim_id)
    runner = ClaimPipelineRunner()
    result = runner.process_claim_directory(args.claim_id, docs_dir)
    if args.json:
        print(json.dumps(result, indent=2))
        return

    print(f"=== Suraksha Planner-Executor Execution: {args.claim_id} ===")
    print(f"Documents folder : {docs_dir}")
    print("\n1. Planner Execution Trace:")
    for step in result["trace"]:
        print(f"   - {step['task_id']} [{step['executor']}]: {step}")

    ext = result["task_outputs"].get("TASK-001", {})
    ing = ext.get("ingestion", {})
    print("\n2. Ingested Documents & OCR Confidences:")
    for d in ing.get("documents", []):
        print(
            f"   - {d['filename']} | mode={d['detected_mode']} | class={d['classified_type']} "
            f"(conf={d['classification_confidence']}) | ocr_conf={d['ocr_confidence']}"
        )

    print("\n3. Extracted Structured Fields:")
    print(json.dumps(ext.get("data", {}), indent=2))

    print("\n4. Automated Assessment (Awaiting Authorized Human Officer):")
    print(f"   - Workflow Status      : {result['workflow_status']}")
    print(f"   - Final Human Decision : {result['final_decision']}")
    print(f"   - Recommended Action   : {result['recommended_action']}")
    print(f"   - Provisional Payout   : INR {result['provisional_payout']:,.2f}")
    print(f"   - Issue Categories     : {result['issue_categories']}")
    print(f"   - Deduction Breakdown  : {result['deduction_explanations']}")
    print(f"   - Validation Failures  : {result['validation_failures']}")
    print(f"   - Consistency Issues   : {result['consistency_issues']}")

    if gt_path:
        gt = json.loads(gt_path.read_text(encoding="utf-8"))
        gt_fin = gt["financial_reconciliation"]
        gt_out = gt["ground_truth_outcome"]
        print("\n5. Ground-Truth Benchmark Verification:")
        print(f"   - Scenario           : {gt['scenario']}")
        print(f"   - Benchmark Outcome  : {gt_out['expected_outcome']}")
        print(f"   - Benchmark Payout   : INR {gt_fin['expected_payout']:,.2f}")
        print(f"   - Benchmark Eligible : INR {gt_fin['expected_eligible_amount']:,.2f}")
        print(f"   - Benchmark Deducts  : INR {gt_fin['expected_deductions']:,.2f}")
        print(
            f"   - Provisional Diff   : INR {abs(result['provisional_payout'] - gt_fin['expected_payout']):.2f}"
        )


if __name__ == "__main__":
    main()
