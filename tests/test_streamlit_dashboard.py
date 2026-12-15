"""Tests for Suraksha Streamlit dashboard data preparation, execution safety, and UI."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

from suraksha_claim_processor.dashboard_data import (
    build_claim_monitor_view,
    build_claim_timeline_svg,
    build_dag_svg,
    build_execution_trace_view,
    build_financial_analysis_view,
    build_provisional_claim_report_pdf,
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

        # Verify Expanded 2,500-Claim Dataset & Post-Fix Pipeline Metrics against validated JSONs
        eds = overview["expanded_dataset"]
        self.assertTrue(eds["available"])
        self.assertEqual(eds["total_unique_claims"], 2500)
        self.assertEqual(eds["total_synthetic_pdfs"], 15985)
        self.assertEqual(eds["scenario_count"], 41)
        self.assertEqual(
            {r["split"]: r["claims"] for r in eds["splits"]},
            {"development": 1750, "validation": 375, "held_out_test": 375},
        )
        eev = overview["expanded_evaluation"]
        self.assertTrue(eev["available"])
        ov = eev["overall"]
        self.assertAlmostEqual(ov["policy_accuracy"], 0.9968, places=4)
        self.assertAlmostEqual(ov["fraud_macro_f1"], 0.8682, places=4)
        self.assertAlmostEqual(ov["fraud_binary_f1"], 0.9669, places=4)
        self.assertAlmostEqual(ov["payout_exact_match_accuracy"], 0.9624, places=4)
        self.assertAlmostEqual(ov["payout_mae_inr"], 3110.10, places=2)
        self.assertAlmostEqual(ov["end_to_end_outcome_accuracy"], 0.9472, places=4)
        self.assertAlmostEqual(eev["existing_250"]["end_to_end_outcome_accuracy"], 0.9760, places=4)
        self.assertAlmostEqual(eev["existing_250"]["payout_exact_match_accuracy"], 0.9760, places=4)

        # Verify Groq 299-Claim Validation Extraction Benchmark (strictly non-held-out)
        g299 = overview["groq_validation_299"]
        self.assertTrue(g299["available"])
        self.assertEqual(g299["split"], "validation")
        self.assertEqual(g299["cohort_claims_total"], 299)
        self.assertFalse(g299["held_out_test_used"])
        self.assertEqual(g299["held_out_test_claims_evaluated"], 0)
        self.assertAlmostEqual(g299["groq_120b"]["overall_14_field_accuracy"], 0.9927, places=4)
        self.assertAlmostEqual(g299["groq_120b"]["readable_claim_14_field_exact_match"], 0.8983, places=4)
        self.assertAlmostEqual(g299["groq_120b"]["null_preservation_rate"], 0.9153, places=4)
        self.assertAlmostEqual(g299["groq_120b"]["inconsistency_detection_accuracy"], 0.7157, places=4)
        self.assertAlmostEqual(g299["deterministic_baseline"]["overall_14_field_accuracy"], 0.9970, places=4)

        # Verify Auxiliary Real / Reference Dataset Boundaries
        refs = overview["reference_datasets"]
        self.assertEqual(refs["us_cms"]["total_verified_real_claims"], 1000)
        self.assertEqual(refs["indian_reference"]["official_reference_artifacts"], 17)
        self.assertEqual(refs["indian_reference"]["genuine_cashless_packets"], 0)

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

    def test_claim_monitor_view_svgs_pdf_and_no_fabricated_timings(self) -> None:
        catalog = list_available_synthetic_claims(REPO_ROOT)
        self.assertEqual(catalog[0]["claim_id"], "C-7781")
        self.assertTrue(catalog[0]["featured"])

        live_events: list[dict] = []
        c7781 = run_synthetic_claim_pipeline("C-7781", repo_root=REPO_ROOT, progress_callback=live_events.append)
        self.assertTrue(c7781["ok"])
        self.assertEqual([e["event"] for e in live_events[:3]], ["planner_started", "planner_completed", "task_started"])
        self.assertNotIn(str(REPO_ROOT), json.dumps(c7781))
        for doc in c7781["task_outputs"]["TASK-001"]["ingestion"]["documents"]:
            self.assertNotIn("path", doc)

        monitor = build_claim_monitor_view(c7781)
        self.assertTrue(monitor["available"])
        self.assertEqual(monitor["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(monitor["final_decision"])
        self.assertIsNone(monitor["approved_payout"])
        self.assertEqual(len(monitor["pipeline_stages"]), 5)
        # Sequential runner must not fabricate per-executor timings
        for st_item in monitor["pipeline_stages"]:
            self.assertIsNone(st_item["timing_ms"])
        self.assertEqual(monitor["documents_inventory"]["document_count"], 5)
        self.assertEqual(monitor["policy_verification"]["policy_id"], "SUR-HLT-2025-7781")
        self.assertTrue(monitor["medical_validation"]["valid"])
        self.assertFalse(monitor["fraud_assessment"]["confirmed_fraud"])
        self.assertFalse(monitor["fraud_assessment"]["fraud_established"])
        self.assertEqual(monitor["financial_breakdown"]["provisional_payout_inr"], 63000.0)
        self.assertEqual(monitor["financial_breakdown"]["pre_signoff_expected_payout_inr"], 0.0)

        dag_svg = build_dag_svg(monitor)
        tl_svg = build_claim_timeline_svg(monitor)
        self.assertIn("<svg ", dag_svg)
        self.assertIn("TASK-005", dag_svg)
        self.assertIn("<svg ", tl_svg)
        self.assertIn("PENDING_HUMAN_DECISION", tl_svg)

        pdf_bytes = build_provisional_claim_report_pdf(c7781)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        pdf_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        pdf_text = "\n".join(page.get_text() for page in pdf_doc)
        self.assertIn("PROVISIONAL", pdf_text)
        self.assertIn("PENDING_HUMAN_DECISION", pdf_text)
        self.assertIn("63,000.00", pdf_text)
        self.assertIn("SUR-HLT-2025-7781", pdf_text)
        self.assertNotIn(str(REPO_ROOT), pdf_text)

        # Missing-document claim still skips downstream executors and exports cleanly
        esc_events: list[dict] = []
        esc = run_synthetic_claim_pipeline("CLM-0218", repo_root=REPO_ROOT, progress_callback=esc_events.append)
        self.assertIn("task_skipped", {e["event"] for e in esc_events})
        esc_mon = build_claim_monitor_view(esc)
        self.assertEqual(esc_mon["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(esc_mon["final_decision"])
        self.assertEqual(esc_mon["recommended_action"], RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value)
        self.assertFalse(esc_mon["fraud_assessment"]["confirmed_fraud"])
        self.assertEqual(esc_mon["financial_breakdown"]["provisional_payout_inr"], 0.0)
        self.assertTrue(build_provisional_claim_report_pdf(esc).startswith(b"%PDF-"))

        with self.assertRaises(ValueError):
            build_provisional_claim_report_pdf({"ok": False, "error": "bad"})

    def test_orchestrated_local_mode_checks_readiness_without_cloud_calls(self) -> None:
        with patch(
            "suraksha_claim_processor.dashboard_data.check_local_orchestrator_readiness",
            return_value={
                "ready": False,
                "reachable": False,
                "model_present": False,
                "configured_model": "qwen3:8b",
                "memory_ok": True,
                "memory_breaches": [],
                "memory_telemetry": {},
                "reasons": ["Local Ollama unreachable in offline unit test"],
            },
        ):
            blocked = run_synthetic_claim_pipeline(
                "C-7781",
                repo_root=REPO_ROOT,
                execution_mode="orchestrated_local",
            )
            self.assertFalse(blocked["ok"])
            self.assertIn("Local orchestrated mode unavailable", blocked["error"])

        bad_mode = run_synthetic_claim_pipeline("C-7781", repo_root=REPO_ROOT, execution_mode="cloud_groq")
        self.assertFalse(bad_mode["ok"])
        self.assertIn("Unsupported execution_mode", bad_mode["error"])

    def test_orchestrated_progress_callback_and_real_timings_view(self) -> None:
        from suraksha_claim_processor.llm.privacy import PrivacyRequestContext
        from suraksha_claim_processor.orchestrator import AgentOrchestrator
        from tests.test_qwen_pipeline_mocked import _ollama_ok, _valid_plan_json

        from suraksha_claim_processor.llm_client import OllamaClient

        mock_client = OllamaClient(transport=lambda *_args, **_kw: _ollama_ok(_valid_plan_json("C-7781")))
        orch = AgentOrchestrator(
            mode="qwen_planner_deterministic_executors",
            llm_client=mock_client,
            privacy_context=PrivacyRequestContext.sensitive_local_only(),
            audit_log_path=None,
        )
        events: list[dict] = []
        raw_res = orch.process_claim("C-7781", REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents", progress_callback=events.append)
        raw_res["ok"] = True
        event_names = [e["event"] for e in events]
        self.assertIn("ocr_ingestion_completed", event_names)
        self.assertIn("planner_completed", event_names)
        self.assertIn("parallel_stage5_started", event_names)
        self.assertIn("parallel_stage5_completed", event_names)

        mon = build_claim_monitor_view(raw_res)
        self.assertEqual(mon["financial_breakdown"]["provisional_payout_inr"], 63000.0)
        self.assertEqual(mon["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        # In orchestrated mode, real Stage-5 per-executor timings recorded by orchestrator are preserved cleanly
        for stage in mon["pipeline_stages"]:
            self.assertIsNotNone(stage["timing_ms"])
            self.assertGreaterEqual(float(stage["timing_ms"]), 0.0)


class TestStreamlitAppSmoke(unittest.TestCase):
    """Verify Streamlit entry script renders cleanly via Streamlit AppTest when installed."""

    def test_streamlit_apptest_all_pages_render_real_figures(self) -> None:
        try:
            from streamlit.testing.v1 import AppTest
        except ImportError:
            self.skipTest("Optional [dashboard] extra (streamlit) is not installed")

        app_path = REPO_ROOT / "scripts" / "streamlit_app.py"
        self.assertTrue(app_path.exists())

        # Simulate a stale pre-edit running server process; Streamlit must reload leaf-first and bust @st.cache_data
        import suraksha_claim_processor.dashboard_data as dd_mod

        dd_mod._MODULE_LOADED_MTIME_NS = (0, 0, 0, 0)

        # Ensure streamlit app renders Page 1 (Overview) cleanly with expanded & 299-claim metrics
        at = AppTest.from_file(str(app_path), default_timeout=20.0)
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertEqual(dd_mod._MODULE_LOADED_MTIME_NS, dd_mod.compute_backend_mtimes_ns())
        ov_metrics = [str(m.value) for m in at.metric]
        self.assertTrue(any("2,500" in v for v in ov_metrics), msg=ov_metrics)
        self.assertTrue(any("15,985" in v for v in ov_metrics), msg=ov_metrics)
        self.assertTrue(any("94.72%" in v for v in ov_metrics), msg=ov_metrics)
        self.assertTrue(any("97.60%" in v for v in ov_metrics), msg=ov_metrics)
        self.assertFalse(any(v in ("Unavailable", "N/A") for v in ov_metrics), msg=ov_metrics)
        self.assertFalse(any("unavailable" in str(msg.value).lower() for msg in [*at.warning, *at.info]))
        self.assertTrue(
            any("held_out_test" in str(info.value) and "not integrated" in str(info.value).lower() for info in at.info)
        )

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

    def test_streamlit_presentation_mode_pdf_download_and_missing_doc_claim(self) -> None:
        try:
            from streamlit.testing.v1 import AppTest
        except ImportError:
            self.skipTest("Optional [dashboard] extra (streamlit) is not installed")

        app_path = REPO_ROOT / "scripts" / "streamlit_app.py"
        at = AppTest.from_file(str(app_path), default_timeout=20.0)
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))

        # Toggle Presentation / Demo Mode ON and navigate to Claim Processing Monitor
        at.sidebar.toggle[0].set_value(True)
        at.sidebar.radio[0].set_value("Run a Synthetic Claim")
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))

        # Run featured C-7781 and check Provisional PDF download button appears
        at.button[0].click()
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertTrue(any("63,000" in str(m.value) for m in at.metric))
        self.assertTrue(len(at.get("download_button")) >= 1)

        # Select CLM-0218 (missing_hospital_bill) and verify safe escalation
        missing_opt = next(o for o in at.selectbox[0].options if "CLM-0218" in o)
        at.selectbox[0].set_value(missing_opt)
        at.run()
        at.button[0].click()
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertTrue(any("RECOMMEND_REQUEST_DOCUMENTS" in str(m.value) for m in at.metric))
        self.assertTrue(any("PENDING_HUMAN_DECISION" in str(s.value) for s in at.warning))


if __name__ == "__main__":
    unittest.main()
