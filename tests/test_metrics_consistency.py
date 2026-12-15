"""Cross-artifact consistency, held-out isolation, and anti-secret tests."""

from __future__ import annotations

import csv
import json
import re
import unittest
from pathlib import Path

from suraksha_claim_processor.dashboard_data import load_overview_metrics

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestRepositoryMetricsConsistency(unittest.TestCase):
    """Ensure validated JSON artifacts, source-of-truth ledger, docs, and dashboard agree."""

    def test_source_of_truth_and_dashboard_match_validated_json_artifacts(self) -> None:
        ledger_path = REPO_ROOT / "reports" / "PROJECT_METRICS_SOURCE_OF_TRUTH.md"
        self.assertTrue(ledger_path.exists(), "Central PROJECT_METRICS_SOURCE_OF_TRUTH.md missing")
        ledger_text = ledger_path.read_text(encoding="utf-8")

        exp_summary = json.loads(
            (REPO_ROOT / "data" / "synthetic" / "expanded" / "manifests" / "expanded_dataset_summary.json").read_text(
                encoding="utf-8"
            )
        )
        exec_eval = json.loads(
            (REPO_ROOT / "data" / "synthetic" / "expanded" / "reports" / "executor_evaluation.json").read_text(
                encoding="utf-8"
            )
        )
        replan_eval = json.loads(
            (REPO_ROOT / "data" / "synthetic" / "expanded" / "reports" / "planner_replanning_evaluation.json").read_text(
                encoding="utf-8"
            )
        )
        groq_summary = json.loads(
            (REPO_ROOT / "reports" / "groq_extraction_eval_299" / "summary_metrics.json").read_text(encoding="utf-8")
        )
        ocr_metrics = json.loads((REPO_ROOT / "reports" / "glm_ocr" / "ocr_metrics.json").read_text(encoding="utf-8"))
        phase3_cmp = json.loads(
            (REPO_ROOT / "reports" / "phase3_semantic_evaluation" / "comparison_metrics.json").read_text(
                encoding="utf-8"
            )
        )
        track_c = json.loads(
            (REPO_ROOT / "reports" / "phase3_semantic_evaluation" / "track_c_counterfactual_metrics.json").read_text(
                encoding="utf-8"
            )
        )
        cms_man = json.loads(
            (REPO_ROOT / "data" / "real" / "manifests" / "real_dataset_manifest.json").read_text(encoding="utf-8")
        )
        ind_man = json.loads(
            (REPO_ROOT / "data" / "real_indian" / "manifests" / "real_indian_dataset_manifest.json").read_text(
                encoding="utf-8"
            )
        )

        overview = load_overview_metrics(REPO_ROOT)
        self.assertEqual(overview["warnings"], [])

        # 1. Expanded 2,500-claim dataset parity
        self.assertEqual(exp_summary["total_unique_claims"], 2500)
        self.assertEqual(exp_summary["total_synthetic_pdfs"], 15985)
        self.assertEqual(exp_summary["splits_combined_2500"], {"development": 1750, "validation": 375, "held_out_test": 375})
        eds = overview["expanded_dataset"]
        self.assertEqual(eds["total_unique_claims"], exp_summary["total_unique_claims"])
        self.assertEqual(eds["total_synthetic_pdfs"], exp_summary["total_synthetic_pdfs"])
        self.assertEqual(eds["scenario_count"], len(exp_summary["scenario_counts_combined_2500"]))

        # 2. Expanded post-fix evaluation parity
        ov = exec_eval["overall_2500"]
        ex250 = exec_eval["existing_250"]
        self.assertAlmostEqual(ov["end_to_end_outcome_accuracy"], 0.9472, places=4)
        self.assertAlmostEqual(ov["payout_exact_match_accuracy"], 0.9624, places=4)
        self.assertAlmostEqual(ov["payout_mae_inr"], 3110.10, places=2)
        self.assertAlmostEqual(ov["fraud_macro_f1"], 0.8682, places=4)
        self.assertAlmostEqual(ov["fraud_risk_binary"]["f1"], 0.9669, places=4)
        self.assertAlmostEqual(ov["policy_validation_accuracy"], 0.9968, places=4)
        self.assertAlmostEqual(ov["medical_validation_accuracy"], 0.9968, places=4)
        self.assertAlmostEqual(ex250["end_to_end_outcome_accuracy"], 0.9760, places=4)

        eev = overview["expanded_evaluation"]
        self.assertAlmostEqual(eev["overall"]["end_to_end_outcome_accuracy"], ov["end_to_end_outcome_accuracy"], places=4)
        self.assertAlmostEqual(eev["overall"]["payout_exact_match_accuracy"], ov["payout_exact_match_accuracy"], places=4)
        self.assertAlmostEqual(eev["overall"]["fraud_macro_f1"], ov["fraud_macro_f1"], places=4)
        self.assertAlmostEqual(eev["overall"]["fraud_binary_f1"], ov["fraud_risk_binary"]["f1"], places=4)
        self.assertEqual(eev["replanning_summary"]["valid_dag_2500_total"], 2500)
        self.assertEqual(eev["replanning_summary"]["valid_dag_2500_passed"], 2500)
        self.assertEqual(eev["replanning_summary"]["operational_tests_passed"], 9)
        self.assertEqual(eev["replanning_summary"]["negative_dag_passed"], 6)
        self.assertTrue(replan_eval["valid_baseline_dag"]["passed"])
        self.assertEqual(len(replan_eval["dag_negative_validation_tests"]), 6)
        self.assertTrue(all(replan_eval["dag_negative_validation_tests"].values()))

        # 3. Groq 299 validation summary & held_out_test non-contamination
        self.assertEqual(groq_summary["split"], "validation")
        self.assertEqual(groq_summary["cohort_claims_total"], 299)
        self.assertFalse(groq_summary["held_out_test_used"])
        self.assertEqual(groq_summary["held_out_test_claims_evaluated"], 0)
        self.assertFalse(groq_summary["integrated_as_default_extractor"])
        g120 = groq_summary["aggregates"]["openai/gpt-oss-120b"]
        gdet = groq_summary["aggregates"]["deterministic_matched"]
        self.assertAlmostEqual(g120["overall_14_field_accuracy"], 0.9927, places=4)
        self.assertAlmostEqual(g120["readable_claim_14_field_exact_match"], 0.8983, places=4)
        self.assertAlmostEqual(g120["null_preservation_rate"], 0.9153, places=4)
        self.assertAlmostEqual(g120["inconsistency_detection_accuracy"], 0.7157, places=4)
        self.assertAlmostEqual(g120["estimated_cost_usd"], 0.579246, places=6)
        self.assertAlmostEqual(gdet["overall_14_field_accuracy"], 0.9970, places=4)
        self.assertAlmostEqual(gdet["readable_claim_14_field_exact_match"], 0.9576, places=4)
        self.assertAlmostEqual(gdet["null_preservation_rate"], 0.2034, places=4)
        self.assertAlmostEqual(overview["groq_validation_299"]["groq_120b"]["null_preservation_rate"], 0.9153, places=4)

        # 4. OCR (189 pages), Phase 3 (56 cases), US CMS (1,000), Indian ref (17 files)
        self.assertEqual(set(ocr_metrics["ocr_benchmarks"].keys()), {"tesseract", "glm_ocr"})
        self.assertEqual(set(phase3_cmp["summary_by_track"].keys()), {"A", "B", "B-full"})
        self.assertAlmostEqual(
            track_c["side_by_side_comparison"]["counterfactual_track_c"]["clean_end_to_end_accuracy"]["rate"],
            0.9643,
            places=4,
        )
        self.assertEqual(cms_man["total_verified_real_claims"], 1000)
        ind_acq = ind_man["acquisition_summary"]
        self.assertEqual(ind_acq["official_reference_artifacts_downloaded"], 17)
        self.assertEqual(ind_acq["genuine_indian_cashless_document_packages_acquired"], 0)
        self.assertEqual(ind_acq["genuine_indian_ombudsman_unique_cases_audited_locally"], 449)

        # 5. Ledger contains every canonical figure cleanly
        for expected_token in (
            "2,500",
            "15,985",
            "94.72%",
            "96.24%",
            "3,110.10",
            "0.8682",
            "0.9669",
            "99.68%",
            "97.60%",
            "299",
            "91.53%",
            "54 / 59",
            "89.83%",
            "95.76%",
            "0.579246",
            "445.51",
            "19,614.61",
            "67.86%",
            "96.43%",
            "1,000",
            "17",
            "449",
        ):
            self.assertIn(expected_token, ledger_text, msg=f"Missing canonical token in SOT: {expected_token}")

    def test_raw_groq_299_eval_has_zero_held_out_test_claims_if_present(self) -> None:
        raw_path = REPO_ROOT / "reports" / "groq_extraction_eval_299" / "validation_299_results.json"
        csv_path = REPO_ROOT / "data" / "synthetic" / "expanded" / "manifests" / "claims_2500.csv"
        if not raw_path.exists() or not csv_path.exists():
            self.skipTest("Optional local raw 299 dump or claims_2500.csv not present")

        raw = json.loads(raw_path.read_text(encoding="utf-8"))
        with csv_path.open("r", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        val_ids = {r["claim_id"] for r in rows if r["split"] == "validation"}
        held_out_ids = {r["claim_id"] for r in rows if r["split"] == "held_out_test"}
        self.assertEqual(len(val_ids), 375)
        self.assertEqual(len(held_out_ids), 375)

        cohort_ids = {
            c["claim_id"] if isinstance(c, dict) else str(c)
            for c in (raw.get("claims") or [])
        }
        self.assertEqual(len(cohort_ids), 299)
        self.assertTrue(cohort_ids.issubset(val_ids))
        self.assertEqual(cohort_ids & held_out_ids, set())

        # Also ensure no sensitive identifiers/aliases were kept in committed summary_metrics.json
        summary_text = (REPO_ROOT / "reports" / "groq_extraction_eval_299" / "summary_metrics.json").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("credentials_used_ids", summary_text)
        self.assertNotIn("groq-key-0", summary_text)

    def test_core_docs_contain_canonical_counts_no_stale_flags_and_zero_secrets(self) -> None:
        doc_paths = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "docs" / "TESTING.md",
            REPO_ROOT / "docs" / "EVALUATION.md",
            REPO_ROOT / "docs" / "LIMITATIONS.md",
            REPO_ROOT / "docs" / "HANDOFF.md",
            REPO_ROOT / "docs" / "STREAMLIT_DASHBOARD.md",
            REPO_ROOT / "docs" / "ARCHITECTURE.md",
            REPO_ROOT / "reports" / "PROJECT_METRICS_SOURCE_OF_TRUTH.md",
        ]
        for p in doc_paths:
            txt = p.read_text(encoding="utf-8")
            self.assertNotIn("--no-open", txt, msg=f"Invalid CLI flag --no-open in {p.name}")
            self.assertNotIn("185 tests", txt, msg=f"Stale test count in {p.name}")
            self.assertNotIn("14 offline", txt, msg=f"Stale test module count in {p.name}")
            self.assertNotIn("15 offline", txt, msg=f"Stale test module count in {p.name}")

        arch_text = (REPO_ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
        self.assertNotIn("EXEC4 --> EXEC5", arch_text)
        self.assertIn(".-> EXEC5", arch_text)

        secret_re = re.compile(r"(AIza[0-9A-Za-z_-]{20,}|gsk_[0-9A-Za-z_-]{20,}|hf_[0-9A-Za-z]{20,})")
        for folder in (REPO_ROOT / "src", REPO_ROOT / "scripts", REPO_ROOT / "docs"):
            for fp in folder.rglob("*.py"):
                self.assertIsNone(secret_re.search(fp.read_text(encoding="utf-8")), msg=f"Secret-like token in {fp}")
            for fp in folder.rglob("*.md"):
                self.assertIsNone(secret_re.search(fp.read_text(encoding="utf-8")), msg=f"Secret-like token in {fp}")
        for fp in (REPO_ROOT / "tests").rglob("*.py"):
            for m in secret_re.finditer(fp.read_text(encoding="utf-8")):
                low = m.group(0).lower()
                self.assertTrue(
                    any(tok in low for tok in ("fake", "mock", "synthetic", "forbidden", "should_never_appear")),
                    msg=f"Unexpected secret-like token in {fp}: {m.group(0)[:8]}...",
                )

        # Ensure Keypool remains strictly excluded from production and test modules
        for fp in list((REPO_ROOT / "src").rglob("*.py")) + list((REPO_ROOT / "scripts").rglob("*.py")):
            self.assertNotIn("import keypool", fp.read_text(encoding="utf-8").lower())


if __name__ == "__main__":
    unittest.main()
