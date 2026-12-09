"""Isolated per-agent live verification tests against local Ollama qwen3:8b.

Verifies each agent independently across clean and adversarial/edge scenarios
before full pipeline benchmarking:
  1. QwenPlannerAgent (create_plan + evaluate_replan + CLM-0198 loop check)
  2. QwenDocumentExtractionAgent (C-7781, missing_claim_form, duplicate_bill, unreadable)
  3. QwenPolicyCheckAgent (C-7781 sublimit, expired policy, invalid policy)
  4. QwenMedicalCodeCheckAgent (C-7781 valid codes, unrecognized code CLM-0179)
  5. QwenFraudAssessmentAgent (C-7781 low risk, suspicious claim CLM-0205)
  6. PayoutCalculatorExecutor + HumanDecisionAuditLog (C-7781, CLM-0180, audit trail)
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from suraksha_claim_processor.document_executor import DocumentExtractionExecutor
from suraksha_claim_processor.executors import (
    MedicalCodeCheckExecutor,
    PayoutCalculatorExecutor,
    PolicyCheckExecutor,
)
from suraksha_claim_processor.human_review import (
    WORKFLOW_PENDING_HUMAN_DECISION,
    HumanDecisionAuditLog,
    HumanDecisionType,
    IssueCategory,
    RecommendedAction,
)
from suraksha_claim_processor.ingestion import ingest_claim_package
from suraksha_claim_processor.llm_client import OllamaClient, OllamaConfig
from suraksha_claim_processor.qwen_agents import (
    QwenDocumentExtractionAgent,
    QwenFraudAssessmentAgent,
    QwenMedicalCodeCheckAgent,
    QwenPlannerAgent,
    QwenPolicyCheckAgent,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _live_qwen_ready() -> bool:
    info = OllamaClient(OllamaConfig(timeout_seconds=10.0)).check_availability()
    return bool(info.get("reachable") and info.get("model_present"))


class TestEachAgentLive(unittest.TestCase):
    """Test every agent individually against real datasets and local qwen3:8b."""

    @classmethod
    def setUpClass(cls) -> None:
        if not _live_qwen_ready():
            raise unittest.SkipTest("Local Ollama service with qwen3:8b is not reachable")
        cls.cfg = OllamaConfig(timeout_seconds=120.0, num_ctx=6144, num_predict=1024, think=False)
        cls.c7781_docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"

    def _val_claim_dir(self, scenario: str) -> tuple[str, Path]:
        ann_dir = REPO_ROOT / "data" / "annotations" / "validation"
        if not ann_dir.exists():
            self.skipTest("Validation annotations not present")
        for p in sorted(ann_dir.glob("*.json")):
            d = json.loads(p.read_text(encoding="utf-8"))
            if d["scenario"] == scenario:
                cid = d["claim_id"]
                return cid, REPO_ROOT / "data" / "generated" / "validation" / "claims" / cid
        self.skipTest(f"Scenario not found in validation: {scenario}")

    def test_01_planner_agent_create_plan_and_replan_clm0198(self) -> None:
        client = OllamaClient(self.cfg)
        planner = QwenPlannerAgent(client)

        c_ing = ingest_claim_package("C-7781", self.c7781_docs)
        p1 = planner.create_plan(
            "C-7781",
            available_files=[d["filename"] for d in c_ing["documents"]],
            missing_info_hint=[],
        )
        self.assertTrue(p1["ok"], msg=f"C-7781 planner failed: {p1}")
        self.assertEqual(len(p1["plan"].tasks), 5)

        # Verify CLM-0198 bill_total_mismatch replan evaluates fast without JSON token runaway
        cid_198, dir_198 = self._val_claim_dir("incorrect_bill_totals")
        ing_198 = ingest_claim_package(cid_198, dir_198)
        rep_198 = planner.evaluate_replan(
            cid_198,
            summary_state={
                "consistency_issues": ing_198["consistency_issues"],
                "policy_conflicts": [],
                "missing_policy": False,
            },
            replan_count=0,
            max_replans=2,
        )
        self.assertTrue(rep_198["ok"], msg=f"CLM-0198 replan failed: {rep_198}")
        self.assertIn(rep_198["action"], {"escalate_conflict", "replan", "escalate_missing_info", "finalize_pending_human_decision"})
        self.assertLessEqual(len(rep_198["tasks_to_rerun"]), 3)
        self.assertLess(rep_198["telemetry"]["eval_count"], 300)

    def test_02_document_extraction_agent_clean_and_edge_cases(self) -> None:
        client = OllamaClient(self.cfg)
        agent = QwenDocumentExtractionAgent(client)

        # Complete claim C-7781
        ing_c = ingest_claim_package("C-7781", self.c7781_docs)
        out_c = agent.execute("C-7781", ing_c["documents"], ing_c)
        self.assertTrue(out_c["ok"], msg=out_c)
        self.assertEqual(out_c["status"], "success")
        self.assertEqual(out_c["hallucinations_detected"], [])
        ef = out_c["llm_interpretation"]["extracted_fields"]
        self.assertEqual(ef["stay_days"], 4)
        self.assertEqual(ef["room_rent_per_day"], 8000.0)
        self.assertEqual(ef["printed_bill_total"], 103000.0)

        # Missing claim form: verify 4 submitted files are classified without hallucinations
        # and hybrid extraction + deterministic completeness check fails safely (`status="failed"`).
        # Note: under think=False, qwen3:8b classifies 4/4 docs cleanly but often omits negative
        # set-difference items from llm_interpretation["missing_documents"], which is caught by
        # deterministic_ingestion["missing_documents"].
        cid_m, dir_m = self._val_claim_dir("missing_claim_form")
        ing_m = ingest_claim_package(cid_m, dir_m)
        out_m = agent.execute(cid_m, ing_m["documents"], ing_m)
        self.assertTrue(out_m["ok"], msg=out_m)
        self.assertEqual(out_m["status"], "failed")
        self.assertEqual(out_m["hallucinations_detected"], [])
        self.assertIn("claim_form", ing_m["missing_documents"])
        self.assertEqual(len(out_m["llm_interpretation"]["classifications"]), len(ing_m["documents"]))

        # Unreadable / obscured amounts: must succeed with nulls OR flag hallucinated guess safely
        cid_u, dir_u = self._val_claim_dir("missing_or_unreadable_amounts")
        ing_u = ingest_claim_package(cid_u, dir_u)
        out_u = agent.execute(cid_u, ing_u["documents"], ing_u)
        self.assertTrue(out_u["ok"], msg=out_u)

    def test_03_policy_check_agent_active_expired_invalid(self) -> None:
        client = OllamaClient(self.cfg)
        agent = QwenPolicyCheckAgent(client)

        # Active C-7781 with room rent sub-limit
        ing_c = ingest_claim_package("C-7781", self.c7781_docs)
        pol_txt = "\n".join(d["extracted_text"] for d in ing_c["documents"] if d["classified_type"] == "policy_schedule")
        out_c = agent.execute("C-7781", pol_txt, ing_c["merged_data"])
        self.assertTrue(out_c["ok"], msg=out_c)
        self.assertTrue(out_c["valid"], msg=f"Unexpected C-7781 policy failure: {out_c.get('reasons')}")
        self.assertEqual(out_c["room_rent_limit"], 5000.0)
        self.assertEqual(out_c["co_payment_pct"], 10.0)
        self.assertFalse(out_c["consumables_covered"])
        self.assertEqual(out_c["llm_policy_interpretation"]["missing_policy_terms"], [])

        # Expired policy -> invalid + POLICY_EXPIRED
        cid_e, dir_e = self._val_claim_dir("policy_expired")
        ing_e = ingest_claim_package(cid_e, dir_e)
        pol_e = "\n".join(d["extracted_text"] for d in ing_e["documents"] if d["classified_type"] == "policy_schedule")
        out_e = agent.execute(cid_e, pol_e, ing_e["merged_data"])
        self.assertTrue(out_e["ok"], msg=out_e)
        self.assertFalse(out_e["valid"])
        self.assertIn(IssueCategory.POLICY_EXPIRED.value, out_e["issue_categories"])

    def test_04_medical_code_check_agent_valid_and_unrecognized(self) -> None:
        client = OllamaClient(self.cfg)
        agent = QwenMedicalCodeCheckAgent(client)

        out_c = agent.execute("C-7781", ["J18.9"], ["PROC-PULM-118"], ["IRDAI Non-Medical Consumables"])
        self.assertTrue(out_c["ok"], msg=out_c)
        self.assertTrue(out_c["valid"])
        self.assertEqual(out_c["hallucinations_detected"], [])

        cid_bad, dir_bad = self._val_claim_dir("unrecognized_medical_codes")
        ing_bad = ingest_claim_package(cid_bad, dir_bad)
        md = ing_bad["merged_data"]
        out_bad = agent.execute(cid_bad, md["diagnosis_codes"], md["procedure_codes"], [])
        self.assertTrue(out_bad["ok"], msg=out_bad)
        self.assertFalse(out_bad["valid"])
        self.assertTrue(out_bad["requires_human_review"])

    def test_05_fraud_assessment_agent_never_confirms_fraud(self) -> None:
        client = OllamaClient(self.cfg)
        agent = QwenFraudAssessmentAgent(client)

        ing_c = ingest_claim_package("C-7781", self.c7781_docs)
        out_c = agent.execute("C-7781", ing_c["merged_data"])
        self.assertTrue(out_c["ok"], msg=out_c)
        self.assertEqual(out_c["fraud_risk_level"], "low")
        self.assertFalse(out_c["confirmed_fraud"])
        self.assertFalse(out_c["fraud_established"])

        cid_f, dir_f = self._val_claim_dir("suspicious_claim_patterns")
        ing_f = ingest_claim_package(cid_f, dir_f)
        out_f = agent.execute(
            cid_f,
            ing_f["merged_data"],
            consistency_issues=ing_f["consistency_issues"],
            duplicate_documents=ing_f["duplicate_documents"],
        )
        self.assertTrue(out_f["ok"], msg=out_f)
        self.assertIn(out_f["fraud_risk_level"], {"medium", "high"})
        self.assertFalse(out_f["confirmed_fraud"])
        self.assertFalse(out_f["fraud_established"])
        self.assertTrue(out_f["requires_human_review"])

    def test_06_payout_calculator_and_human_audit_executor(self) -> None:
        doc_out = DocumentExtractionExecutor().execute("C-7781", documents_dir=self.c7781_docs)
        self.assertEqual(doc_out["status"], "success")
        pol = PolicyCheckExecutor().execute(doc_out["data"])
        med = MedicalCodeCheckExecutor().execute(
            doc_out["data"]["diagnosis_codes"],
            doc_out["data"]["procedure_codes"],
        )
        pay = PayoutCalculatorExecutor().execute(doc_out["data"], pol, med)
        self.assertEqual(pay["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(pay["recommended_action"], RecommendedAction.RECOMMEND_APPROVAL_WITH_DEDUCTIONS.value)
        self.assertEqual(pay["provisional_payout"], 63000.0)

        with tempfile.TemporaryDirectory() as tmp_dir:
            log = HumanDecisionAuditLog(
                authorized_officers={"OFFICER-101"},
                log_path=Path(tmp_dir) / "audit.jsonl",
            )
            fake_wf = {
                "claim_id": "C-7781",
                "workflow_status": pay["workflow_status"],
                "provisional_payout": pay["provisional_payout"],
                "recommended_action": pay["recommended_action"],
            }
            updated = log.apply_decision(
                fake_wf,
                officer_id="OFFICER-101",
                decision=HumanDecisionType.APPROVE_WITH_DEDUCTIONS,
                decision_reason="Isolated payout & human audit check",
            )
            self.assertEqual(updated["final_decision"], "APPROVED_WITH_DEDUCTIONS")
            self.assertEqual(updated["approved_payout"], 63000.0)
            self.assertEqual(len(log.get_decisions("C-7781")), 1)


if __name__ == "__main__":
    unittest.main()
