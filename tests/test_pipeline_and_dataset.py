"""Independent payout, human-in-the-loop audit, PDF/OCR ingestion, and Planner-Executor tests."""

import json
import tempfile
import unittest
from pathlib import Path

from suraksha_claim_processor.document_executor import DocumentExtractionExecutor
from suraksha_claim_processor.executors import (
    FraudScoreExecutor,
    MedicalCodeCheckExecutor,
    PayoutCalculatorExecutor,
    PolicyCheckExecutor,
)
from suraksha_claim_processor.financials import calculate_payout
from suraksha_claim_processor.human_review import (
    WORKFLOW_PENDING_HUMAN_DECISION,
    HumanDecision,
    HumanDecisionAuditLog,
    HumanDecisionType,
    IssueCategory,
    RecommendedAction,
)
from suraksha_claim_processor.runner import ClaimPipelineRunner

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestIndependentHandCalculatedPayouts(unittest.TestCase):
    """Verify payout logic against independent hand calculations (not derived from calculate_payout)."""

    def setUp(self) -> None:
        self.policy_exec = PolicyCheckExecutor()
        self.med_exec = MedicalCodeCheckExecutor()
        self.payout_exec = PayoutCalculatorExecutor()

    def test_c7781_assignment_figures_hand_calculated_provisional(self):
        # Hand calculation for C-7781 original assignment figures:
        #   SI=5,00,000; room limit = 1%/day = 5,000/day; stay = 4 days
        #   Room billed: 4 * 8,000 = 32,000 -> allowed 4 * 5,000 = 20,000 (deduction 12,000)
        #   Doctor/nursing: 40,000 * (5,000/8,000) = 25,000 allowed (deduction 15,000)
        #   Medicines: 25,000 allowed; Consumables: 6,000 excluded (deduction 6,000)
        #   Gross total = 1,03,000; Eligible = 70,000; 10% Co-pay = 7,000 -> Provisional = 63,000
        claim_data = {
            "admission_date": "2026-01-12",
            "stay_days": 4,
            "room_rent_per_day": 8000.0,
            "doctor_nursing": 40000.0,
            "medicines": 25000.0,
            "consumables": 6000.0,
            "printed_bill_total": 103000.0,
            "policy_record": {
                "policy_id": "SUR-HLT-2025-7781",
                "policy_status": "active",
                "policy_start_date": "2025-04-01",
                "policy_end_date": "2026-03-31",
                "sum_insured": 500000.0,
                "room_rent_limit": 5000.0,
                "co_payment_pct": 10.0,
                "consumables_covered": False,
                "exclusions": ["IRDAI Non-Medical Consumables"],
            },
        }
        pol = self.policy_exec.execute(claim_data)
        med = self.med_exec.execute(["J18.9"], ["PROC-PULM-118"])
        out = self.payout_exec.execute(claim_data, pol, med)

        self.assertEqual(out["status"], "success")
        self.assertEqual(out["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(out["outcome"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(out["final_decision"])
        self.assertEqual(out["recommended_action"], RecommendedAction.RECOMMEND_APPROVAL_WITH_DEDUCTIONS.value)
        self.assertEqual(out["reconciled_line_items_total"], 103000.0)
        self.assertEqual(out["room_rent_excess_deduction"], 12000.0)
        self.assertEqual(out["proportionate_deduction"], 15000.0)
        self.assertEqual(out["excluded_consumables_deduction"], 6000.0)
        self.assertEqual(out["expected_eligible_amount"], 70000.0)
        self.assertEqual(out["co_payment_deduction"], 7000.0)
        self.assertEqual(out["expected_deductions"], 40000.0)
        self.assertEqual(out["provisional_payout"], 63000.0)
        self.assertEqual(out["expected_payout"], 0.0)
        self.assertIn(IssueCategory.HUMAN_DECISION_PENDING.value, out["issue_categories"])
        self.assertTrue(len(out["deduction_explanations"]) == 4)

    def test_room_rent_limit_exceeded_only(self):
        res = calculate_payout(
            stay_days=3,
            room_rent_per_day=6000.0,
            doctor_nursing=30000.0,
            medicines=10000.0,
            consumables=0.0,
            sum_insured=300000.0,
            room_rent_limit=4000.0,
            co_payment_pct=0.0,
            consumables_covered=True,
            policy_status="active",
        )
        self.assertEqual(res["room_rent_excess_deduction"], 6000.0)
        self.assertEqual(res["proportionate_deduction"], 10000.0)
        self.assertEqual(res["expected_eligible_amount"], 42000.0)
        self.assertEqual(res["expected_payout"], 42000.0)

    def test_co_payment_only(self):
        res = calculate_payout(
            stay_days=2,
            room_rent_per_day=3000.0,
            doctor_nursing=20000.0,
            medicines=8000.0,
            consumables=2000.0,
            sum_insured=500000.0,
            room_rent_limit=5000.0,
            co_payment_pct=15.0,
            consumables_covered=True,
            policy_status="active",
        )
        self.assertEqual(res["expected_eligible_amount"], 36000.0)
        self.assertEqual(res["co_payment_deduction"], 5400.0)
        self.assertEqual(res["expected_payout"], 30600.0)

    def test_excluded_consumables_only(self):
        res = calculate_payout(
            stay_days=3,
            room_rent_per_day=3500.0,
            doctor_nursing=24500.0,
            medicines=9000.0,
            consumables=6000.0,
            sum_insured=500000.0,
            room_rent_limit=5000.0,
            co_payment_pct=0.0,
            consumables_covered=False,
            policy_status="active",
        )
        self.assertEqual(res["excluded_consumables_deduction"], 6000.0)
        self.assertEqual(res["expected_eligible_amount"], 44000.0)
        self.assertEqual(res["expected_payout"], 44000.0)

    def test_missing_policy_information_escalates_without_auto_reject(self):
        claim_data = {
            "stay_days": 3,
            "room_rent_per_day": 4000.0,
            "doctor_nursing": 20000.0,
            "medicines": 8000.0,
            "consumables": 2000.0,
            "printed_bill_total": 42000.0,
            "policy_record": {},
        }
        pol_empty = self.policy_exec.execute(claim_data)
        self.assertFalse(pol_empty["valid"])
        self.assertEqual(pol_empty["policy_status"], "missing")
        self.assertIn(IssueCategory.MISSING_POLICY_INFORMATION.value, pol_empty["issue_categories"])

        med = self.med_exec.execute(["A97.1"], ["PROC-MED-104"])
        out_from_empty = self.payout_exec.execute(claim_data, pol_empty, med)
        self.assertEqual(out_from_empty["status"], "failed")
        self.assertEqual(out_from_empty["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(out_from_empty["outcome"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertNotEqual(out_from_empty["outcome"], "REJECTED")
        self.assertEqual(out_from_empty["recommended_action"], RecommendedAction.RECOMMEND_ESCALATION.value)
        self.assertIn(IssueCategory.MISSING_POLICY_INFORMATION.value, out_from_empty["issue_categories"])
        self.assertIn(IssueCategory.HUMAN_DECISION_PENDING.value, out_from_empty["issue_categories"])
        self.assertEqual(out_from_empty["provisional_payout"], 0.0)

        out_incomplete = self.payout_exec.execute(claim_data, {"valid": True}, med)
        self.assertEqual(out_incomplete["status"], "failed")
        self.assertEqual(out_incomplete["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIn(IssueCategory.MISSING_POLICY_INFORMATION.value, out_incomplete["issue_categories"])

    def test_invalid_bill_totals_escalates_zero_payout(self):
        claim_data = {
            "admission_date": "2026-01-12",
            "stay_days": 3,
            "room_rent_per_day": 4000.0,
            "doctor_nursing": 20000.0,
            "medicines": 8000.0,
            "consumables": 2000.0,
            "printed_bill_total": 55000.0,
            "policy_record": {
                "policy_id": "SUR-HLT-2025-8888",
                "policy_status": "active",
                "policy_start_date": "2025-04-01",
                "policy_end_date": "2026-03-31",
                "sum_insured": 500000.0,
                "room_rent_limit": 5000.0,
                "co_payment_pct": 0.0,
                "consumables_covered": True,
                "exclusions": [],
            },
        }
        pol = self.policy_exec.execute(claim_data)
        med = self.med_exec.execute(["A97.1"], ["PROC-MED-104"])
        out = self.payout_exec.execute(claim_data, pol, med)

        self.assertEqual(out["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(out["recommended_action"], RecommendedAction.RECOMMEND_ESCALATION.value)
        self.assertIn(IssueCategory.BILL_DISCREPANCY.value, out["issue_categories"])
        self.assertIn(IssueCategory.HUMAN_DECISION_PENDING.value, out["issue_categories"])
        self.assertEqual(out["provisional_payout"], 0.0)
        self.assertTrue(any("Invalid bill total" in r for r in out["validation_failures"]))

    def test_zero_and_negative_amounts_rejected(self):
        with self.assertRaises(ValueError):
            calculate_payout(
                stay_days=2,
                room_rent_per_day=0.0,
                doctor_nursing=0.0,
                medicines=0.0,
                consumables=0.0,
                sum_insured=500000.0,
                room_rent_limit=5000.0,
                co_payment_pct=0.0,
                consumables_covered=True,
            )

        with self.assertRaises(ValueError):
            calculate_payout(
                stay_days=2,
                room_rent_per_day=4000.0,
                doctor_nursing=-500.0,
                medicines=1000.0,
                consumables=500.0,
                sum_insured=500000.0,
                room_rent_limit=5000.0,
                co_payment_pct=0.0,
                consumables_covered=True,
            )

        with self.assertRaises(ValueError):
            calculate_payout(
                stay_days=0,
                room_rent_per_day=4000.0,
                doctor_nursing=5000.0,
                medicines=1000.0,
                consumables=500.0,
                sum_insured=500000.0,
                room_rent_limit=5000.0,
                co_payment_pct=0.0,
                consumables_covered=True,
            )

        pol = {
            "valid": True,
            "policy_status": "active",
            "sum_insured": 500000.0,
            "room_rent_limit": 5000.0,
            "co_payment_pct": 0.0,
            "consumables_covered": True,
        }
        med = {"valid": True, "reasons": []}
        zero_out = self.payout_exec.execute(
            {
                "stay_days": 2,
                "room_rent_per_day": 0.0,
                "doctor_nursing": 0.0,
                "medicines": 0.0,
                "consumables": 0.0,
            },
            pol,
            med,
        )
        self.assertEqual(zero_out["status"], "failed")
        self.assertEqual(zero_out["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(zero_out["provisional_payout"], 0.0)

        neg_out = self.payout_exec.execute(
            {
                "stay_days": 2,
                "room_rent_per_day": 4000.0,
                "doctor_nursing": -1000.0,
                "medicines": 2000.0,
                "consumables": 500.0,
            },
            pol,
            med,
        )
        self.assertEqual(neg_out["status"], "failed")
        self.assertEqual(neg_out["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(neg_out["provisional_payout"], 0.0)


class TestHumanInTheLoopEnforcementAndAuditLog(unittest.TestCase):
    """Prove automated stages never reject/confirm fraud and only authorized officers decide."""

    def setUp(self) -> None:
        self.policy_exec = PolicyCheckExecutor()
        self.med_exec = MedicalCodeCheckExecutor()
        self.fraud_exec = FraudScoreExecutor()
        self.payout_exec = PayoutCalculatorExecutor()

    def test_invalid_policy_does_not_automatically_reject(self):
        claim_data = {
            "admission_date": "2026-01-12",
            "stay_days": 3,
            "room_rent_per_day": 3500.0,
            "doctor_nursing": 20000.0,
            "medicines": 8000.0,
            "consumables": 2000.0,
            "printed_bill_total": 40500.0,
            "policy_record": {
                "policy_id": "INV-ERR-9999",
                "policy_status": "invalid",
                "policy_start_date": "2025-04-01",
                "policy_end_date": "2026-03-31",
                "sum_insured": 500000.0,
                "room_rent_limit": 5000.0,
                "co_payment_pct": 0.0,
                "consumables_covered": True,
            },
        }
        pol = self.policy_exec.execute(claim_data)
        med = self.med_exec.execute(["A97.1"], ["PROC-MED-104"])
        out = self.payout_exec.execute(claim_data, pol, med)

        self.assertFalse(pol["valid"])
        self.assertEqual(out["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(out["outcome"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertNotEqual(out["outcome"], "REJECTED")
        self.assertIsNone(out["final_decision"])
        self.assertEqual(out["recommended_action"], RecommendedAction.RECOMMEND_REJECTION.value)
        self.assertIn(IssueCategory.POLICY_VALIDATION_FAILED.value, out["issue_categories"])
        self.assertIn(IssueCategory.HUMAN_DECISION_PENDING.value, out["issue_categories"])
        self.assertEqual(out["provisional_payout"], 0.0)

    def test_expired_policy_does_not_automatically_reject(self):
        claim_data = {
            "admission_date": "2026-01-12",
            "stay_days": 3,
            "room_rent_per_day": 3500.0,
            "doctor_nursing": 20000.0,
            "medicines": 8000.0,
            "consumables": 2000.0,
            "printed_bill_total": 40500.0,
            "policy_record": {
                "policy_id": "SUR-HLT-2024-5001",
                "policy_status": "expired",
                "policy_start_date": "2024-04-01",
                "policy_end_date": "2025-03-31",
                "sum_insured": 500000.0,
                "room_rent_limit": 5000.0,
                "co_payment_pct": 0.0,
                "consumables_covered": True,
            },
        }
        pol = self.policy_exec.execute(claim_data)
        med = self.med_exec.execute(["A97.1"], ["PROC-MED-104"])
        out = self.payout_exec.execute(claim_data, pol, med)

        self.assertFalse(pol["valid"])
        self.assertEqual(out["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(out["outcome"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertNotEqual(out["outcome"], "REJECTED")
        self.assertIsNone(out["final_decision"])
        self.assertEqual(out["recommended_action"], RecommendedAction.RECOMMEND_REJECTION.value)
        self.assertIn(IssueCategory.POLICY_EXPIRED.value, out["issue_categories"])
        self.assertIn(IssueCategory.POLICY_VALIDATION_FAILED.value, out["issue_categories"])
        self.assertIn(IssueCategory.HUMAN_DECISION_PENDING.value, out["issue_categories"])
        self.assertEqual(out["provisional_payout"], 0.0)

    def test_high_fraud_risk_does_not_establish_fraud(self):
        claim_data = {
            "admission_date": "2026-01-12",
            "stay_days": 2,
            "room_rent_per_day": 5000.0,
            "doctor_nursing": 65000.0,
            "medicines": 25000.0,
            "consumables": 60000.0,
            "printed_bill_total": 160000.0,
            "diagnosis_codes": ["I21.4"],
            "procedure_codes": ["PROC-CARD-305"],
            "policy_record": {
                "policy_id": "SUR-HLT-2025-6001",
                "policy_status": "active",
                "policy_start_date": "2025-04-01",
                "policy_end_date": "2026-03-31",
                "sum_insured": 500000.0,
                "room_rent_limit": 5000.0,
                "co_payment_pct": 0.0,
                "consumables_covered": True,
            },
        }
        pol = self.policy_exec.execute(claim_data)
        med = self.med_exec.execute(["I21.4"], ["PROC-CARD-305"])
        fraud = self.fraud_exec.execute(claim_data)
        out = self.payout_exec.execute(claim_data, pol, med, fraud_result=fraud)

        self.assertEqual(fraud["fraud_risk_level"], "high")
        self.assertFalse(fraud["confirmed_fraud"])
        self.assertFalse(fraud["fraud_established"])
        self.assertFalse(out["supporting_evidence"]["fraud_assessment"]["confirmed_fraud"])
        self.assertEqual(out["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertNotEqual(out["outcome"], "REJECTED")
        self.assertEqual(out["recommended_action"], RecommendedAction.RECOMMEND_ESCALATION.value)
        self.assertIn(IssueCategory.FRAUD_RISK_FLAGGED.value, out["issue_categories"])
        self.assertIn(IssueCategory.HUMAN_DECISION_PENDING.value, out["issue_categories"])
        self.assertEqual(out["provisional_payout"], 0.0)

    def test_medical_validation_failed_distinguished(self):
        claim_data = {
            "admission_date": "2026-01-12",
            "stay_days": 3,
            "room_rent_per_day": 3500.0,
            "doctor_nursing": 20000.0,
            "medicines": 8000.0,
            "consumables": 2000.0,
            "printed_bill_total": 40500.0,
            "policy_record": {
                "policy_id": "SUR-HLT-2025-6002",
                "policy_status": "active",
                "policy_start_date": "2025-04-01",
                "policy_end_date": "2026-03-31",
                "sum_insured": 500000.0,
                "room_rent_limit": 5000.0,
                "co_payment_pct": 0.0,
                "consumables_covered": True,
            },
        }
        pol = self.policy_exec.execute(claim_data)
        med = self.med_exec.execute(["Z99.91X"], ["PROC-UNK-909"])
        out = self.payout_exec.execute(claim_data, pol, med)

        self.assertFalse(med["valid"])
        self.assertEqual(out["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIn(IssueCategory.MEDICAL_VALIDATION_FAILED.value, out["issue_categories"])
        self.assertIn(IssueCategory.HUMAN_DECISION_PENDING.value, out["issue_categories"])

    def test_only_authorized_human_officer_can_reject_and_audit_log_preserves_history(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            log_file = Path(tmp_dir) / "decisions.jsonl"
            audit_log = HumanDecisionAuditLog(
                authorized_officers={"OFFICER-101", "CLAIMS-HEAD-01"},
                log_path=log_file,
            )
            pending_workflow = {
                "claim_id": "CLM-TEST-900",
                "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
                "provisional_payout": 0.0,
                "supporting_evidence": {"policy_status": "expired"},
            }

            # Automated actors and unauthorized users cannot issue a rejection or decision
            for bad_actor in ("UNAUTH-999", "AUTO-BOT", "SYSTEM", "LLM-EXECUTOR", ""):
                with self.assertRaises((PermissionError, ValueError)):
                    audit_log.apply_decision(
                        pending_workflow,
                        officer_id=bad_actor,
                        decision=HumanDecisionType.REJECT,
                        decision_reason="Attempted automated rejection",
                    )
            self.assertEqual(audit_log.get_all_records(), [])

            # Direct HumanDecision rejects non-human actor IDs
            with self.assertRaises(PermissionError):
                HumanDecision(
                    claim_id="CLM-TEST-900",
                    officer_id="SYSTEM-AUTO",
                    decision=HumanDecisionType.REJECT,
                    decision_reason="Invalid",
                    timestamp="2026-12-06T08:00:00+00:00",
                    previous_workflow_status=WORKFLOW_PENDING_HUMAN_DECISION,
                    supporting_evidence={},
                )

            # First human action: officer requests additional documents
            step1 = audit_log.apply_decision(
                pending_workflow,
                officer_id="OFFICER-101",
                decision=HumanDecisionType.REQUEST_ADDITIONAL_DOCUMENTS,
                decision_reason="Requested policy renewal endorsement copy from hospital TPA desk",
                timestamp="2026-12-06T08:05:00+00:00",
            )
            self.assertEqual(step1["workflow_status"], "ADDITIONAL_DOCUMENTS_REQUESTED")
            self.assertEqual(step1["final_decision"], "ADDITIONAL_DOCUMENTS_REQUESTED")
            self.assertEqual(step1["approved_payout"], 0.0)

            # Second human action: claims head records final rejection without overwriting step1
            step2 = audit_log.apply_decision(
                step1,
                officer_id="CLAIMS-HEAD-01",
                decision=HumanDecisionType.REJECT,
                decision_reason="Confirmed policy lapsed prior to admission; no endorsement exists",
                timestamp="2026-12-06T09:10:00+00:00",
            )
            self.assertEqual(step2["workflow_status"], "REJECTED")
            self.assertEqual(step2["final_decision"], "REJECTED")
            self.assertEqual(step2["approved_payout"], 0.0)

            # Reload from disk and verify append-only history preserved both entries intact
            reloaded = HumanDecisionAuditLog(
                authorized_officers={"OFFICER-101", "CLAIMS-HEAD-01"},
                log_path=log_file,
            )
            history = reloaded.get_decisions("CLM-TEST-900")
            self.assertEqual(len(history), 2)
            self.assertEqual(history[0]["sequence"], 1)
            self.assertEqual(history[0]["officer_id"], "OFFICER-101")
            self.assertEqual(history[0]["decision"], "ADDITIONAL_DOCUMENTS_REQUESTED")
            self.assertEqual(history[0]["previous_workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
            self.assertEqual(history[1]["sequence"], 2)
            self.assertEqual(history[1]["officer_id"], "CLAIMS-HEAD-01")
            self.assertEqual(history[1]["decision"], "REJECTED")
            self.assertEqual(history[1]["previous_workflow_status"], "ADDITIONAL_DOCUMENTS_REQUESTED")


class TestDocumentExecutorAndRunner(unittest.TestCase):
    def test_legacy_simulated_dict_extraction_preserved(self):
        executor = DocumentExtractionExecutor()
        res = executor.execute(
            "C-7781",
            {
                "hospital_name": "Sahyadri Specialty Care Hospital",
                "stay_days": 4,
                "room_rent_per_day": 8000.0,
                "doctor_nursing": 40000.0,
                "medicines": 25000.0,
                "consumables": 6000.0,
                "diagnosis_codes": ["J18.9"],
                "procedure_codes": ["PROC-PULM-118"],
            },
        )
        self.assertEqual(res["status"], "success")
        self.assertEqual(res["data"]["stay_days"], 4)

    def test_real_pdf_and_ocr_pipeline_on_c7781_with_human_approval(self):
        docs_dir = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        gt_path = REPO_ROOT / "data" / "case_studies" / "C-7781" / "C-7781_ground_truth.json"
        if not docs_dir.exists() or not gt_path.exists():
            self.skipTest("Generated case study C-7781 files not present")

        gt = json.loads(gt_path.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp_dir:
            runner = ClaimPipelineRunner(
                authorized_officers={"OFFICER-101"},
                audit_log_path=Path(tmp_dir) / "c7781_audit.jsonl",
            )
            assessment = runner.process_claim_directory("C-7781", docs_dir)

            self.assertEqual(assessment["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
            self.assertIsNone(assessment["final_decision"])
            self.assertIsNone(assessment["approved_payout"])
            self.assertEqual(
                assessment["recommended_action"],
                RecommendedAction.RECOMMEND_APPROVAL_WITH_DEDUCTIONS.value,
            )
            self.assertEqual(assessment["provisional_payout"], 63000.0)
            self.assertEqual(assessment["provisional_payout"], gt["financial_reconciliation"]["expected_payout"])
            self.assertEqual(len(assessment["trace"]), 5)

            final_state = runner.record_human_decision(
                assessment,
                officer_id="OFFICER-101",
                decision=HumanDecisionType.APPROVE_WITH_DEDUCTIONS,
                decision_reason="Verified room rent, proportionate deduction, excluded consumables, and 10% co-pay.",
            )
            self.assertEqual(final_state["final_decision"], "APPROVED_WITH_DEDUCTIONS")
            self.assertEqual(final_state["approved_payout"], 63000.0)
            self.assertEqual(len(final_state["audit_history"]), 1)

    def test_missing_documents_stops_dependent_tasks_and_awaits_human(self):
        ann_files = sorted((REPO_ROOT / "data" / "annotations" / "test").glob("*.json"))
        target = None
        for p in ann_files:
            d = json.loads(p.read_text(encoding="utf-8"))
            if d["scenario"] == "missing_claim_form":
                target = d
                break
        if target is None:
            self.skipTest("Generated test dataset not present")

        cid = target["claim_id"]
        docs_dir = REPO_ROOT / "data" / "generated" / "test" / "claims" / cid
        res = ClaimPipelineRunner().process_claim_directory(cid, docs_dir)
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(res["final_decision"])
        self.assertEqual(res["recommended_action"], RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value)
        self.assertEqual(res["provisional_payout"], 0.0)
        self.assertEqual(res["missing_documents"], ["claim_form"])
        skipped = [t for t in res["trace"] if t["status"] == "skipped"]
        self.assertEqual(len(skipped), 4)

    def test_real_pdf_invalid_expired_and_high_fraud_claims_never_auto_reject(self):
        ann_files = sorted((REPO_ROOT / "data" / "annotations" / "test").glob("*.json"))
        if not ann_files:
            self.skipTest("Generated test dataset not present")
        runner = ClaimPipelineRunner()
        checked = set()
        for p in ann_files:
            d = json.loads(p.read_text(encoding="utf-8"))
            sc = d["scenario"]
            if sc in ("invalid_policy_number", "policy_expired", "suspicious_claim_patterns") and sc not in checked:
                checked.add(sc)
                cid = d["claim_id"]
                res = runner.process_claim_directory(cid, REPO_ROOT / "data" / "generated" / "test" / "claims" / cid)
                self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
                self.assertNotEqual(res["final_outcome"], "REJECTED")
                self.assertIsNone(res["final_decision"])
                self.assertIn(IssueCategory.HUMAN_DECISION_PENDING.value, res["issue_categories"])
                if sc == "invalid_policy_number":
                    self.assertIn(IssueCategory.POLICY_VALIDATION_FAILED.value, res["issue_categories"])
                elif sc == "policy_expired":
                    self.assertIn(IssueCategory.POLICY_EXPIRED.value, res["issue_categories"])
                elif sc == "suspicious_claim_patterns":
                    self.assertIn(IssueCategory.FRAUD_RISK_FLAGGED.value, res["issue_categories"])
                    self.assertFalse(res["supporting_evidence"]["fraud_assessment"]["confirmed_fraud"])
        self.assertEqual(checked, {"invalid_policy_number", "policy_expired", "suspicious_claim_patterns"})


if __name__ == "__main__":
    unittest.main()
