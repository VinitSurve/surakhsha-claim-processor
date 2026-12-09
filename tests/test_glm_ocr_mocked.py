"""Unit tests for GlmOcrAdapter, error handling, Tesseract fallback, and orchestrator wiring."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from suraksha_claim_processor.glm_ocr_adapter import GlmOcrAdapter, GlmOcrConfig
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION
from suraksha_claim_processor.ingestion import extract_pdf_content, ingest_claim_package
from suraksha_claim_processor.llm_client import OllamaCallError, OllamaClient, OllamaConfig
from suraksha_claim_processor.orchestrator import AgentOrchestrator

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestGlmOcrAdapterMocked(unittest.TestCase):
    """Offline mocked unit tests verifying GLM-OCR adapter and pipeline safety."""

    def setUp(self) -> None:
        self.c7781_docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        if not self.c7781_docs.exists():
            self.skipTest("C-7781 documents not present")
        self.scanned_bill = self.c7781_docs / "C-7781_hospital_bill.pdf"

    def test_extract_pdf_page_provenance_and_confidence_unavailable(self) -> None:
        seen_payloads: list[dict[str, Any]] = []

        def ok_transport(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
            seen_payloads.append(payload)
            return {
                "model": "glm-ocr:latest",
                "message": {
                    "role": "assistant",
                    "content": (
                        "SAHYADRI SPECIALTY CARE HOSPITAL\n"
                        "Bill No: BILL-C-7781-01\nClaim ID: C-7781\nPatient ID: PAT-7781\n"
                        "Policy No: SUR-HLT-2025-7781\nStay Days: 4 Days\n"
                        "Room Rent Per Day: Rs 8,000/-\nDoctor & Nursing Charges: Rs 40,000/-\n"
                        "Medicines & Pharmacy: Rs 25,000/-\nMedical Consumables: Rs 6,000/-\n"
                        "GRAND TOTAL (INR): Rs 103,000/-"
                    ),
                },
                "prompt_eval_count": 2788,
                "eval_count": 120,
                "done_reason": "stop",
            }

        adapter = GlmOcrAdapter(GlmOcrConfig(dpi=150, keep_alive="5m"), transport=ok_transport)
        res = adapter.extract_pdf(self.scanned_bill)

        self.assertTrue(res["ok"])
        self.assertEqual(res["page_count"], 1)
        self.assertFalse(res["confidence_available"])
        self.assertIsNone(res["ocr_confidence"])
        self.assertEqual(res["pages"][0]["page_number"], 1)
        self.assertEqual(res["pages"][0]["dpi"], 150)
        self.assertTrue(seen_payloads[0]["messages"][0]["images"])

    def test_handles_timeout_malformed_empty_and_unsupported_inputs(self) -> None:
        for err_kind in ("timeout", "malformed", "empty"):
            def bad_transport(url: str, payload: dict[str, Any], timeout: float, kind: str = err_kind) -> Any:
                if kind == "timeout":
                    raise OllamaCallError("timeout", "Request timed out")
                if kind == "malformed":
                    return "not-a-dict"
                return {"message": {"role": "assistant", "content": "   "}}

            adapter = GlmOcrAdapter(GlmOcrConfig(max_technical_retries=1), transport=bad_transport)
            res = adapter.extract_pdf(self.scanned_bill)
            self.assertFalse(res["ok"])
            self.assertEqual(res["technical_retries"], 1)
            self.assertIsNone(res["ocr_confidence"])

        adapter = GlmOcrAdapter(GlmOcrConfig(), transport=lambda u, p, t: {})
        missing_res = adapter.extract_pdf(REPO_ROOT / "data" / "does_not_exist.pdf")
        self.assertFalse(missing_res["ok"])
        self.assertEqual(missing_res["error_type"], "file_not_found")

        with tempfile.NamedTemporaryFile(suffix=".txt") as tf:
            unsup_res = adapter.extract_pdf(tf.name)
            self.assertFalse(unsup_res["ok"])
            self.assertEqual(unsup_res["error_type"], "unsupported_input")

    def test_fallback_to_tesseract_when_glm_ocr_fails(self) -> None:
        def failing_transport(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
            raise OllamaCallError("ollama_unavailable", "Ollama connection refused")

        adapter = GlmOcrAdapter(GlmOcrConfig(max_technical_retries=0), transport=failing_transport)
        # Strict glm_ocr must NOT silently swap to Tesseract
        strict_res = extract_pdf_content(self.scanned_bill, ocr_backend="glm_ocr", glm_ocr_adapter=adapter)
        self.assertEqual(strict_res["extraction_method"], "pymupdf_raster_glm_ocr_failed")
        self.assertFalse(strict_res["fallback_used"])
        self.assertEqual(strict_res["text"], "")

        # Explicit fallback mode uses local Tesseract and preserves fallback metadata
        fb_res = extract_pdf_content(
            self.scanned_bill,
            ocr_backend="glm_ocr_with_tesseract_fallback",
            glm_ocr_adapter=adapter,
        )
        self.assertEqual(fb_res["extraction_method"], "pymupdf_raster_tesseract_fallback")
        self.assertTrue(fb_res["fallback_used"])
        self.assertIn("103,000", fb_res["text"])
        self.assertIsNotNone(fb_res["ocr_confidence"])

    def test_orchestrator_end_to_end_glm_ocr_mocked_and_sequential_unload(self) -> None:
        events: list[str] = []

        def glm_transport(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
            if payload.get("keep_alive") == 0 and payload.get("messages") == []:
                events.append("glm_unload")
                return {"done": True}
            events.append("glm_ocr_call")
            # Return clean bill text or prescription text based on order
            if events.count("glm_ocr_call") == 1:
                txt = (
                    "SAHYADRI SPECIALTY CARE HOSPITAL\n"
                    "FINAL ITEMIZED HOSPITAL BILL | ROHINI ID: 8900080234101 | Pune\n"
                    "Bill No: BILL-C-7781-01\nClaim ID: C-7781\nPatient ID: PAT-7781\n"
                    "Patient: Rajeshwar Kulkarni\nPolicy No: SUR-HLT-2025-7781\n"
                    "Adm. Date: 12.01.2026\nDis. Date: 16.01.2026\nStay Days: 4 Days\n"
                    "ICD-10 Code: J18.9\nProc Code: PROC-PULM-118\n"
                    "Room Rent Per Day: Rs 8,000/-\nRoom & Boarding Subtotal: Rs 32,000/-\n"
                    "Doctor & Nursing Charges: Rs 40,000/-\nMedicines & Pharmacy: Rs 25,000/-\n"
                    "Medical Consumables: Rs 6,000/-\nGRAND TOTAL (INR): Rs 103,000/-"
                )
            else:
                txt = (
                    "SAHYADRI SPECIALTY CARE HOSPITAL - PHARMACY & PRESCRIPTION\n"
                    "Claim ID: C-7781\nPatient ID: PAT-7781\nICD-10 / Indication: J18.9\n"
                    "Rx - Prescribed Medications:\n1. Inj. Piperacillin-Tazobactam 4.5g IV TDS"
                )
            return {
                "model": "glm-ocr:latest",
                "message": {"role": "assistant", "content": txt},
                "prompt_eval_count": 2788,
                "eval_count": 150,
            }

        def qwen_transport(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
            events.append("qwen_call")
            # Ensure GLM-OCR unloaded before Qwen agents run
            self.assertIn("glm_unload", events)
            sys_msg = payload["messages"][0]["content"]
            if "Planner Agent" in sys_msg:
                return {
                    "model": "qwen3:8b",
                    "prompt_eval_count": 200,
                    "eval_count": 120,
                    "message": {
                        "role": "assistant",
                        "content": json.dumps(
                            {
                                "claim_id": "C-7781",
                                "plan_rationale": "Standard workflow",
                                "missing_information": [],
                                "replan_needed": False,
                                "replan_reason": "",
                                "tasks": [
                                    {"task_id": "TASK-001", "executor": "document_extraction", "expected_output": "docs", "depends_on": [], "success_check": "ok", "failure_handling": "esc"},
                                    {"task_id": "TASK-002", "executor": "policy_check", "expected_output": "pol", "depends_on": ["TASK-001"], "success_check": "ok", "failure_handling": "esc"},
                                    {"task_id": "TASK-003", "executor": "medical_code_check", "expected_output": "med", "depends_on": ["TASK-001"], "success_check": "ok", "failure_handling": "esc"},
                                    {"task_id": "TASK-004", "executor": "fraud_score", "expected_output": "frd", "depends_on": ["TASK-001"], "success_check": "ok", "failure_handling": "esc"},
                                    {"task_id": "TASK-005", "executor": "payout_calculator", "expected_output": "pay", "depends_on": ["TASK-002", "TASK-003"], "success_check": "ok", "failure_handling": "esc"},
                                ],
                            }
                        ),
                    },
                }
            return {
                "model": "qwen3:8b",
                "prompt_eval_count": 100,
                "eval_count": 80,
                "message": {"role": "assistant", "content": "{}"},
            }

        glm_adapter = GlmOcrAdapter(GlmOcrConfig(dpi=150), transport=glm_transport)
        qwen_client = OllamaClient(OllamaConfig(), transport=qwen_transport)
        orch = AgentOrchestrator(
            mode="qwen_planner_deterministic_executors",
            ollama_client=qwen_client,
            ocr_backend="glm_ocr",
            glm_ocr_adapter=glm_adapter,
            unload_models_between_stages=True,
        )
        res = orch.process_claim("C-7781", self.c7781_docs)
        self.assertEqual(res["ocr_backend"], "glm_ocr")
        self.assertFalse(res["ocr_confidence_available"])
        self.assertIsNone(res["mean_ocr_confidence"])
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(res["recommended_action"], "RECOMMEND_APPROVAL_WITH_DEDUCTIONS")
        self.assertEqual(res["provisional_payout"], 63000.0)


if __name__ == "__main__":
    unittest.main()
