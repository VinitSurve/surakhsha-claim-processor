"""Live integration tests for GLM-OCR (`glm-ocr:latest`) and sequential GLM-OCR -> Qwen3:8B execution."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from suraksha_claim_processor.glm_ocr_adapter import GlmOcrAdapter, GlmOcrConfig, unload_ollama_model
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION, RecommendedAction
from suraksha_claim_processor.llm_client import OllamaClient, OllamaConfig
from suraksha_claim_processor.orchestrator import AgentOrchestrator

REPO_ROOT = Path(__file__).resolve().parent.parent


def _live_glm_and_qwen_ready() -> bool:
    glm_ok = GlmOcrAdapter(GlmOcrConfig()).check_availability()
    qwen_ok = OllamaClient(OllamaConfig()).check_availability()
    return bool(glm_ok.get("model_present") and qwen_ok.get("model_present"))


class TestGlmOcrLiveIntegration(unittest.TestCase):
    """Live integration tests requiring local Ollama with glm-ocr:latest and qwen3:8b."""

    @classmethod
    def setUpClass(cls) -> None:
        if not _live_glm_and_qwen_ready():
            raise unittest.SkipTest("Local Ollama with glm-ocr:latest and qwen3:8b not reachable")
        cls.c7781_docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"

    def test_glm_ocr_extracts_c7781_scanned_bill_and_unloads(self) -> None:
        adapter = GlmOcrAdapter(GlmOcrConfig(dpi=150, num_ctx=8192, keep_alive="5m"))
        res = adapter.extract_pdf(self.c7781_docs / "C-7781_hospital_bill.pdf", unload_after=True)
        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(res["page_count"], 1)
        self.assertIn("BILL-C-7781-01", res["text"])
        self.assertIn("103,000", res["text"])
        self.assertIsNone(res["ocr_confidence"])
        ps_out = subprocess.run(["ollama", "ps"], capture_output=True, text=True, check=False).stdout
        self.assertNotIn("glm-ocr:latest", ps_out)

    def test_sequential_glm_ocr_plus_qwen_full_pipeline_on_c7781(self) -> None:
        # Ensure clean memory state before sequential run
        unload_ollama_model("qwen3:8b")
        cfg = OllamaConfig(timeout_seconds=120.0, num_ctx=6144, num_predict=1024, think=False)
        glm_cfg = GlmOcrConfig(timeout_seconds=120.0, dpi=150, num_ctx=8192)
        orch = AgentOrchestrator(
            mode="qwen_full_agent_pipeline",
            ollama_config=cfg,
            ocr_backend="glm_ocr",
            glm_ocr_config=glm_cfg,
            unload_models_between_stages=True,
            max_replans=2,
        )
        res = orch.process_claim("C-7781", self.c7781_docs)
        self.assertEqual(res["ocr_backend"], "glm_ocr")
        self.assertTrue(res["planner_valid"])
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(res["recommended_action"], RecommendedAction.RECOMMEND_APPROVAL_WITH_DEDUCTIONS.value)
        self.assertEqual(res["provisional_payout"], 63000.0)


if __name__ == "__main__":
    unittest.main()
