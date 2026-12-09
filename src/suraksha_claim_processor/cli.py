"""Unified CLI entrypoint for Suraksha Health Insurance Claim Processor."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from suraksha_claim_processor.cost_analysis import (
    AssignmentWorkloadAssumption,
    compute_assignment_cost_comparison,
    summarize_measured_phase3_tokens,
)
from suraksha_claim_processor.human_review import HumanDecisionType
from suraksha_claim_processor.runner import ClaimPipelineRunner
from suraksha_claim_processor.web_demo import (
    REPO_ROOT,
    build_claim_catalog,
    resolve_synthetic_claim_paths,
    start_demo_server,
)


def _format_human_summary(res: dict, gt: dict | None = None) -> str:
    lines = [
        f"=== Suraksha Planner-Executor Result: {res['claim_id']} ===",
        f"Workflow Status      : {res['workflow_status']}",
        f"Final Human Decision : {res['final_decision']}",
        f"Recommended Action   : {res['recommended_action']}",
        f"Provisional Payout   : INR {res['provisional_payout']:,.2f}",
        f"Issue Categories     : {res['issue_categories']}",
        f"Deductions           : {res['deduction_explanations']}",
        f"Validation Failures  : {res['validation_failures']}",
    ]
    if gt is not None:
        gf = gt.get("financial_reconciliation") or {}
        go = gt.get("ground_truth_outcome") or {}
        lines.append(
            f"Ground Truth Ref     : scenario={gt.get('scenario')} outcome={go.get('expected_outcome')} payout=INR {gf.get('expected_payout', 0.0):,.2f}"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="suraksha-claim-processor",
        description="Suraksha Health Insurance Planner-Executor Claim Processor CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_proc = sub.add_parser("process", help="Process a synthetic claim package end-to-end")
    p_proc.add_argument("--claim-id", default="C-7781")
    p_proc.add_argument("--docs-dir", default=None, help="Optional explicit documents directory")
    p_proc.add_argument("--json", action="store_true", help="Emit JSON output")
    p_proc.add_argument("--officer-id", default=None, help="Optional authorized officer ID to record final decision")
    p_proc.add_argument(
        "--decision",
        default=None,
        choices=[d.value for d in HumanDecisionType],
        help="Final human decision to apply if --officer-id is set",
    )
    p_proc.add_argument("--reason", default="Verified in CLI adjudication")
    p_proc.add_argument("--audit-log", default=None)

    p_cost = sub.add_parser("cost", help="Print ReAct vs Planner-Executor cost analysis")
    p_cost.add_argument("--days", type=int, default=30)
    p_cost.add_argument("--json", action="store_true")

    p_scen = sub.add_parser("scenarios", help="List built-in synthetic demo claim packages")
    p_scen.add_argument("--json", action="store_true")

    p_serve = sub.add_parser("serve", help="Start the local Suraksha web workbench UI")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--audit-log", default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "process":
        gt_data = None
        if args.docs_dir:
            docs_dir = Path(args.docs_dir).resolve()
        else:
            docs_dir, gt_path = resolve_synthetic_claim_paths(args.claim_id)
            if gt_path and gt_path.exists():
                gt_data = json.loads(gt_path.read_text(encoding="utf-8"))
        runner = ClaimPipelineRunner(audit_log_path=args.audit_log)
        res = runner.process_claim_directory(args.claim_id, docs_dir)
        if args.officer_id and args.decision:
            res = runner.record_human_decision(
                res,
                officer_id=args.officer_id,
                decision=HumanDecisionType(args.decision),
                decision_reason=args.reason,
            )
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(_format_human_summary(res, gt_data))
        return 0

    if args.command == "cost":
        rep = {
            "assignment_comparison": compute_assignment_cost_comparison(
                workload=AssignmentWorkloadAssumption(operating_days_per_month=args.days)
            ),
            "measured_phase3_telemetry": summarize_measured_phase3_tokens(
                REPO_ROOT / "reports" / "phase3_semantic_evaluation"
            ),
        }
        print(json.dumps(rep, indent=2))
        return 0

    if args.command == "scenarios":
        cats = build_claim_catalog(REPO_ROOT)
        if args.json:
            print(json.dumps({"claims": cats}, indent=2))
        else:
            for row in cats:
                print(
                    f"{row['claim_id']:10s} | {row['scenario']:30s} | {str(row['expected_outcome']):24s} | INR {float(row['expected_payout'] or 0):,.2f}"
                )
        return 0

    if args.command == "serve":
        start_demo_server(host=args.host, port=args.port, audit_log_path=args.audit_log, background=False)
        return 0

    return 2


if __name__ == "__main__":
    sys.exit(main())
