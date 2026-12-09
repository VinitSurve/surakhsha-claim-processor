"""Live integration tests invoking local Ollama qwen3:8b end-to-end.

These tests are separated from tests/test_qwen_pipeline_mocked.py so reviewers can
clearly distinguish deterministic mocked unit tests from real Ollama qwen3:8b runs.
They are skipped automatically if local Ollama or qwen3:8b is unavailable.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from suraksha_claim_processor.human_review import (
    WORKFLOW_PENDING_HUMAN_DECISION,
    HumanDecisionType,
    RecommendedAction,
)
from suraksha_claim_processor.llm_client import OllamaClient, OllamaConfig
from suraksha_claim_processor.orchestrator import AgentOrchestrator

REPO_ROOT = Path(__file__).resolve().parent.parent


def _live_qwen_ready() -> bool:
    info = OllamaClient(OllamaConfig(timeout_seconds=10.0)).check_availability()
    return bool(info.get("reachable") and info.get("model_present"))


class TestQwenLiveIntegration(unittest.TestCase):
    """Real end-to-end integration tests backed by local Ollama qwen3:8b."""

    @classmethod
    def setUpClass(cls) -> None:
        if not _live_qwen_ready():
            raise unittest.SkipTest("Local Ollama service with qwen3:8b is not reachable")

    def test_live_qwen_full_pipeline_on_c7781_with_human_decision(self) -> None:
        docs_dir = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        if not docs_dir.exists():
            self.skipTest("C-7781 documents directory not found")

        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg = OllamaConfig(timeout_seconds=120.0, num_ctx=6144, num_predict=1024, think=False)
            orch = AgentOrchestrator(
                mode="qwen_full_agent_pipeline",
                ollama_config=cfg,
                max_replans=2,
                authorized_officers={"OFFICER-101"},
                audit_log_path=Path(tmp_dir) / "c7781_human_audit.jsonl",
            )
            res = orch.process_claim("C-7781", docs_dir)

            self.assertTrue(res["planner_valid"])
            self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
            self.assertIsNone(res["final_decision"])
            self.assertEqual(
                res["recommended_action"],
                RecommendedAction.RECOMMEND_APPROVAL_WITH_DEDUCTIONS.value,
            )
            self.assertEqual(res["provisional_payout"], 63000.0)
            self.assertGreaterEqual(len(res["model_call_telemetry"]), 5)
            self.assertTrue(
                all(c["model"] == "qwen3:8b" for c in res["model_call_telemetry"])
            )
            self.assertFalse(res["task_outputs"]["TASK-004"]["confirmed_fraud"])

            decided = orch.record_human_decision(
                res,
                officer_id="OFFICER-101",
                decision=HumanDecisionType.APPROVE_WITH_DEDUCTIONS,
                decision_reason="Live Qwen integration verified room rent deduction and 10% co-pay.",
            )
            self.assertEqual(decided["final_decision"], "APPROVED_WITH_DEDUCTIONS")
            self.assertEqual(decided["approved_payout"], 63000.0)

    def test_live_qwen_planner_missing_document_bounded_replanning(self) -> None:
        ann_dir = REPO_ROOT / "data" / "annotations" / "validation"
        if not ann_dir.exists():
            self.skipTest("Validation annotations not present")

        target_cid = None
        for p in sorted(ann_dir.glob("*.json")):
            d = json.loads(p.read_text(encoding="utf-8"))
            if d["scenario"] == "missing_claim_form":
                target_cid = d["claim_id"]
                break
        if target_cid is None:
            self.skipTest("No missing_claim_form sample found in validation split")

        docs_dir = REPO_ROOT / "data" / "generated" / "validation" / "claims" / target_cid
        cfg = OllamaConfig(timeout_seconds=120.0, num_ctx=6144, num_predict=1024, think=False)
        orch = AgentOrchestrator(
            mode="qwen_planner_deterministic_executors",
            ollama_config=cfg,
            max_replans=2,
        )
        res = orch.process_claim(target_cid, docs_dir)

        self.assertTrue(res["planner_valid"])
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(res["final_decision"])
        self.assertEqual(
            res["recommended_action"],
            RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value,
        )
        self.assertEqual(res["provisional_payout"], 0.0)
        self.assertIn("claim_form", res["missing_documents"])
        self.assertLessEqual(res["replan_count"], 2)
