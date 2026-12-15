"""Offline automated integrity, Decimal ground-truth, leakage, and planner tests for the 2,500-claim expanded dataset."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from evaluate_expanded_dataset import run_planner_and_replanning_suite
from validate_expanded_dataset import validate_expanded_dataset

EXPANDED_ROOT = REPO_ROOT / "data" / "synthetic" / "expanded"


class TestExpandedDatasetIntegrityAndPlanner(unittest.TestCase):
    def test_expanded_dataset_2500_claims_passes_validation_and_leakage_checks(self) -> None:
        summary_path = EXPANDED_ROOT / "manifests" / "expanded_dataset_summary.json"
        if not summary_path.exists():
            self.skipTest("Expanded dataset manifests not generated")
        rep = validate_expanded_dataset(sample_pdf_check_only=True)
        self.assertTrue(rep["validation_passed"], msg=str(rep["errors"]))
        self.assertEqual(rep["existing_claims_untouched"], 250)
        self.assertEqual(rep["existing_pdfs_untouched"], 1250)
        self.assertEqual(rep["c7781_pdfs_untouched"], 5)
        self.assertEqual(rep["new_claims_validated"], 2250)
        self.assertEqual(rep["total_unique_claims"], 2500)
        self.assertEqual(rep["schema_errors"], 0)
        self.assertEqual(rep["financial_errors"], 0)
        self.assertEqual(rep["pdf_errors"], 0)
        self.assertEqual(rep["split_counts_2500"], {"development": 1750, "held_out_test": 375, "validation": 375})
        self.assertEqual(rep["cross_split_leakage"], {"claim_id": 0, "patient_id_overlap": 0, "policy_id_overlap": 0})

    def test_controlled_9_batches_and_explicit_synthetic_labels(self) -> None:
        summary = json.loads((EXPANDED_ROOT / "manifests" / "expanded_dataset_summary.json").read_text(encoding="utf-8"))
        batches = json.loads((EXPANDED_ROOT / "manifests" / "batch_logs.json").read_text(encoding="utf-8"))["batches"]
        self.assertTrue(summary["is_synthetic"])
        self.assertEqual(len(batches), 9)
        for b in batches:
            self.assertTrue(b["validation_passed"])
            self.assertEqual(b["claims_generated"], 250)
            self.assertEqual(b["unique_claims"], 250)

        sha_man = json.loads((EXPANDED_ROOT / "manifests" / "sha256_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(
            sha_man["total_hashed_artifacts"],
            2250 * 2 + summary["new_canonical_pdfs_generated"] + summary["new_supplemental_extra_pdfs_generated"],
        )

    def test_planner_dag_negative_operational_failures_and_bounded_replans(self) -> None:
        if not (EXPANDED_ROOT / "claims").exists():
            self.skipTest("Expanded claims not generated locally")
        suite = run_planner_and_replanning_suite()
        self.assertTrue(suite["valid_baseline_dag"]["passed"])
        for k, ok in suite["dag_negative_validation_tests"].items():
            self.assertTrue(ok, msg=f"Negative DAG check failed: {k}")
        for k, res in suite["operational_and_replanning_tests"].items():
            self.assertTrue(res["passed"], msg=f"Operational/replan check failed: {k} -> {res}")
        self.assertEqual(suite["operational_and_replanning_tests"]["max_replans_limit_enforced_at_2"]["executed_replans"], 2)
        self.assertTrue(suite["human_authority_enforcement"]["passed"])

    def test_zero_api_cost_report_recorded(self) -> None:
        cost = json.loads((EXPANDED_ROOT / "manifests" / "api_cost_report.json").read_text(encoding="utf-8"))
        self.assertEqual(cost["groq_api_calls_made"], 0)
        self.assertEqual(cost["gemini_api_calls_made"], 0)
        self.assertEqual(cost["total_tokens_used"], 0)
        self.assertEqual(cost["estimated_cost_usd"], 0.0)

    def test_executor_evaluation_report_invariants(self) -> None:
        eval_path = EXPANDED_ROOT / "reports" / "executor_evaluation.json"
        if not eval_path.exists():
            self.skipTest("Executor evaluation report not generated locally")
        ev = json.loads(eval_path.read_text(encoding="utf-8"))
        ov = ev["overall_2500"]
        self.assertEqual(ov["claims_total"], 2500)
        self.assertEqual(ov["claims_completed"], 2500)
        self.assertEqual(ov["executor_runtime_errors"], 0)
        self.assertTrue(ov["confirmed_fraud_never_asserted"])
        self.assertTrue(ov["all_workflows_pending_human_decision"])
        self.assertEqual(ov["planner_valid_dag_rate"], 1.0)
        self.assertEqual(ev["existing_250"]["claims_total"], 250)
        self.assertEqual(
            ev["expanded_core_compatible"]["claims_total"] + ev["expanded_extended_policy_gap"]["claims_total"],
            2250,
        )
        for metric_k in ("fraud_macro_f1", "fraud_pr_auc", "fraud_brier_score"):
            self.assertIn(metric_k, ov)
            self.assertGreaterEqual(float(ov[metric_k]), 0.0)


if __name__ == "__main__":
    unittest.main()
