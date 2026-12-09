"""Tests for Suraksha Streamlit dashboard data preparation, execution safety, and UI."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from suraksha_claim_processor.dashboard_data import (
    build_execution_trace_view,
    build_financial_analysis_view,
    list_available_synthetic_claims,
    load_json_safe,
    load_overview_metrics,
    run_synthetic_claim_pipeline,
)
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION, RecommendedAction

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestDashboardDataPreparation(unittest.TestCase):
    """Verify decoupled dashboard data loading, error resilience, trace formatting, and cost math."""

    def test_core_dashboard_data_module_does_not_require_streamlit(self) -> None:
        import suraksha_claim_processor.dashboard_data as mod

        self.assertTrue(hasattr(mod, "load_overview_metrics"))
        self.assertNotIn("streamlit", mod.__dict__)

    def test_load_overview_metrics_reads_real_manifests_and_reports(self) -> None:
        overview = load_overview_metrics(REPO_ROOT)
        ds = overview["dataset"]
        ev = overview["evaluation"]

        self.assertEqual(overview["warnings"], [])
        self.assertEqual(ds["primary_claims_total"], 250)
        self.assertEqual(ds["primary_documents_total"], 1250)
        self.assertEqual(ds["scenario_count"], 21)
        self.assertTrue(ds["validation_passed"])
        self.assertTrue(ds["case_study_c7781_valid"])
        self.assertFalse(ds["split_leakage_detected"])
        self.assertEqual(
            {r["split"]: (r["claims"], r["documents"]) for r in ds["splits"]},
            {"train": (175, 875), "validation": (37, 185), "test": (38, 190)},
        )
        self.assertEqual(
            {r["render_mode"]: r["documents"] for r in ds["render_modes"]},
            {"digital_pdf": 585, "scanned_pdf": 665},
        )
        self.assertEqual(ev["document_classification_accuracy"], 1.0)
        self.assertAlmostEqual(ev["overall_field_extraction_accuracy"], 0.9979, places=4)
        self.assertEqual(ev["payout_exact_match_accuracy"], 1.0)
        self.assertEqual(ev["escalation_precision"], 1.0)
        self.assertEqual(ev["escalation_recall"], 1.0)
        self.assertEqual(len(overview["ocr_comparison"]), 2)
        self.assertEqual(len(overview["phase3_comparison"]), 4)

    def test_missing_or_malformed_reports_handled_gracefully(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad_root = Path(tmp)
            (bad_root / "data" / "manifests").mkdir(parents=True)
            (bad_root / "data" / "manifests" / "dataset_summary.json").write_text("{corrupt", encoding="utf-8")
            (bad_root / "data" / "manifests" / "validation_report.json").write_text("[1, 2]", encoding="utf-8")

            overview = load_overview_metrics(bad_root)
            self.assertGreaterEqual(len(overview["warnings"]), 4)
            self.assertIsNone(overview["dataset"]["primary_claims_total"])
            self.assertEqual(overview["ocr_comparison"], [])
            self.assertEqual(overview["phase3_comparison"], [])

            parsed, err = load_json_safe(bad_root / "missing.json")
            self.assertIsNone(parsed)
            self.assertIn("Missing artifact", err or "")

    def test_claim_selection_and_pipeline_execution_c7781_and_escalated(self) -> None:
        catalog = list_available_synthetic_claims(REPO_ROOT)
        ids = [c["claim_id"] for c in catalog]
        self.assertIn("C-7781", ids)
        self.assertIn("CLM-0218", ids)

        # C-7781: INR 63,000 provisional payout & PENDING_HUMAN_DECISION
        c7781 = run_synthetic_claim_pipeline("C-7781", repo_root=REPO_ROOT)
        self.assertTrue(c7781["ok"], msg=c7781)
        self.assertEqual(c7781["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(c7781["final_decision"])
        self.assertIsNone(c7781["approved_payout"])
        self.assertEqual(c7781["recommended_action"], RecommendedAction.RECOMMEND_APPROVAL_WITH_DEDUCTIONS.value)
        self.assertEqual(c7781["provisional_payout"], 63000.0)
        self.assertFalse(c7781["task_outputs"]["TASK-004"]["confirmed_fraud"])
        self.assertNotIn("documents_dir", json.dumps(c7781.get("audit_events", [])))

        # Trace inspection cleanly preserves dependencies without fabricating task durations
        trace_view = build_execution_trace_view(c7781)
        self.assertTrue(trace_view["available"])
        self.assertEqual(len(trace_view["rows"]), 5)
        self.assertEqual(len(trace_view["executors_overview"]), 5)
        self.assertIsNotNone(trace_view["total_pipeline_ms"])
        self.assertEqual(trace_view["rows"][-1]["executor"], "payout_calculator")
        self.assertIn("TASK-002", trace_view["rows"][-1]["depends_on"])

        # Escalated claim: CLM-0218 (missing_hospital_bill) -> INR 0.00, RECOMMEND_REQUEST_DOCUMENTS
        esc = run_synthetic_claim_pipeline("CLM-0218", repo_root=REPO_ROOT)
        self.assertTrue(esc["ok"], msg=esc)
        self.assertEqual(esc["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(esc["final_decision"])
        self.assertEqual(esc["recommended_action"], RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value)
        self.assertEqual(esc["provisional_payout"], 0.0)
        self.assertIn("hospital_bill", esc["missing_documents"])

        # Path traversal & nonexistent claim return controlled error dict cleanly
        bad_trav = run_synthetic_claim_pipeline("../etc/passwd", repo_root=REPO_ROOT)
        self.assertFalse(bad_trav["ok"])
        self.assertIn("Invalid claim_id", bad_trav["error"])

        missing_cid = run_synthetic_claim_pipeline("SYNTH-DOES-NOT-EXIST", repo_root=REPO_ROOT)
        self.assertFalse(missing_cid["ok"])
        self.assertIn("not found", missing_cid["error"].lower())

    def test_financial_analysis_c7781_and_12pct_replan_cost_comparison(self) -> None:
        c7781 = run_synthetic_claim_pipeline("C-7781", repo_root=REPO_ROOT)
        fin_view = build_financial_analysis_view(
            REPO_ROOT,
            assessment=c7781,
            prior_utilized_sum_insured=0.0,
            operating_days_per_month=30,
        )
        ref = fin_view["c7781_reference"]
        self.assertEqual(ref["sum_insured_inr"], 500000.0)
        self.assertEqual(ref["previously_utilized_sum_insured_inr"], 0.0)
        self.assertEqual(ref["actual_room_rent_total_inr"], 32000.0)
        self.assertEqual(ref["allowed_room_rent_total_inr"], 20000.0)
        self.assertEqual(ref["proportionate_deduction_inr"], 15000.0)
        self.assertEqual(ref["eligible_expenses_inr"], 70000.0)
        self.assertEqual(ref["excluded_consumables_inr"], 6000.0)
        self.assertEqual(ref["excluded_expenses_total_inr"], 18000.0)
        self.assertEqual(ref["co_pay_inr"], 7000.0)
        self.assertEqual(ref["final_provisional_payable_inr"], 63000.0)

        active = fin_view["active_claim_financials"]
        assert active is not None
        self.assertEqual(active["final_provisional_payable_inr"], 63000.0)
        self.assertEqual(active["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)

        # Verify 12% extra planner call cost is included cleanly in cost comparison
        ac = fin_view["assignment_cost_comparison"]
        self.assertAlmostEqual(ac["react_baseline"]["total_cost_per_claim_inr"], 17.15, places=4)
        self.assertAlmostEqual(ac["planner_executor"]["expected_large_calls_per_claim"], 1.12, places=4)
        self.assertAlmostEqual(ac["planner_executor"]["expected_extra_replan_cost_per_claim_inr"], 0.147, places=4)
        self.assertAlmostEqual(ac["planner_executor"]["total_cost_per_claim_inr"], 2.254, places=4)
        self.assertAlmostEqual(ac["savings"]["percentage_savings"], 86.86, places=2)


class TestStreamlitAppSmoke(unittest.TestCase):
    """Verify Streamlit entry script renders cleanly via Streamlit AppTest when installed."""

    def test_streamlit_apptest_all_pages_render_real_figures(self) -> None:
        try:
            from streamlit.testing.v1 import AppTest
        except ImportError:
            self.skipTest("Optional [dashboard] extra (streamlit) is not installed")

        app_path = REPO_ROOT / "scripts" / "streamlit_app.py"
        self.assertTrue(app_path.exists())

        # Ensure streamlit app renders Page 1 (Overview) cleanly
        at = AppTest.from_file(str(app_path), default_timeout=20.0)
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))

        # Navigate across all 4 pages cleanly
        for page_label in ("Run a Synthetic Claim", "Execution Trace", "Financial Analysis", "Overview Dashboard"):
            at.sidebar.radio[0].set_value(page_label)
            at.run()
            self.assertFalse(at.exception, msg=f"{page_label}: {at.exception}")

        # Run C-7781 on Page 2 -> verify ₹63,000 and PENDING_HUMAN_DECISION
        at.sidebar.radio[0].set_value("Run a Synthetic Claim")
        at.run()
        at.button[0].click()  # Run Claim
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))
        metric_values = [m.value for m in at.metric]
        self.assertTrue(any("63,000" in str(v) for v in metric_values), msg=metric_values)
        self.assertTrue(
            any("PENDING_HUMAN_DECISION" in str(s.value) for s in [*at.warning, *at.info, *at.markdown]),
        )

        # Verify Page 3 renders active DAG trace for C-7781 cleanly
        at.sidebar.radio[0].set_value("Execution Trace")
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertTrue(any("payout_calculator" in str(m.value) for m in at.markdown))

        # Verify Page 4 renders C-7781 breakdown, active claim, and cost comparison cleanly
        at.sidebar.radio[0].set_value("Financial Analysis")
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))
        fin_metrics = [str(m.value) for m in at.metric]
        self.assertTrue(any("63,000" in v for v in fin_metrics), msg=fin_metrics)
        self.assertTrue(any("86.86%" in v for v in fin_metrics), msg=fin_metrics)


if __name__ == "__main__":
    unittest.main()
