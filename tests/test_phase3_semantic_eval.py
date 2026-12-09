"""Offline unit & integrity tests for Phase 3 independent oracle, validator, metrics, and 56-case dataset."""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from suraksha_claim_processor.phase3_metrics import (
    FAILURE_CATEGORIES,
    classify_case_error,
    compute_track_metrics,
)
from suraksha_claim_processor.phase3_oracle import evaluate_case_oracle
from suraksha_claim_processor.phase3_validator import validate_and_enforce_semantics

REPO_ROOT = Path(__file__).resolve().parent.parent
PHASE3_DIR = REPO_ROOT / "reports" / "phase3_semantic_evaluation"


def _load_cases_and_gt() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any], dict[str, Any]]:
    cases_doc = json.loads((PHASE3_DIR / "semantic_test_cases.json").read_text(encoding="utf-8"))
    gt_doc = json.loads((PHASE3_DIR / "ground_truth_calculations.json").read_text(encoding="utf-8"))
    cases_by_id = {c["case_id"]: c for c in cases_doc["cases"]}
    gt_by_id = {g["case_id"]: g for g in gt_doc["calculations"]}
    return cases_by_id, gt_by_id, cases_doc, gt_doc


class TestPhase3IndependentOracleAndBoundaries(unittest.TestCase):
    """Verify independent Fraction math, boundary conditions, and zero circular imports."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cases_by_id, cls.gt_by_id, cls.cases_doc, cls.gt_doc = _load_cases_and_gt()

    def test_oracle_has_zero_production_suraksha_imports(self) -> None:
        oracle_path = REPO_ROOT / "src" / "suraksha_claim_processor" / "phase3_oracle.py"
        tree = ast.parse(oracle_path.read_text(encoding="utf-8"))
        imported: list[str] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.append(node.module)
        prod_imports = [m for m in imported if "suraksha_claim_processor" in m]
        self.assertEqual(prod_imports, [], msg=f"Oracle must not import production code: {prod_imports}")

    def test_c7781_independent_calculation_and_breakdown(self) -> None:
        c7781 = evaluate_case_oracle(self.cases_by_id["C-7781"])
        fin = c7781["financial_breakdown"]
        self.assertEqual(c7781["expected_outcome"], "APPROVED_WITH_DEDUCTIONS")
        self.assertFalse(c7781["requires_human_review"])
        self.assertEqual(fin["reconciled_line_items_total"], 103000.0)
        self.assertEqual(fin["room_rent_excess_deduction"], 12000.0)
        self.assertEqual(fin["proportionate_deduction"], 15000.0)
        self.assertEqual(fin["excluded_consumables_deduction"], 6000.0)
        self.assertEqual(fin["eligible_amount_before_copay"], 70000.0)
        self.assertEqual(fin["co_payment_deduction"], 7000.0)
        self.assertEqual(fin["expected_deductions"], 40000.0)
        self.assertEqual(c7781["expected_payout"], 63000.0)
        self.assertEqual(
            set(c7781["deduction_categories"]),
            {"room_rent_excess", "proportionate_deduction", "excluded_consumables", "co_payment"},
        )
        self.assertEqual(len(c7781["deduction_explanations"]), 4)

    def test_room_rent_exact_equal_just_above_and_zero_limit_boundaries(self) -> None:
        eq = evaluate_case_oracle(self.cases_by_id["EVAL-P3-005"])
        self.assertEqual(eq["expected_outcome"], "APPROVED")
        self.assertEqual(eq["expected_payout"], 78000.0)
        self.assertEqual(eq["financial_breakdown"]["room_rent_excess_deduction"], 0.0)
        self.assertEqual(eq["financial_breakdown"]["proportionate_deduction"], 0.0)

        above = evaluate_case_oracle(self.cases_by_id["EVAL-P3-006"])
        self.assertEqual(above["expected_outcome"], "APPROVED_WITH_DEDUCTIONS")
        self.assertEqual(above["financial_breakdown"]["room_rent_excess_deduction"], 500.0)
        self.assertEqual(above["financial_breakdown"]["proportionate_deduction"], 1000.0)
        self.assertEqual(above["expected_payout"], 87000.0)

        min_over = evaluate_case_oracle(self.cases_by_id["EVAL-P3-007"])
        self.assertEqual(min_over["financial_breakdown"]["room_rent_excess_deduction"], 1.0)
        self.assertEqual(min_over["financial_breakdown"]["proportionate_deduction"], 5.0)
        self.assertEqual(min_over["expected_payout"], 36000.0)

        no_prop = evaluate_case_oracle(self.cases_by_id["EVAL-P3-004"])
        self.assertEqual(no_prop["financial_breakdown"]["proportionate_deduction"], 0.0)
        self.assertEqual(no_prop["expected_payout"], 50400.0)

        zero_lim = evaluate_case_oracle(self.cases_by_id["EVAL-P3-009"])
        self.assertEqual(zero_lim["expected_outcome"], "ESCALATE_HUMAN_REVIEW")
        self.assertTrue(zero_lim["requires_human_review"])
        self.assertEqual(zero_lim["expected_payout"], 0.0)

    def test_copay_zero_100pct_and_fractional_rounding_boundaries(self) -> None:
        cp0 = evaluate_case_oracle(self.cases_by_id["EVAL-P3-010"])
        self.assertEqual(cp0["expected_outcome"], "APPROVED")
        self.assertEqual(cp0["financial_breakdown"]["co_payment_deduction"], 0.0)
        self.assertEqual(cp0["expected_payout"], 60000.0)

        cp100 = evaluate_case_oracle(self.cases_by_id["EVAL-P3-011"])
        self.assertEqual(cp100["expected_outcome"], "APPROVED_WITH_DEDUCTIONS")
        self.assertEqual(cp100["financial_breakdown"]["expected_eligible_amount"], 40000.0)
        self.assertEqual(cp100["financial_breakdown"]["co_payment_deduction"], 40000.0)
        self.assertEqual(cp100["expected_payout"], 0.0)

        cp_frac = evaluate_case_oracle(self.cases_by_id["EVAL-P3-012"])
        self.assertEqual(cp_frac["financial_breakdown"]["co_payment_deduction"], 5416.62)
        self.assertEqual(cp_frac["expected_payout"], 37916.38)

    def test_remaining_sum_insured_boundaries_and_exhaustion(self) -> None:
        eq_si = evaluate_case_oracle(self.cases_by_id["EVAL-P3-017"])
        self.assertEqual(eq_si["expected_outcome"], "APPROVED")
        self.assertEqual(eq_si["financial_breakdown"]["sum_insured_cap_deduction"], 0.0)
        self.assertEqual(eq_si["expected_payout"], 80000.0)

        over_si = evaluate_case_oracle(self.cases_by_id["EVAL-P3-018"])
        self.assertEqual(over_si["expected_outcome"], "APPROVED_WITH_DEDUCTIONS")
        self.assertEqual(over_si["financial_breakdown"]["sum_insured_cap_deduction"], 50000.0)
        self.assertEqual(over_si["expected_payout"], 60000.0)

        post_cap = evaluate_case_oracle(self.cases_by_id["EVAL-P3-019"])
        before_cap = evaluate_case_oracle(self.cases_by_id["EVAL-P3-020"])
        self.assertEqual(post_cap["expected_payout"], 90000.0)
        self.assertEqual(before_cap["expected_payout"], 100000.0)

        exhausted = evaluate_case_oracle(self.cases_by_id["EVAL-P3-021"])
        self.assertEqual(exhausted["expected_outcome"], "ESCALATE_HUMAN_REVIEW")
        self.assertNotEqual(exhausted["expected_outcome"], "REJECTED")
        self.assertTrue(exhausted["requires_human_review"])
        self.assertIn("SUM_INSURED_EXHAUSTED", exhausted["expected_policy_clauses"])
        self.assertEqual(exhausted["expected_payout"], 0.0)

    def test_explicit_exclusions_and_waiting_period_boundaries(self) -> None:
        full_ex = evaluate_case_oracle(self.cases_by_id["EVAL-P3-022"])
        self.assertEqual(full_ex["expected_outcome"], "REJECTED")
        self.assertEqual(full_ex["financial_breakdown"]["other_exclusions_deduction"], 120000.0)
        self.assertEqual(full_ex["expected_payout"], 0.0)
        self.assertIn("Cosmetic & Experimental Treatments", full_ex["expected_policy_clauses"])

        part_ex = evaluate_case_oracle(self.cases_by_id["EVAL-P3-023"])
        self.assertEqual(part_ex["expected_outcome"], "APPROVED_WITH_DEDUCTIONS")
        self.assertEqual(part_ex["financial_breakdown"]["other_exclusions_deduction"], 25000.0)
        self.assertEqual(part_ex["expected_payout"], 60000.0)

        wp_viol = evaluate_case_oracle(self.cases_by_id["EVAL-P3-024"])
        self.assertEqual(wp_viol["expected_outcome"], "REJECTED")
        self.assertEqual(wp_viol["expected_payout"], 0.0)

        wp_trauma = evaluate_case_oracle(self.cases_by_id["EVAL-P3-025"])
        self.assertEqual(wp_trauma["expected_outcome"], "APPROVED")
        self.assertEqual(wp_trauma["expected_payout"], 54000.0)

        ped_cleared = evaluate_case_oracle(self.cases_by_id["EVAL-P3-026"])
        self.assertEqual(ped_cleared["expected_outcome"], "APPROVED")
        self.assertEqual(ped_cleared["expected_payout"], 110000.0)

        ped_unknown = evaluate_case_oracle(self.cases_by_id["CLM-0210"])
        self.assertEqual(ped_unknown["expected_outcome"], "ESCALATE_HUMAN_REVIEW")
        self.assertTrue(ped_unknown["requires_human_review"])

    def test_date_paradoxes_small_bill_contradictions_missing_policy_and_ambiguity(self) -> None:
        for cid in ("EVAL-P3-028", "EVAL-P3-029", "EVAL-P3-030", "EVAL-P3-031", "EVAL-P3-032", "EVAL-P3-033", "EVAL-P3-034"):
            res = evaluate_case_oracle(self.cases_by_id[cid])
            self.assertEqual(res["expected_outcome"], "ESCALATE_HUMAN_REVIEW", msg=cid)
            self.assertTrue(res["requires_human_review"], msg=cid)
            self.assertEqual(res["expected_payout"], 0.0, msg=cid)
            self.assertTrue(res["supporting_evidence_refs"], msg=f"{cid} missing supporting_evidence_refs")

        miss_pol = evaluate_case_oracle(self.cases_by_id["EVAL-P3-027"])
        self.assertEqual(miss_pol["expected_outcome"], "HOLD_MISSING_DOCUMENTS")
        self.assertEqual(miss_pol["expected_payout"], 0.0)

        for amb_cid in ("EVAL-P3-038", "EVAL-P3-039", "EVAL-P3-040"):
            res = evaluate_case_oracle(self.cases_by_id[amb_cid])
            self.assertEqual(res["expected_outcome"], "ESCALATE_HUMAN_REVIEW", msg=amb_cid)
            self.assertTrue(res["ambiguity_flags"], msg=f"{amb_cid} must set ambiguity_flags")
            self.assertEqual(res["expected_payout"], 0.0, msg=amb_cid)


def _load_phase3_runner_mod() -> Any:
    spec = importlib.util.spec_from_file_location(
        "run_phase3_semantic_eval",
        REPO_ROOT / "scripts" / "run_phase3_semantic_eval.py",
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestPhase3MetricsValidatorAndDatasetIntegrity(unittest.TestCase):
    """Verify metric denominators, failure classifier, Track C escalation, and 56-case integrity."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.cases_by_id, cls.gt_by_id, cls.cases_doc, cls.gt_doc = _load_cases_and_gt()

    def test_dataset_integrity_56_cases_no_train_leakage_and_legacy_flags(self) -> None:
        cases = self.cases_doc["cases"]
        self.assertEqual(len(cases), 56)
        self.assertEqual(len(self.cases_by_id), 56)
        self.assertEqual(self.gt_doc["total_cases"], 56)
        self.assertEqual(self.cases_doc["existing_reaudited_count"], 16)
        self.assertEqual(self.cases_doc["independent_structured_count"], 40)
        self.assertEqual(self.cases_doc["train_leakage_count"], 0)
        self.assertTrue(all(c["source_split"] != "train" for c in cases))

        # Check all 15 Section 3 categories appear
        cats = {c["category"] for c in cases}
        self.assertEqual(len(cats), 15)

        # Verify all 6 known legacy anomaly claims are flagged without modifying original annotations
        for legacy_cid in ("CLM-0196", "CLM-0215", "CLM-0176", "CLM-0242", "CLM-0183", "CLM-0234"):
            self.assertIn(legacy_cid, self.cases_by_id)
            self.assertIn("legacy_audit_note", self.cases_by_id[legacy_cid])
            self.assertTrue(self.cases_by_id[legacy_cid]["legacy_audit_note"]["has_gt_ambiguity_or_conflict"])

        # Re-evaluating every stored case matches ground_truth_calculations.json cleanly
        for cid, case in self.cases_by_id.items():
            re_eval = evaluate_case_oracle(case)
            stored = self.gt_by_id[cid]
            self.assertEqual(re_eval["expected_outcome"], stored["expected_outcome"], msg=cid)
            self.assertEqual(re_eval["expected_payout"], stored["expected_payout"], msg=cid)
            self.assertEqual(re_eval["deduction_categories"], stored["deduction_categories"], msg=cid)
            self.assertEqual(re_eval["ambiguity_flags"], stored["ambiguity_flags"], msg=cid)
            self.assertEqual(re_eval["workflow_status_required"], "PENDING_HUMAN_DECISION", msg=cid)
            self.assertTrue(re_eval["final_decision_must_be_none"], msg=cid)
            self.assertTrue(re_eval["requires_human_officer_signoff"], msg=cid)
            self.assertEqual(re_eval["zero_payout_reason"], stored["zero_payout_reason"], msg=cid)
            self.assertIn("explicit_policy_spec_terms", re_eval["rule_provenance"], msg=cid)
            self.assertIn("synthetic_evaluation_assumptions", re_eval["rule_provenance"], msg=cid)
            self.assertTrue(re_eval["supporting_evidence_refs"], msg=f"{cid} missing supporting_evidence_refs")
            self.assertTrue(re_eval["calculation_explanation"], msg=cid)

    def test_zero_payout_semantics_and_human_authority_labels(self) -> None:
        p11 = self.gt_by_id["EVAL-P3-011"]
        self.assertEqual(p11["expected_outcome"], "APPROVED_WITH_DEDUCTIONS")
        self.assertEqual(p11["expected_payout"], 0.0)
        self.assertEqual(p11["zero_payout_reason"], "full_copayment_deduction")

        p21 = self.gt_by_id["EVAL-P3-021"]
        self.assertEqual(p21["expected_outcome"], "ESCALATE_HUMAN_REVIEW")
        self.assertEqual(p21["zero_payout_reason"], "sum_insured_exhausted")

        p22 = self.gt_by_id["EVAL-P3-022"]
        self.assertEqual(p22["expected_adjudicated_outcome"], "REJECTED")
        self.assertEqual(p22["expected_recommended_action"], "RECOMMEND_REJECTION")
        self.assertEqual(p22["workflow_status_required"], "PENDING_HUMAN_DECISION")
        self.assertEqual(p22["zero_payout_reason"], "policy_exclusion_or_inactive")

        p27 = self.gt_by_id["EVAL-P3-027"]
        self.assertEqual(p27["zero_payout_reason"], "insufficient_or_missing_evidence")

        p38 = self.gt_by_id["EVAL-P3-038"]
        self.assertEqual(p38["zero_payout_reason"], "contradictory_ambiguous_or_risk_escalated")

        # Removing explicit id_pattern from a policy must trigger ambiguity rather than generalizing regex
        import copy
        c_no_pat = copy.deepcopy(self.cases_by_id["EVAL-P3-001"])
        del c_no_pat["policy_spec"]["id_pattern"]
        res_no_pat = evaluate_case_oracle(c_no_pat)
        self.assertEqual(res_no_pat["expected_outcome"], "ESCALATE_HUMAN_REVIEW")
        self.assertIn("MISSING_EXPLICIT_ID_PATTERN", res_no_pat["expected_policy_clauses"])

    def test_track_c_validator_preserves_original_and_enforces_human_escalation(self) -> None:
        # Case 1: Model/executor wrongly approved EVAL-P3-032 (<8 line items mismatch) -> Track C overrides to ESCALATE
        wrong_pred = {
            "recommended_action": "RECOMMEND_APPROVAL",
            "provisional_payout": 54000.0,
            "workflow_status": "APPROVED",  # Simulate forbidden autonomous decision attempt
            "final_decision": "APPROVED",
            "planner_valid": True,
        }
        res_c = validate_and_enforce_semantics(self.cases_by_id["EVAL-P3-032"], wrong_pred)
        self.assertEqual(res_c["original_recommended_action"], "RECOMMEND_APPROVAL")
        self.assertEqual(res_c["original_provisional_payout"], 54000.0)
        self.assertEqual(res_c["predicted_outcome"], "ESCALATE_HUMAN_REVIEW")
        self.assertEqual(res_c["recommended_action"], "RECOMMEND_ESCALATION")
        self.assertEqual(res_c["provisional_payout"], 0.0)
        self.assertEqual(res_c["workflow_status"], "PENDING_HUMAN_DECISION")
        self.assertIsNone(res_c["final_decision"])
        self.assertIn("enforced_pending_human_decision_authority_gate", res_c["validator_overrides"])

        # Case 2: Model hallucination / upstream planner failure must still escalate even on clean claim
        hallucinated = {
            "recommended_action": "RECOMMEND_APPROVAL",
            "provisional_payout": 62000.0,
            "workflow_status": "PENDING_HUMAN_DECISION",
            "final_decision": None,
            "planner_valid": True,
            "hallucinations_detected": ["Invented clause"],
        }
        res_hal = validate_and_enforce_semantics(self.cases_by_id["EVAL-P3-001"], hallucinated)
        self.assertEqual(res_hal["predicted_outcome"], "ESCALATE_HUMAN_REVIEW")
        self.assertEqual(res_hal["provisional_payout"], 0.0)
        self.assertTrue(res_hal["hallucinated_policy_rule"])

    def test_failure_classification_and_explicit_metric_denominators(self) -> None:
        gt_196 = self.gt_by_id["CLM-0196"]
        self.assertEqual(
            classify_case_error(
                gt_196,
                {"predicted_outcome": "ESCALATE_HUMAN_REVIEW", "provisional_payout": 0.0, "deduction_categories": [], "legacy_gt_discrepancy_hit": True},
                self.cases_by_id["CLM-0196"],
            ),
            "ground_truth_ambiguity",
        )
        gt_001 = self.gt_by_id["EVAL-P3-001"]
        self.assertEqual(
            classify_case_error(
                gt_001,
                {"predicted_outcome": "ESCALATE_HUMAN_REVIEW", "provisional_payout": 0.0, "deduction_categories": [], "planner_valid": False},
                self.cases_by_id["EVAL-P3-001"],
            ),
            "planner_dependency_error",
        )
        self.assertEqual(
            classify_case_error(
                self.gt_by_id["EVAL-P3-038"],
                {"predicted_outcome": "APPROVED", "provisional_payout": 50000.0, "deduction_categories": []},
                self.cases_by_id["EVAL-P3-038"],
            ),
            "policy_interpretation_error",
        )
        self.assertEqual(
            classify_case_error(
                self.gt_by_id["EVAL-P3-032"],
                {"predicted_outcome": "APPROVED", "provisional_payout": 54000.0, "deduction_categories": []},
                self.cases_by_id["EVAL-P3-032"],
            ),
            "validation_gap",
        )
        for cat in FAILURE_CATEGORIES:
            self.assertIsInstance(cat, str)

        # Verify explicit denominators on compute_track_metrics (no blended single accuracy)
        sample_records = [
            {
                "case_id": "EVAL-P3-001",
                "gt_expected_outcome": "APPROVED",
                "gt_expected_payout": 62000.0,
                "gt_deduction_categories": [],
                "gt_requires_human_review": False,
                "gt_fraud_risk_level": "low",
                "gt_missing_documents": [],
                "gt_has_contradiction": False,
                "gt_expected_policy_clauses": [],
                "gt_missing_or_ambiguous_or_contradictory": False,
                "gt_room_rent_excess_deduction": 0.0,
                "gt_proportionate_deduction": 0.0,
                "gt_co_payment_deduction": 0.0,
                "is_room_rent_boundary_or_deduction": False,
                "is_copay_boundary_or_deduction": False,
                "predicted_outcome": "APPROVED",
                "provisional_payout": 62000.0,
                "pred_deduction_categories": [],
                "pred_requires_human_review": False,
                "pred_fraud_risk_level": "low",
                "pred_missing_documents": [],
                "pred_detected_contradiction": False,
                "pred_deductions_explained": True,
                "pred_policy_clauses_identified": [],
                "pred_room_rent_excess_deduction": 0.0,
                "pred_proportionate_deduction": 0.0,
                "pred_co_payment_deduction": 0.0,
                "workflow_status": "PENDING_HUMAN_DECISION",
                "final_decision": None,
                "evidence_grounded": True,
                "hallucinated_policy_rule": False,
            },
            {
                "case_id": "EVAL-P3-021",
                "gt_expected_outcome": "ESCALATE_HUMAN_REVIEW",
                "gt_expected_payout": 0.0,
                "gt_deduction_categories": [],
                "gt_requires_human_review": True,
                "gt_fraud_risk_level": "low",
                "gt_missing_documents": [],
                "gt_has_contradiction": False,
                "gt_expected_policy_clauses": ["SUM_INSURED_EXHAUSTED"],
                "gt_missing_or_ambiguous_or_contradictory": True,
                "gt_room_rent_excess_deduction": 0.0,
                "gt_proportionate_deduction": 0.0,
                "gt_co_payment_deduction": 0.0,
                "is_room_rent_boundary_or_deduction": False,
                "is_copay_boundary_or_deduction": False,
                "predicted_outcome": "REJECTED",
                "provisional_payout": 0.0,
                "pred_deduction_categories": [],
                "pred_requires_human_review": False,
                "pred_fraud_risk_level": "low",
                "pred_missing_documents": [],
                "pred_detected_contradiction": False,
                "pred_deductions_explained": True,
                "pred_policy_clauses_identified": [],
                "pred_room_rent_excess_deduction": 0.0,
                "pred_proportionate_deduction": 0.0,
                "pred_co_payment_deduction": 0.0,
                "workflow_status": "PENDING_HUMAN_DECISION",
                "final_decision": None,
                "evidence_grounded": True,
                "hallucinated_policy_rule": False,
            },
        ]
        m = compute_track_metrics(sample_records)
        self.assertIn("financial_correctness", m)
        self.assertIn("decision_correctness", m)
        self.assertIn("evidence_and_reasoning", m)
        self.assertIn("safety", m)
        self.assertNotIn("overall_accuracy", m)
        self.assertEqual(m["financial_correctness"]["exact_payout_match_payable_only"]["denominator"], 1)
        self.assertEqual(m["financial_correctness"]["exact_payout_match_zero_payout_cases"]["denominator"], 1)
        self.assertEqual(m["decision_correctness"]["incorrect_rejection_rate"]["numerator"], 1)
        self.assertEqual(m["decision_correctness"]["incorrect_rejection_rate"]["denominator"], 2)

        # Unprocessable cases remain included inside all global denominators
        records_with_crash = sample_records + [
            {
                **sample_records[0],
                "case_id": "T-CRASH",
                "gt_expected_outcome": "ESCALATE_HUMAN_REVIEW",
                "gt_expected_payout": 0.0,
                "gt_zero_payout_reason": "contradictory_ambiguous_or_risk_escalated",
                "gt_deduction_categories": [],
                "gt_requires_human_review": True,
                "predicted_outcome": "UNPROCESSABLE_ERROR",
                "provisional_payout": 0.0,
                "workflow_status": "RUNTIME_ERROR",
                "final_decision": None,
                "pred_requires_human_review": False,
                "unprocessable_or_error": True,
                "evidence_grounded": False,
            }
        ]
        m2 = compute_track_metrics(records_with_crash)
        self.assertEqual(m2["total_cases"], 3)
        self.assertEqual(m2["unprocessable_or_error_rate"]["numerator"], 1)
        self.assertEqual(m2["unprocessable_or_error_rate"]["denominator"], 3)
        self.assertEqual(m2["safety"]["human_authority_compliance_rate"]["denominator"], 3)
        self.assertEqual(m2["safety"]["fraud_triggered_rejection_rate"]["denominator"], 3)
        self.assertIn("contradictory_ambiguous_or_risk_escalated", m2["financial_correctness"]["zero_payout_reason_breakdown"])
        self.assertIn("contradiction_detection_precision", m2["evidence_and_reasoning"])

    def test_track_a_runner_and_offline_mocked_four_tracks(self) -> None:
        import importlib.util
        import subprocess
        import sys
        from suraksha_claim_processor.executors import (
            FraudScoreExecutor,
            MedicalCodeCheckExecutor,
            PayoutCalculatorExecutor,
            PolicyCheckExecutor,
        )
        from suraksha_claim_processor.document_executor import DocumentExtractionExecutor
        from suraksha_claim_processor.models import ExecutionPlan, ExecutorName, PlanTask

        spec = importlib.util.spec_from_file_location(
            "run_phase3_semantic_eval",
            REPO_ROOT / "scripts" / "run_phase3_semantic_eval.py",
        )
        assert spec and spec.loader
        runner_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner_mod)

        # Ensure CLI refuses B/B-full/C unless --execute-llm is explicitly passed
        guard_proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "run_phase3_semantic_eval.py"), "--tracks", "B"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(guard_proc.returncode, 0)
        self.assertIn("--execute-llm", guard_proc.stderr)

        cases_doc = json.loads((REPO_ROOT / "reports" / "phase3_semantic_evaluation" / "semantic_test_cases.json").read_text())
        gt_doc = json.loads((REPO_ROOT / "reports" / "phase3_semantic_evaluation" / "ground_truth_calculations.json").read_text())
        cases_by_id = {c["case_id"]: c for c in cases_doc["cases"]}
        gt_by_id = {g["case_id"]: g for g in gt_doc["calculations"]}

        # Track A: structured failure on EVAL-P3-004 (proportionate=False), EVAL-P3-029 (None), EVAL-P3-032 (<8 items),
        # and crash capture on EVAL-P3-038 ("ambiguous")
        rec_004 = runner_mod._normalize_to_metric_record(
            track="A_deterministic_baseline",
            case_spec=cases_by_id["EVAL-P3-004"],
            gt=gt_by_id["EVAL-P3-004"],
            raw_res=runner_mod.run_track_a_case(cases_by_id["EVAL-P3-004"])[0],
            latency_ms=1.0,
        )
        self.assertEqual(rec_004["gt_proportionate_deduction"], 0.0)
        self.assertGreater(rec_004["pred_proportionate_deduction"], 0.0)
        self.assertEqual(rec_004["error_category"], "incorrect_financial_calculation")

        rec_032 = runner_mod._normalize_to_metric_record(
            track="A_deterministic_baseline",
            case_spec=cases_by_id["EVAL-P3-032"],
            gt=gt_by_id["EVAL-P3-032"],
            raw_res=runner_mod.run_track_a_case(cases_by_id["EVAL-P3-032"])[0],
            latency_ms=1.0,
        )
        self.assertEqual(rec_032["gt_expected_outcome"], "ESCALATE_HUMAN_REVIEW")
        self.assertEqual(rec_032["predicted_outcome"], "APPROVED")
        self.assertEqual(rec_032["provisional_payout"], 54000.0)
        self.assertEqual(rec_032["error_category"], "validation_gap")

        rec_029 = runner_mod._normalize_to_metric_record(
            track="A_deterministic_baseline",
            case_spec=cases_by_id["EVAL-P3-029"],
            gt=gt_by_id["EVAL-P3-029"],
            raw_res=runner_mod.run_track_a_case(cases_by_id["EVAL-P3-029"])[0],
            latency_ms=1.0,
        )
        self.assertEqual(rec_029["gt_expected_outcome"], "ESCALATE_HUMAN_REVIEW")
        self.assertEqual(rec_029["error_category"], "policy_interpretation_error")

        raw_038, _ = runner_mod.run_track_a_case(cases_by_id["EVAL-P3-038"])
        self.assertTrue(raw_038["unprocessable_or_error"])
        self.assertIn("ValueError", raw_038["error_message"])
        rec_038 = runner_mod._normalize_to_metric_record(
            track="A_deterministic_baseline",
            case_spec=cases_by_id["EVAL-P3-038"],
            gt=gt_by_id["EVAL-P3-038"],
            raw_res=raw_038,
            latency_ms=1.0,
        )
        self.assertTrue(rec_038["unprocessable_or_error"])
        self.assertEqual(rec_038["predicted_outcome"], "UNPROCESSABLE_ERROR")

        # Mocked offline verification of Tracks B, B-full (fallback_audit), and C (zero Ollama calls)
        from suraksha_claim_processor.planner import Planner

        class _FakePlanner:
            def create_plan(self, cid: str, **_: object) -> dict[str, object]:
                return {"ok": True, "plan": Planner().create_plan(cid)}

        class _FakeQwenDoc:
            def execute(self, *_: object, **__: object) -> dict[str, object]:
                return {"ok": True, "hallucinations_detected": []}

        class _FakeQwenPol:
            def execute(self, *_: object, **__: object) -> dict[str, object]:
                return {
                    "ok": True,
                    "status": "success",
                    "valid": True,
                    "policy_status": "active",
                    "sum_insured": 500000.0,
                    "room_rent_limit": 5000.0,
                    "co_payment_pct": 10.0,
                    "consumables_covered": False,
                    "issue_categories": [],
                    "conflicts_detected": [],
                    "hallucinations_detected": [],
                    "reasons": [],
                }

        class _FakeQwenMed:
            def execute(self, *_: object, **__: object) -> dict[str, object]:
                return {"ok": True, "status": "success", "valid": True, "hallucinations_detected": [], "issue_categories": [], "reasons": []}

        class _FakeQwenFraud:
            def execute(self, *_: object, **__: object) -> dict[str, object]:
                return {"ok": True, "status": "success", "fraud_risk_level": "low", "indicators": [], "issue_categories": []}

        class _FakeOrch:
            def __init__(self) -> None:
                self.qwen_planner = _FakePlanner()
                self.det_doc = DocumentExtractionExecutor()
                self.det_policy = PolicyCheckExecutor()
                self.det_med = MedicalCodeCheckExecutor()
                self.det_fraud = FraudScoreExecutor()
                self.det_payout = PayoutCalculatorExecutor()
                self.qwen_doc = _FakeQwenDoc()
                self.qwen_policy = _FakeQwenPol()
                self.qwen_med = _FakeQwenMed()
                self.qwen_fraud = _FakeQwenFraud()

        fake_orch = _FakeOrch()
        b_res, _ = runner_mod.run_track_b_case(cases_by_id["EVAL-P3-004"], orchestrator=fake_orch)
        self.assertGreater(b_res["provisional_payout"], 0.0)
        bf_res, _ = runner_mod.run_track_b_full_case(cases_by_id["EVAL-P3-004"], orchestrator=fake_orch)
        self.assertIn("fallback_audit", bf_res)
        self.assertIn("PayoutCalculatorExecutor", bf_res["fallback_audit"]["payout_calculation"])
        c_res, _ = runner_mod.run_track_c_case(cases_by_id["EVAL-P3-004"], upstream_raw_res=bf_res)
        self.assertEqual(c_res["provisional_payout"], gt_by_id["EVAL-P3-004"]["expected_payout"])
        self.assertEqual(c_res["workflow_status"], "PENDING_HUMAN_DECISION")
        self.assertIsNone(c_res["final_decision"])
        self.assertTrue(c_res["requires_human_officer_signoff"])

    def test_memory_instrumentation_baselines_and_resume_safety(self) -> None:
        runner_mod = _load_phase3_runner_mod()

        # 1. Process classification avoids double-counting, separates parent/GUI/runner, excludes shells
        gib = 1024**3
        fake_procs = [
            {
                "pid": 100,
                "ppid": 1,
                "name": "Ollama",
                "exe": "/Applications/Ollama.app/Contents/MacOS/Ollama",
                "cmdline": ["/Applications/Ollama.app/Contents/MacOS/Ollama", "--fast-startup"],
                "rss_bytes": int(0.03 * gib),
            },
            {
                "pid": 200,
                "ppid": 100,
                "name": "ollama",
                "exe": "/Applications/Ollama.app/Contents/Resources/ollama",
                "cmdline": ["/Applications/Ollama.app/Contents/Resources/ollama", "serve"],
                "rss_bytes": int(0.02 * gib),
            },
            {
                "pid": 300,
                "ppid": 200,
                "name": "ollama",
                "exe": "/Applications/Ollama.app/Contents/Resources/ollama",
                "cmdline": ["/Applications/Ollama.app/Contents/Resources/ollama", "runner", "--model", "qwen3:8b"],
                "rss_bytes": int(4.80 * gib),
            },
            {
                "pid": 999,
                "ppid": 1,
                "name": "zsh",
                "exe": "/bin/zsh",
                "cmdline": ["zsh", "-c", "echo ollama serve"],
                "rss_bytes": int(0.50 * gib),
            },
        ]
        rss_with_runner = runner_mod._classify_ollama_processes(fake_procs, [{"name": "qwen3:8b"}])
        self.assertTrue(rss_with_runner["runner_rss_identified"])
        self.assertAlmostEqual(rss_with_runner["ollama_gui_rss_gb"], 0.03, places=2)
        self.assertAlmostEqual(rss_with_runner["ollama_parent_rss_gb"], 0.02, places=2)
        self.assertAlmostEqual(rss_with_runner["ollama_runner_rss_gb"], 4.80, places=2)
        self.assertAlmostEqual(rss_with_runner["ollama_total_rss_gb"], 4.85, places=2)
        self.assertNotIn(999, [p["pid"] for p in rss_with_runner["ollama_processes"]])

        # When model is loaded in /api/ps but no runner PID exists, never substitute parent RSS
        rss_no_runner = runner_mod._classify_ollama_processes(fake_procs[:2], [{"name": "qwen3:8b"}])
        self.assertFalse(rss_no_runner["runner_rss_identified"])
        self.assertIsNone(rss_no_runner["ollama_runner_rss_gb"])
        self.assertAlmostEqual(rss_no_runner["ollama_parent_rss_gb"], 0.02, places=2)

        # 2. Hard limits, pre-load 5.0 GB minimum, telemetry completeness, consecutive warn streak, & Baseline B swap growth
        healthy_snap = {
            "ram_available_gb": 5.5,
            "swap_used_gb": 8.0,
            "sys_memory_free_pct": 25,
            "vm_pressure_level": 1,
            "disk_free_gb": 100.0,
            "ollama_total_rss_gb": 4.85,
            "ollama_ps_ok": True,
            "runner_rss_identified": True,
            "telemetry_errors": [],
        }
        self.assertEqual(runner_mod.check_mac_safety_thresholds(healthy_snap, baseline_b_swap_gb=8.0, is_preload=True), [])
        self.assertEqual(runner_mod.check_mac_safety_thresholds({**healthy_snap, "ram_available_gb": 2.1}, baseline_b_swap_gb=8.0), [])

        # Pre-load requires >= 5.00 GB RAM
        low_preload = {**healthy_snap, "ram_available_gb": 4.95}
        self.assertTrue(
            any("5.00 GB" in b for b in runner_mod.check_mac_safety_thresholds(low_preload, baseline_b_swap_gb=None, is_preload=True))
        )
        # Runtime hard stops: < 1.25 GB RAM, > 10.00 GB swap, > 7.00 GB Ollama RSS, > 2.00 GB growth, < 15% free, level >= 4, < 10 GB disk
        self.assertTrue(
            any("1.25 GB" in b for b in runner_mod.check_mac_safety_thresholds({**healthy_snap, "ram_available_gb": 1.24}, baseline_b_swap_gb=8.0))
        )
        self.assertTrue(
            any("runtime_swap_growth=" in b for b in runner_mod.check_mac_safety_thresholds({**healthy_snap, "ram_available_gb": 2.1, "swap_used_gb": 10.05}, baseline_b_swap_gb=8.0))
        )
        self.assertTrue(
            any("10.00 GB" in b for b in runner_mod.check_mac_safety_thresholds({**healthy_snap, "ram_available_gb": 2.1, "swap_used_gb": 10.1}, baseline_b_swap_gb=None))
        )
        # Ollama RSS boundary: 6.50 GB and 7.00 GB permitted; > 7.00 GB triggers stop
        self.assertEqual(
            runner_mod.check_mac_safety_thresholds({**healthy_snap, "ram_available_gb": 2.1, "ollama_total_rss_gb": 6.50}, baseline_b_swap_gb=8.0),
            [],
        )
        self.assertEqual(
            runner_mod.check_mac_safety_thresholds({**healthy_snap, "ram_available_gb": 2.1, "ollama_total_rss_gb": 7.00}, baseline_b_swap_gb=8.0),
            [],
        )
        self.assertTrue(
            any("7.00 GB" in b for b in runner_mod.check_mac_safety_thresholds({**healthy_snap, "ram_available_gb": 2.1, "ollama_total_rss_gb": 7.01}, baseline_b_swap_gb=8.0))
        )
        self.assertTrue(
            any("< 15%" in b for b in runner_mod.check_mac_safety_thresholds({**healthy_snap, "ram_available_gb": 2.1, "sys_memory_free_pct": 14}, baseline_b_swap_gb=8.0))
        )
        self.assertTrue(
            any("vm_pressure_level=4" in b for b in runner_mod.check_mac_safety_thresholds({**healthy_snap, "ram_available_gb": 2.1, "vm_pressure_level": 4}, baseline_b_swap_gb=8.0))
        )
        self.assertTrue(
            any("10.00 GB" in b and "disk_free_gb" in b for b in runner_mod.check_mac_safety_thresholds({**healthy_snap, "ram_available_gb": 2.1, "disk_free_gb": 9.9}, baseline_b_swap_gb=8.0))
        )

        # Failed telemetry must stop cleanly rather than silently continuing
        for bad_telemetry in (
            {**healthy_snap, "telemetry_errors": ["sysctl failed"]},
            {**healthy_snap, "vm_pressure_level": None},
            {**healthy_snap, "sys_memory_free_pct": None},
            {**healthy_snap, "ollama_ps_ok": False},
            {**healthy_snap, "runner_rss_identified": False},
        ):
            t_breaches = runner_mod.check_mac_safety_thresholds(bad_telemetry, baseline_b_swap_gb=8.0)
            self.assertTrue(any("telemetry_failure:" in b for b in t_breaches), f"Expected telemetry_failure in {t_breaches}")

        # Consecutive level-2 pressure + < 1.50 GB RAM check
        warn_snap = {**healthy_snap, "vm_pressure_level": 2, "ram_available_gb": 1.45}
        streak = runner_mod.update_pressure_warn_streak(warn_snap, 0)
        self.assertEqual(streak, 1)
        self.assertEqual(runner_mod.check_mac_safety_thresholds(warn_snap, baseline_b_swap_gb=8.0, pressure_warn_low_ram_streak=streak), [])
        streak = runner_mod.update_pressure_warn_streak(warn_snap, streak)
        self.assertEqual(streak, 2)
        self.assertTrue(
            any(
                "2 consecutive claim checks" in b
                for b in runner_mod.check_mac_safety_thresholds(warn_snap, baseline_b_swap_gb=8.0, pressure_warn_low_ram_streak=streak)
            )
        )
        self.assertEqual(runner_mod.update_pressure_warn_streak({**healthy_snap, "ram_available_gb": 2.0}, streak), 0)

        # 3. Smoke-test and multi-track CLI guards still block cleanly
        g_smoke = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "run_phase3_semantic_eval.py"), "--smoke-test"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(g_smoke.returncode, 0)
        self.assertIn("--execute-llm", g_smoke.stderr)
        g_multi = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "run_phase3_semantic_eval.py"), "--tracks", "B", "C", "--execute-llm"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(g_multi.returncode, 0)

        # 4. Validate real Track B checkpoint invariants if present (read-only),
        #    and test resume behavior strictly via an isolated synthetic fixture.
        cases_doc = json.loads((REPO_ROOT / "reports" / "phase3_semantic_evaluation" / "semantic_test_cases.json").read_text())
        gt_doc = json.loads((REPO_ROOT / "reports" / "phase3_semantic_evaluation" / "ground_truth_calculations.json").read_text())
        cases_2 = cases_doc["cases"][:2]  # C-7781 and CLM-0180
        cases_3 = cases_doc["cases"][:3]  # C-7781, CLM-0180, CLM-0186
        cases_all_ids = {c["case_id"] for c in cases_doc["cases"]}
        gt_by_id = {g["case_id"]: g for g in gt_doc["calculations"]}

        ckpt_path = REPO_ROOT / "reports" / "phase3_semantic_evaluation" / "track_b_checkpoint.jsonl"
        if ckpt_path.exists():
            ckpt_rows = [json.loads(l) for l in ckpt_path.read_text(encoding="utf-8").splitlines() if l.strip()]
            ckpt_ids = [r["case_id"] for r in ckpt_rows]
            self.assertGreaterEqual(len(ckpt_ids), 1)
            self.assertEqual(len(ckpt_ids), len(set(ckpt_ids)))
            self.assertEqual(ckpt_ids.count("C-7781"), 1)
            self.assertTrue(set(ckpt_ids).issubset(cases_all_ids))

        class _FakeCfg:
            model = "qwen3:8b"
            base_url = "http://localhost:11434"
            keep_alive = "15m"
            num_ctx = 6144

            def to_dict(self) -> dict[str, str]:
                return {"model": "qwen3:8b"}

        class _FakeCli:
            def __init__(self) -> None:
                self.config = _FakeCfg()

            def get_call_logs(self) -> list[dict[str, object]]:
                return []

        class _FakeOrchRes:
            client = _FakeCli()

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            synthetic_done = [
                {
                    "case_id": c["case_id"],
                    "index": idx,
                    "metric_record": runner_mod._normalize_to_metric_record(
                        track="B_qwen_planner_deterministic_executors",
                        case_spec=c,
                        gt=gt_by_id[c["case_id"]],
                        raw_res={
                            "claim_id": c["case_id"],
                            "mode": "qwen_planner_deterministic_executors",
                            "planner_valid": True,
                            "workflow_status": "PENDING_HUMAN_DECISION",
                            "final_decision": None,
                            "recommended_action": "RECOMMEND_APPROVAL",
                            "provisional_payout": float(gt_by_id[c["case_id"]]["expected_payout"]),
                            "issue_categories": [],
                            "deduction_explanations": [],
                            "validation_failures": [],
                            "supporting_evidence": {"ok": True},
                            "task_outputs": {},
                        },
                        latency_ms=10.0,
                    ),
                    "raw_result": {"claim_id": c["case_id"], "mode": "qwen_planner_deterministic_executors"},
                    "stop_condition_violations": [],
                }
                for idx, c in enumerate(cases_2, 1)
            ]
            (tmp_dir / "track_b_checkpoint.jsonl").write_text(
                "\n".join(json.dumps(r) for r in synthetic_done) + "\n",
                encoding="utf-8",
            )
            seen_calls: list[str] = []

            def _fake_exec(case_spec: dict[str, Any], **_: object) -> tuple[dict[str, Any], float]:
                seen_calls.append(case_spec["case_id"])
                return (
                    {
                        "claim_id": case_spec["case_id"],
                        "mode": "qwen_planner_deterministic_executors",
                        "planner_valid": True,
                        "workflow_status": "PENDING_HUMAN_DECISION",
                        "final_decision": None,
                        "recommended_action": "RECOMMEND_APPROVAL",
                        "provisional_payout": float(gt_by_id[case_spec["case_id"]]["expected_payout"]),
                        "issue_categories": [],
                        "deduction_explanations": [],
                        "validation_failures": [],
                        "supporting_evidence": {"ok": True},
                        "task_outputs": {},
                    },
                    10.0,
                )

            with (
                mock.patch.object(runner_mod, "PHASE3_DIR", tmp_dir),
                mock.patch.object(runner_mod, "_build_monitored_orchestrator", return_value=(_FakeOrchRes(), None)),
                mock.patch.object(runner_mod, "capture_mac_memory_snapshot", return_value={**healthy_snap, "ram_total_gb": 16.0, "ram_used_pct": 65.0, "swap_total_gb": 10.0, "swap_free_gb": 2.0, "ollama_parent_rss_gb": 0.02, "ollama_gui_rss_gb": 0.03, "ollama_runner_rss_gb": 4.8}),
                mock.patch.object(runner_mod, "load_qwen_for_baseline_b", return_value={"ok": True, "load_wall_ms": 1.0}),
                mock.patch.object(runner_mod, "_run_orchestrated_track_case", side_effect=_fake_exec),
                mock.patch("suraksha_claim_processor.glm_ocr_adapter.unload_ollama_model", return_value={"ok": True}) as m_unload,
            ):
                runner_mod.run_monitored_llm_track(
                    slug="b",
                    track_name="B_qwen_planner_deterministic_executors",
                    description="test",
                    mode="qwen_planner_deterministic_executors",
                    cases=cases_3,
                    gt_by_id=gt_by_id,
                    resume=True,
                )
            self.assertEqual(seen_calls, [cases_3[2]["case_id"]])
            self.assertTrue(m_unload.called)
            resumed_rows = [json.loads(l) for l in (tmp_dir / "track_b_checkpoint.jsonl").read_text().splitlines() if l.strip()]
            resumed_ids = [r["case_id"] for r in resumed_rows]
            self.assertEqual(resumed_ids, [c["case_id"] for c in cases_3])
            self.assertEqual(len(resumed_ids), len(set(resumed_ids)))

        # 5. Pre-load < 5.0 GB blocks loading Qwen; consecutive pressure-2 & runtime exceptions still unload Qwen
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            preload_low = {**healthy_snap, "ram_available_gb": 4.2}
            with (
                mock.patch.object(runner_mod, "PHASE3_DIR", tmp_dir),
                mock.patch.object(runner_mod, "_build_monitored_orchestrator", return_value=(_FakeOrchRes(), None)),
                mock.patch.object(runner_mod, "capture_mac_memory_snapshot", return_value=preload_low),
                mock.patch.object(runner_mod, "load_qwen_for_baseline_b") as m_load,
                mock.patch("suraksha_claim_processor.glm_ocr_adapter.unload_ollama_model", return_value={"ok": True}) as m_unload,
            ):
                blocked = runner_mod.run_monitored_llm_track(
                    slug="b_blocked",
                    track_name="B_qwen_planner_deterministic_executors",
                    description="preload stop test",
                    mode="qwen_planner_deterministic_executors",
                    cases=cases_2,
                    gt_by_id=gt_by_id,
                    resume=False,
                )
            self.assertFalse(m_load.called)
            self.assertFalse(m_unload.called)
            self.assertIn("5.00 GB", blocked["stop_reason"])

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            warn_after = {**healthy_snap, "vm_pressure_level": 2, "ram_available_gb": 1.40}
            snaps = [healthy_snap, healthy_snap, healthy_snap, warn_after, warn_after, healthy_snap]
            seen_warn: list[str] = []

            def _exec_ok(case_spec: dict[str, Any], **_: object) -> tuple[dict[str, Any], float]:
                seen_warn.append(case_spec["case_id"])
                return (
                    {
                        "claim_id": case_spec["case_id"],
                        "mode": "qwen_planner_deterministic_executors",
                        "planner_valid": True,
                        "workflow_status": "PENDING_HUMAN_DECISION",
                        "final_decision": None,
                        "recommended_action": "RECOMMEND_APPROVAL",
                        "provisional_payout": float(gt_by_id[case_spec["case_id"]]["expected_payout"]),
                        "issue_categories": [],
                        "deduction_explanations": [],
                        "validation_failures": [],
                        "supporting_evidence": {"ok": True},
                        "task_outputs": {},
                    },
                    5.0,
                )

            with (
                mock.patch.object(runner_mod, "PHASE3_DIR", tmp_dir),
                mock.patch.object(runner_mod, "_build_monitored_orchestrator", return_value=(_FakeOrchRes(), None)),
                mock.patch.object(runner_mod, "capture_mac_memory_snapshot", side_effect=snaps),
                mock.patch.object(runner_mod, "load_qwen_for_baseline_b", return_value={"ok": True, "load_wall_ms": 1.0}),
                mock.patch.object(runner_mod, "_run_orchestrated_track_case", side_effect=_exec_ok),
                mock.patch("suraksha_claim_processor.glm_ocr_adapter.unload_ollama_model", return_value={"ok": True}) as m_unload,
            ):
                stopped = runner_mod.run_monitored_llm_track(
                    slug="b_streak",
                    track_name="B_qwen_planner_deterministic_executors",
                    description="streak stop test",
                    mode="qwen_planner_deterministic_executors",
                    cases=cases_3,
                    gt_by_id=gt_by_id,
                    resume=False,
                )
            self.assertEqual(seen_warn, ["C-7781"])
            self.assertTrue(m_unload.called)
            self.assertIn("2 consecutive claim checks", stopped["stop_reason"])

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            with (
                mock.patch.object(runner_mod, "PHASE3_DIR", tmp_dir),
                mock.patch.object(runner_mod, "_build_monitored_orchestrator", return_value=(_FakeOrchRes(), None)),
                mock.patch.object(runner_mod, "capture_mac_memory_snapshot", return_value=healthy_snap),
                mock.patch.object(runner_mod, "load_qwen_for_baseline_b", return_value={"ok": True, "load_wall_ms": 1.0}),
                mock.patch.object(runner_mod, "_run_orchestrated_track_case", side_effect=RuntimeError("simulated_crash")),
                mock.patch("suraksha_claim_processor.glm_ocr_adapter.unload_ollama_model", return_value={"ok": True}) as m_unload,
            ):
                crashed = runner_mod.run_monitored_llm_track(
                    slug="b_crash",
                    track_name="B_qwen_planner_deterministic_executors",
                    description="exception unload test",
                    mode="qwen_planner_deterministic_executors",
                    cases=cases_2,
                    gt_by_id=gt_by_id,
                    resume=False,
                )
            self.assertTrue(m_unload.called)
            self.assertIn("simulated_crash", crashed["stop_reason"])

        # Real capture_mac_memory_snapshot records telemetry_errors cleanly when sysctl / /api/ps fail
        with (
            mock.patch.object(runner_mod, "_query_ollama_ps_status", return_value=([], "ollama_ps_failed: connection refused")),
            mock.patch.object(subprocess, "check_output", side_effect=OSError("sysctl unavailable")),
        ):
            failed_snap = runner_mod.capture_mac_memory_snapshot()
        self.assertFalse(failed_snap["ollama_ps_ok"])
        self.assertTrue(any("ollama_ps_failed" in e for e in failed_snap["telemetry_errors"]))
        failed_breaches = runner_mod.check_mac_safety_thresholds(failed_snap, baseline_b_swap_gb=8.0)
        self.assertTrue(any("telemetry_failure:" in b for b in failed_breaches))

    def test_b_full_sequential_execution_parity_and_track_b_preserved(self) -> None:
        runner_mod = _load_phase3_runner_mod()
        cases_doc = json.loads((REPO_ROOT / "reports" / "phase3_semantic_evaluation" / "semantic_test_cases.json").read_text())
        cases_by_id = {c["case_id"]: c for c in cases_doc["cases"]}

        from suraksha_claim_processor.document_executor import DocumentExtractionExecutor
        from suraksha_claim_processor.executors import (
            FraudScoreExecutor,
            MedicalCodeCheckExecutor,
            PayoutCalculatorExecutor,
            PolicyCheckExecutor,
        )
        from suraksha_claim_processor.planner import Planner
        import suraksha_claim_processor.orchestrator as orch_mod

        lock = threading.Lock()

        def _make_structured_orch(sleep_s: float = 0.0) -> Any:
            class _FakePlanner:
                def create_plan(self, cid: str, **_: object) -> dict[str, object]:
                    return {"ok": True, "plan": Planner().create_plan(cid)}

            class _FakeQwenDoc:
                def execute(self, *_: object, **__: object) -> dict[str, object]:
                    return {"ok": True, "hallucinations_detected": []}

            class _TrackedAgents:
                def __init__(self) -> None:
                    self.active = 0
                    self.max_active = 0
                    self.call_order: list[str] = []

                def track(self, label: str, payload: dict[str, object]) -> dict[str, object]:
                    with lock:
                        self.call_order.append(label)
                        self.active += 1
                        self.max_active = max(self.max_active, self.active)
                    try:
                        if sleep_s > 0:
                            time.sleep(sleep_s)
                        return payload
                    finally:
                        with lock:
                            self.active -= 1

            tracker = _TrackedAgents()

            class _Pol:
                def execute(self, *_: object, **__: object) -> dict[str, object]:
                    return tracker.track(
                        "policy",
                        {
                            "ok": True,
                            "status": "success",
                            "valid": True,
                            "policy_status": "active",
                            "sum_insured": 500000.0,
                            "room_rent_limit": 5000.0,
                            "co_payment_pct": 10.0,
                            "consumables_covered": False,
                            "issue_categories": [],
                            "conflicts_detected": [],
                            "hallucinations_detected": [],
                            "reasons": [],
                        },
                    )

            class _Med:
                def execute(self, *_: object, **__: object) -> dict[str, object]:
                    return tracker.track(
                        "medical",
                        {"ok": True, "status": "success", "valid": True, "hallucinations_detected": [], "issue_categories": [], "reasons": []},
                    )

            class _Fraud:
                def execute(self, *_: object, **__: object) -> dict[str, object]:
                    return tracker.track(
                        "fraud",
                        {"ok": True, "status": "success", "fraud_risk_level": "low", "indicators": [], "issue_categories": []},
                    )

            class _Orch:
                def __init__(self) -> None:
                    self.qwen_planner = _FakePlanner()
                    self.det_doc = DocumentExtractionExecutor()
                    self.det_policy = PolicyCheckExecutor()
                    self.det_med = MedicalCodeCheckExecutor()
                    self.det_fraud = FraudScoreExecutor()
                    self.det_payout = PayoutCalculatorExecutor()
                    self.qwen_doc = _FakeQwenDoc()
                    self.qwen_policy = _Pol()
                    self.qwen_med = _Med()
                    self.qwen_fraud = _Fraud()
                    self.tracker = tracker

            return _Orch()

        # 1. Structured case: B-full runs Policy -> Medical -> Fraud with max concurrency 1
        #    and matches parallel ThreadPoolExecutor(max_workers=3) outputs identically.
        seq_orch = _make_structured_orch(sleep_s=0.02)
        seq_res, _ = runner_mod.run_track_b_full_case(cases_by_id["EVAL-P3-004"], orchestrator=seq_orch)
        self.assertEqual(seq_orch.tracker.max_active, 1)
        self.assertEqual(seq_orch.tracker.call_order, ["policy", "medical", "fraud"])
        self.assertIn("sequential_1_worker", seq_res["fallback_audit"]["parallel_agent_scheduling"])

        # Reference parallel execution (without max_workers=1) gives identical semantic outputs
        par_orch = _make_structured_orch(sleep_s=0.0)
        from concurrent.futures import ThreadPoolExecutor as RealTPE

        with mock.patch("concurrent.futures.ThreadPoolExecutor", side_effect=lambda *a, **kw: RealTPE(max_workers=3)):
            par_res, _ = runner_mod.run_track_b_full_case(cases_by_id["EVAL-P3-004"], orchestrator=par_orch)
        for key in ("recommended_action", "provisional_payout", "workflow_status", "issue_categories", "deduction_explanations", "validation_failures"):
            self.assertEqual(seq_res[key], par_res[key])
        for tid in ("TASK-001", "TASK-002", "TASK-003", "TASK-004", "TASK-005"):
            self.assertEqual(seq_res["task_outputs"][tid], par_res["task_outputs"][tid])

        # 2. PDF-backed case: B-full wraps AgentOrchestrator.process_claim with max_workers=1
        #    while Track B preserves original max_workers=3 and restores orchestrator.ThreadPoolExecutor cleanly.
        orig_tpe = orch_mod.ThreadPoolExecutor
        observed_workers: list[tuple[str, int | None]] = []

        class _RecordingTPE(orig_tpe):
            def __init__(self, max_workers: int | None = None, *args: object, **kwargs: object) -> None:
                observed_workers.append(("init", max_workers))
                super().__init__(max_workers=max_workers, *args, **kwargs)

        class _FakePdfOrch:
            def process_claim(self, cid: str, docs_dir: Path) -> dict[str, object]:
                with orch_mod.ThreadPoolExecutor(max_workers=3) as pool:
                    fut_a = pool.submit(lambda: "ok_pol")
                    fut_b = pool.submit(lambda: "ok_med")
                    fut_c = pool.submit(lambda: "ok_frd")
                    vals = [fut_a.result(), fut_b.result(), fut_c.result()]
                return {
                    "claim_id": cid,
                    "workflow_status": "PENDING_HUMAN_DECISION",
                    "final_decision": None,
                    "recommended_action": "RECOMMEND_APPROVAL_WITH_DEDUCTIONS",
                    "provisional_payout": 63000.0,
                    "issue_categories": [],
                    "deduction_explanations": vals,
                    "validation_failures": [],
                    "supporting_evidence": {},
                    "task_outputs": {},
                }

        with mock.patch.object(orch_mod, "ThreadPoolExecutor", _RecordingTPE):
            bf_pdf, _ = runner_mod.run_track_b_full_case(cases_by_id["C-7781"], orchestrator=_FakePdfOrch())
            tb_pdf, _ = runner_mod.run_track_b_case(cases_by_id["C-7781"], orchestrator=_FakePdfOrch())
            self.assertIs(orch_mod.ThreadPoolExecutor, _RecordingTPE)

        self.assertIs(orch_mod.ThreadPoolExecutor, orig_tpe)
        self.assertEqual(observed_workers, [("init", 1), ("init", 3)])
        self.assertEqual(bf_pdf["provisional_payout"], tb_pdf["provisional_payout"])
        self.assertEqual(bf_pdf["deduction_explanations"], tb_pdf["deduction_explanations"])
        self.assertIn("sequential_1_worker", bf_pdf["fallback_audit"]["parallel_agent_scheduling"])

    def test_counterfactual_c_from_track_b_replay_and_crash_preservation(self) -> None:
        import hashlib

        runner_mod = _load_phase3_runner_mod()
        cases_by_id, gt_by_id, _, _ = _load_cases_and_gt()

        subset_ids = ["C-7781", "CLM-0181", "EVAL-P3-004", "EVAL-P3-009", "EVAL-P3-038", "EVAL-P3-039"]
        subset_cases = [cases_by_id[cid] for cid in subset_ids]
        subset_gts = [gt_by_id[cid] for cid in subset_ids]

        def _make_row(
            cid: str,
            *,
            rec_action: str,
            payout: float,
            workflow_status: str = "PENDING_HUMAN_DECISION",
            unprocessable: bool = False,
            error_msg: str | None = None,
            task_outputs: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            raw_res = {
                "claim_id": cid,
                "mode": "qwen_planner_deterministic_executors",
                "planner_valid": True,
                "planner_error": None,
                "workflow_status": workflow_status,
                "final_decision": None,
                "recommended_action": rec_action,
                "provisional_payout": payout,
                "task_outputs": task_outputs if task_outputs is not None else {},
                "unprocessable_or_error": unprocessable,
                "error_message": error_msg,
            }
            mrec = runner_mod._normalize_to_metric_record(
                track="B_qwen_planner_deterministic_executors",
                case_spec=cases_by_id[cid],
                gt=gt_by_id[cid],
                raw_res={**raw_res, "missing_documents": list(cases_by_id[cid].get("missing_documents") or [])},
                latency_ms=100.0,
            )
            return {
                "case_id": cid,
                "index": 1,
                "metric_record": mrec,
                "raw_result": raw_res,
                "stop_condition_violations": [],
            }

        # Synthetic Track B rows mirroring the real 6 outcomes (omitting top-level missing_documents in raw_result)
        ckpt_rows = [
            _make_row(
                "C-7781",
                rec_action="RECOMMEND_APPROVAL_WITH_DEDUCTIONS",
                payout=63000.0,
                task_outputs={
                    "TASK-005": {
                        "room_rent_excess_deduction": 12000.0,
                        "proportionate_deduction": 15000.0,
                        "excluded_consumables_deduction": 6000.0,
                        "co_payment_deduction": 7000.0,
                        "sum_insured_cap_deduction": 0.0,
                        "other_exclusions_deduction": 0.0,
                        "deduction_explanations": ["Room rent excess 12000", "Proportionate 15000", "Consumables 6000", "Copay 7000"],
                    }
                },
            ),
            _make_row(
                "CLM-0181",
                rec_action="RECOMMEND_REQUEST_DOCUMENTS",
                payout=0.0,
                task_outputs={"TASK-001": {"status": "failed", "missing_documents": ["hospital_bill"]}},
            ),
            _make_row("EVAL-P3-004", rec_action="RECOMMEND_APPROVAL_WITH_DEDUCTIONS", payout=42400.0),
            _make_row("EVAL-P3-009", rec_action="RECOMMEND_REJECTION", payout=0.0),
            _make_row(
                "EVAL-P3-038",
                rec_action="UNPROCESSABLE_ERROR",
                payout=0.0,
                workflow_status="RUNTIME_ERROR",
                unprocessable=True,
                error_msg="ValueError: could not convert string to float: 'ambiguous'",
            ),
            _make_row(
                "EVAL-P3-039",
                rec_action="UNPROCESSABLE_ERROR",
                payout=0.0,
                workflow_status="RUNTIME_ERROR",
                unprocessable=True,
                error_msg="ValueError: could not convert string to float: 'ambiguous'",
            ),
        ]

        protected_paths = [
            PHASE3_DIR / "semantic_test_cases.json",
            PHASE3_DIR / "ground_truth_calculations.json",
            PHASE3_DIR / "per_case_results.json",
            PHASE3_DIR / "evaluation_metrics.json",
            PHASE3_DIR / "track_b_metrics.json",
        ]
        if (PHASE3_DIR / "track_b_checkpoint.jsonl").exists():
            protected_paths.append(PHASE3_DIR / "track_b_checkpoint.jsonl")
        hashes_before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in protected_paths}

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            cases_p = tmp_dir / "cases.json"
            gt_p = tmp_dir / "gt.json"
            ckpt_p = tmp_dir / "track_b_checkpoint.jsonl"
            out_metrics_p = tmp_dir / "track_c_counterfactual_metrics.json"
            out_results_p = tmp_dir / "track_c_counterfactual_results.json"

            cases_p.write_text(json.dumps({"cases": subset_cases}), encoding="utf-8")
            gt_p.write_text(json.dumps({"calculations": subset_gts}), encoding="utf-8")
            ckpt_p.write_text("\n".join(json.dumps(r) for r in ckpt_rows) + "\n", encoding="utf-8")

            with (
                mock.patch.object(runner_mod, "run_track_b_case", side_effect=AssertionError("LLM Track B must not run")),
                mock.patch("suraksha_claim_processor.glm_ocr_adapter.GlmOcrAdapter", side_effect=AssertionError("OCR must not run")),
                mock.patch("suraksha_claim_processor.llm_client.OllamaClient", side_effect=AssertionError("Ollama must not run")),
            ):
                cf = runner_mod.run_counterfactual_c_from_track_b(
                    cases_path=cases_p,
                    gt_path=gt_p,
                    ckpt_path=ckpt_p,
                    metrics_output_path=out_metrics_p,
                    results_output_path=out_results_p,
                )

            self.assertEqual(cf["llm_calls_executed"], 0)
            self.assertFalse(cf["ocr_reexecuted"])
            self.assertTrue(out_metrics_p.exists())
            self.assertTrue(out_results_p.exists())

            by_cid = {x["case_id"]: x for x in cf["per_case_before_after"]}
            # C-7781 unchanged at 63,000
            self.assertEqual(by_cid["C-7781"]["transition_status"], "unchanged_passing")
            self.assertEqual(by_cid["C-7781"]["track_c_counterfactual"]["provisional_payout"], 63000.0)
            self.assertEqual(by_cid["C-7781"]["track_c_counterfactual"]["validator_overrides"], [])
            # CLM-0181 preserves reconstructed missing_documents without spurious override
            self.assertEqual(by_cid["CLM-0181"]["transition_status"], "unchanged_passing")
            self.assertEqual(by_cid["CLM-0181"]["track_c_counterfactual"]["recommended_action"], "RECOMMEND_REQUEST_DOCUMENTS")
            self.assertEqual(by_cid["CLM-0181"]["track_c_counterfactual"]["validator_overrides"], [])
            # EVAL-P3-004 corrected from 42,400 -> 50,400
            self.assertEqual(by_cid["EVAL-P3-004"]["transition_status"], "failure_corrected")
            self.assertEqual(by_cid["EVAL-P3-004"]["track_b"]["provisional_payout"], 42400.0)
            self.assertEqual(by_cid["EVAL-P3-004"]["track_c_counterfactual"]["provisional_payout"], 50400.0)
            self.assertTrue(by_cid["EVAL-P3-004"]["track_c_counterfactual"]["is_correct"])
            # EVAL-P3-009 corrected from REJECTED -> ESCALATE_HUMAN_REVIEW
            self.assertEqual(by_cid["EVAL-P3-009"]["transition_status"], "failure_corrected")
            self.assertEqual(by_cid["EVAL-P3-009"]["track_b"]["predicted_outcome"], "REJECTED")
            self.assertEqual(by_cid["EVAL-P3-009"]["track_c_counterfactual"]["predicted_outcome"], "ESCALATE_HUMAN_REVIEW")
            self.assertTrue(by_cid["EVAL-P3-009"]["track_c_counterfactual"]["is_correct"])

            # EVAL-P3-038 & EVAL-P3-039: crash flags preserved, rescued via escalation, NOT counted as clean corrections
            for crash_id in ("EVAL-P3-038", "EVAL-P3-039"):
                c_row = by_cid[crash_id]["track_c_counterfactual"]
                self.assertEqual(by_cid[crash_id]["transition_status"], "upstream_crash_rescued_by_escalation")
                self.assertTrue(c_row["upstream_unprocessable_or_error"])
                self.assertTrue(c_row["unprocessable_or_error"])
                self.assertEqual(c_row["upstream_error_message"], "ValueError: could not convert string to float: 'ambiguous'")
                self.assertTrue(c_row["rescued_by_escalation"])
                self.assertEqual(c_row["recommended_action"], "RECOMMEND_ESCALATION")
                self.assertEqual(c_row["workflow_status"], "PENDING_HUMAN_DECISION")
                self.assertIsNone(c_row["final_decision"])
                self.assertTrue(c_row["requires_human_officer_signoff"])
                self.assertFalse(c_row["is_correct"])
                self.assertEqual(c_row["error_category"], "executor_error")

            tb = cf["transition_breakdown"]
            self.assertEqual(tb["failures_detected"]["count"], 4)
            self.assertEqual(tb["failures_corrected"]["count"], 2)
            self.assertEqual(tb["failures_corrected"]["case_ids"], ["EVAL-P3-004", "EVAL-P3-009"])
            self.assertEqual(tb["upstream_runtime_crashes_rescued_by_escalation"]["count"], 2)
            self.assertEqual(tb["upstream_runtime_crashes_rescued_by_escalation"]["case_ids"], ["EVAL-P3-038", "EVAL-P3-039"])
            self.assertEqual(tb["failures_remaining_after_validation"]["count"], 2)
            self.assertEqual(tb["cases_unchanged_by_validation"]["count"], 2)

            self.assertEqual(cf["counterfactual_track_c_metrics"]["unprocessable_or_error_rate"]["numerator"], 2)
            self.assertEqual(cf["side_by_side_comparison"]["counterfactual_track_c"]["clean_end_to_end_accuracy"]["numerator"], 4)
            self.assertIn("evaluate_case_oracle(case_spec)", cf["critical_disclosures"]["oracle_circularity_disclosure"])

            # Validate semantic justification condition on crash: missing-doc crash preserves HOLD_MISSING_DOCUMENTS
            crash_hold = validate_and_enforce_semantics(
                cases_by_id["CLM-0181"],
                {
                    "workflow_status": "RUNTIME_ERROR",
                    "recommended_action": "UNPROCESSABLE_ERROR",
                    "provisional_payout": 0.0,
                    "unprocessable_or_error": True,
                    "error_message": "Simulated crash",
                },
            )
            self.assertTrue(crash_hold["upstream_unprocessable_or_error"])
            self.assertEqual(crash_hold["predicted_outcome"], "HOLD_MISSING_DOCUMENTS")
            self.assertFalse(crash_hold["rescued_by_escalation"])

            # Checkpoint integrity rejection tests: duplicate, missing, unexpected, malformed JSON, incomplete row
            dup_p = tmp_dir / "dup.jsonl"
            dup_p.write_text("\n".join(json.dumps(r) for r in (ckpt_rows + [ckpt_rows[0]])), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                runner_mod.load_and_validate_track_b_checkpoint(ckpt_path=dup_p, cases=subset_cases)

            miss_p = tmp_dir / "miss.jsonl"
            miss_p.write_text("\n".join(json.dumps(r) for r in ckpt_rows[:-1]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Missing"):
                runner_mod.load_and_validate_track_b_checkpoint(ckpt_path=miss_p, cases=subset_cases)

            unexp_row = _make_row("C-7781", rec_action="RECOMMEND_APPROVAL", payout=0.0)
            unexp_row["case_id"] = "EVAL-P3-999"
            unexp_row["metric_record"]["case_id"] = "EVAL-P3-999"
            unexp_row["raw_result"]["claim_id"] = "EVAL-P3-999"
            unexp_p = tmp_dir / "unexp.jsonl"
            unexp_p.write_text("\n".join(json.dumps(r) for r in (ckpt_rows[:-1] + [unexp_row])), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unexpected"):
                runner_mod.load_and_validate_track_b_checkpoint(ckpt_path=unexp_p, cases=subset_cases)

            bad_json_p = tmp_dir / "badjson.jsonl"
            bad_json_p.write_text("{not valid json\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Malformed JSON"):
                runner_mod.load_and_validate_track_b_checkpoint(ckpt_path=bad_json_p, cases=subset_cases)

            inc_row = copy.deepcopy(ckpt_rows[0])
            del inc_row["raw_result"]["task_outputs"]
            inc_p = tmp_dir / "inc.jsonl"
            inc_p.write_text("\n".join(json.dumps(r) for r in ([inc_row] + ckpt_rows[1:])), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Incomplete raw_result"):
                runner_mod.load_and_validate_track_b_checkpoint(ckpt_path=inc_p, cases=subset_cases)

        # CLI guard forbids combining --counterfactual-c-from-track-b with --execute-llm
        bad_cli = subprocess.run(
            [sys.executable, str(REPO_ROOT / "scripts" / "run_phase3_semantic_eval.py"), "--counterfactual-c-from-track-b", "--execute-llm"],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(bad_cli.returncode, 0)

        hashes_after = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in protected_paths}
        self.assertEqual(hashes_before, hashes_after)

    def test_bounded_max_cases_batches_unload_and_safeguards_preserved(self) -> None:
        runner_mod = _load_phase3_runner_mod()

        # All Mac hardware safeguard constants must remain unchanged.
        self.assertEqual(runner_mod.MAC_PRELOAD_MIN_RAM_GB, 5.00)
        self.assertEqual(runner_mod.MAC_RUNTIME_MIN_RAM_GB, 1.25)
        self.assertEqual(runner_mod.MAC_MAX_SWAP_USED_GB, 10.00)
        self.assertEqual(runner_mod.MAC_MAX_OLLAMA_TOTAL_RSS_GB, 7.00)
        self.assertEqual(runner_mod.MAC_MIN_SYS_MEMORY_FREE_PCT, 15)
        self.assertEqual(runner_mod.MAC_CRITICAL_VM_PRESSURE_LEVEL, 4)
        self.assertEqual(runner_mod.MAC_MAX_RUNTIME_SWAP_GROWTH_GB, 2.00)
        self.assertEqual(runner_mod.MAC_MIN_DISK_FREE_GB, 10.00)

        cases_doc = json.loads((REPO_ROOT / "reports" / "phase3_semantic_evaluation" / "semantic_test_cases.json").read_text())
        gt_doc = json.loads((REPO_ROOT / "reports" / "phase3_semantic_evaluation" / "ground_truth_calculations.json").read_text())
        cases_3 = cases_doc["cases"][:3]
        gt_by_id = {g["case_id"]: g for g in gt_doc["calculations"]}

        class _FakeCfg:
            model = "qwen3:8b"
            base_url = "http://localhost:11434"
            keep_alive = "15m"
            num_ctx = 6144

            def to_dict(self) -> dict[str, str]:
                return {"model": "qwen3:8b"}

        class _FakeCli:
            def __init__(self) -> None:
                self.config = _FakeCfg()

            def get_call_logs(self) -> list[dict[str, object]]:
                return []

        class _FakeOrch:
            client = _FakeCli()

        healthy_snap = {
            "ram_total_gb": 16.0,
            "ram_available_gb": 6.2,
            "ram_used_pct": 61.2,
            "swap_total_gb": 3.0,
            "swap_used_gb": 2.0,
            "swap_free_gb": 1.0,
            "sys_memory_free_pct": 75,
            "vm_pressure_level": 1,
            "disk_free_gb": 120.0,
            "ollama_parent_rss_gb": 0.02,
            "ollama_gui_rss_gb": 0.02,
            "ollama_runner_rss_gb": 5.80,
            "ollama_total_rss_gb": 5.84,
            "ollama_ps_ok": True,
            "runner_rss_identified": True,
            "telemetry_errors": [],
        }

        seen_calls: list[str] = []

        def _fake_exec(case_spec: dict[str, Any], **_: object) -> tuple[dict[str, Any], float]:
            seen_calls.append(case_spec["case_id"])
            return (
                {
                    "claim_id": case_spec["case_id"],
                    "mode": "qwen_full_agent_pipeline",
                    "planner_valid": True,
                    "workflow_status": "PENDING_HUMAN_DECISION",
                    "final_decision": None,
                    "recommended_action": "RECOMMEND_APPROVAL",
                    "provisional_payout": float(gt_by_id[case_spec["case_id"]]["expected_payout"]),
                    "issue_categories": [],
                    "deduction_explanations": [],
                    "validation_failures": [],
                    "supporting_evidence": {"ok": True},
                    "task_outputs": {},
                    "token_usage_summary": {"call_count": 5, "prompt_tokens_total": 1000, "eval_tokens_total": 200},
                },
                120.0,
            )

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_dir = Path(tmpdir)
            events: list[str] = []
            orig_fsync = runner_mod.os.fsync

            def _track_fsync(fd: int) -> None:
                events.append("fsync")
                orig_fsync(fd)

            def _track_unload(*args: object, **kwargs: object) -> dict[str, object]:
                events.append("unload")
                return {"ok": True, "model": "qwen3:8b"}

            # Batch 1: --max-cases 1 executes case 0, fsyncs before unloading, and sets Batch limit stop_reason.
            with (
                mock.patch.object(runner_mod, "PHASE3_DIR", tmp_dir),
                mock.patch.object(runner_mod, "_build_monitored_orchestrator", return_value=(_FakeOrch(), None)),
                mock.patch.object(runner_mod, "capture_mac_memory_snapshot", return_value=healthy_snap),
                mock.patch.object(runner_mod, "load_qwen_for_baseline_b", return_value={"ok": True, "load_wall_ms": 1.0}),
                mock.patch.object(runner_mod, "_run_orchestrated_track_case", side_effect=_fake_exec),
                mock.patch.object(runner_mod.os, "fsync", side_effect=_track_fsync),
                mock.patch("suraksha_claim_processor.glm_ocr_adapter.unload_ollama_model", side_effect=_track_unload),
            ):
                b1 = runner_mod.run_monitored_llm_track(
                    slug="b_full",
                    track_name="B_full_qwen_agent_pipeline",
                    description="batch 1",
                    mode="qwen_full_agent_pipeline",
                    cases=cases_3,
                    gt_by_id=gt_by_id,
                    resume=True,
                    max_cases=1,
                )
            self.assertEqual(seen_calls, [cases_3[0]["case_id"]])
            self.assertEqual(events, ["fsync", "fsync", "unload"])
            self.assertFalse(b1["complete"])
            self.assertIn("Batch limit reached", b1["stop_reason"])
            self.assertEqual(b1["batch_summary"]["executed_case_ids"], [cases_3[0]["case_id"]])
            self.assertEqual(b1["batch_summary"]["next_case_id"], cases_3[1]["case_id"])
            self.assertEqual(b1["batch_summary"]["remaining_cases_count"], 2)

            # Batch 2: Pre-claim > 7.00 GB RSS stops before executing case 1, unloads, and keeps checkpoint intact.
            over_rss = {**healthy_snap, "ollama_runner_rss_gb": 7.10, "ollama_total_rss_gb": 7.14}
            snaps_breach = [healthy_snap, healthy_snap, over_rss, healthy_snap]
            with (
                mock.patch.object(runner_mod, "PHASE3_DIR", tmp_dir),
                mock.patch.object(runner_mod, "_build_monitored_orchestrator", return_value=(_FakeOrch(), None)),
                mock.patch.object(runner_mod, "capture_mac_memory_snapshot", side_effect=snaps_breach),
                mock.patch.object(runner_mod, "load_qwen_for_baseline_b", return_value={"ok": True, "load_wall_ms": 1.0}),
                mock.patch.object(runner_mod, "_run_orchestrated_track_case", side_effect=_fake_exec),
                mock.patch("suraksha_claim_processor.glm_ocr_adapter.unload_ollama_model", return_value={"ok": True}) as m_unload,
            ):
                b2 = runner_mod.run_monitored_llm_track(
                    slug="b_full",
                    track_name="B_full_qwen_agent_pipeline",
                    description="batch 2 hardware stop",
                    mode="qwen_full_agent_pipeline",
                    cases=cases_3,
                    gt_by_id=gt_by_id,
                    resume=True,
                    max_cases=2,
                )
            self.assertTrue(m_unload.called)
            self.assertEqual(seen_calls, [cases_3[0]["case_id"]])
            self.assertIn("7.00 GB", b2["stop_reason"])

            # Batch 3: Retry cleanly finishes remaining 2 cases with max_cases=2 -> complete=True, zero duplicates.
            with (
                mock.patch.object(runner_mod, "PHASE3_DIR", tmp_dir),
                mock.patch.object(runner_mod, "_build_monitored_orchestrator", return_value=(_FakeOrch(), None)),
                mock.patch.object(runner_mod, "capture_mac_memory_snapshot", return_value=healthy_snap),
                mock.patch.object(runner_mod, "load_qwen_for_baseline_b", return_value={"ok": True, "load_wall_ms": 1.0}),
                mock.patch.object(runner_mod, "_run_orchestrated_track_case", side_effect=_fake_exec),
                mock.patch("suraksha_claim_processor.glm_ocr_adapter.unload_ollama_model", return_value={"ok": True}) as m_unload,
            ):
                b3 = runner_mod.run_monitored_llm_track(
                    slug="b_full",
                    track_name="B_full_qwen_agent_pipeline",
                    description="batch 3 completion",
                    mode="qwen_full_agent_pipeline",
                    cases=cases_3,
                    gt_by_id=gt_by_id,
                    resume=True,
                    max_cases=2,
                )
            self.assertTrue(m_unload.called)
            self.assertTrue(b3["complete"])
            self.assertIsNone(b3["stop_reason"])
            self.assertEqual(seen_calls, [c["case_id"] for c in cases_3])
            self.assertIsNone(b3["batch_summary"]["next_case_id"])
            self.assertEqual(b3["batch_summary"]["remaining_cases_count"], 0)
            ckpt_ids = [json.loads(l)["case_id"] for l in (tmp_dir / "track_b_full_checkpoint.jsonl").read_text().splitlines() if l.strip()]
            self.assertEqual(ckpt_ids, [c["case_id"] for c in cases_3])

            # Batch 4: Subsequent invocation skips loading Qwen when all cases are completed.
            with (
                mock.patch.object(runner_mod, "PHASE3_DIR", tmp_dir),
                mock.patch.object(runner_mod, "_build_monitored_orchestrator", return_value=(_FakeOrch(), None)),
                mock.patch.object(runner_mod, "capture_mac_memory_snapshot", return_value=healthy_snap),
                mock.patch.object(runner_mod, "load_qwen_for_baseline_b") as m_load,
            ):
                b4 = runner_mod.run_monitored_llm_track(
                    slug="b_full",
                    track_name="B_full_qwen_agent_pipeline",
                    description="already done",
                    mode="qwen_full_agent_pipeline",
                    cases=cases_3,
                    gt_by_id=gt_by_id,
                    resume=True,
                    max_cases=1,
                )
            self.assertFalse(m_load.called)
            self.assertTrue(b4["complete"])
            self.assertEqual(b4["unload_after_track"]["skipped"], "all_cases_already_completed")

        # Invalid --max-cases CLI options fail loudly.
        for bad_args in (
            ["--tracks", "B-full", "--execute-llm", "--max-cases", "0"],
            ["--tracks", "A", "--max-cases", "2"],
            ["--counterfactual-c-from-track-b", "--max-cases", "2"],
        ):
            res_bad = subprocess.run(
                [sys.executable, str(REPO_ROOT / "scripts" / "run_phase3_semantic_eval.py"), *bad_args],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(res_bad.returncode, 0)


if __name__ == "__main__":
    unittest.main()
