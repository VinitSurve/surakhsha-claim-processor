"""Offline tests for StructuredJsonClient protocol and OllamaJsonAdapter."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from suraksha_claim_processor.agent_schemas import (
    DOCUMENT_INTERPRETATION_SCHEMA,
    FRAUD_AGENT_SCHEMA,
    MEDICAL_AGENT_SCHEMA,
    PLANNER_PLAN_SCHEMA,
    POLICY_AGENT_SCHEMA,
)
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION
from suraksha_claim_processor.llm import StructuredJsonClient
from suraksha_claim_processor.llm.providers import OllamaJsonAdapter
from suraksha_claim_processor.llm_client import OllamaCallError, OllamaClient, OllamaConfig
from suraksha_claim_processor.orchestrator import AgentOrchestrator
from suraksha_claim_processor.planner import Planner
from suraksha_claim_processor.qwen_agents import (
    QwenDocumentExtractionAgent,
    QwenFraudAssessmentAgent,
    QwenMedicalCodeCheckAgent,
    QwenPlannerAgent,
    QwenPolicyCheckAgent,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _valid_plan_payload(claim_id: str) -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "plan_rationale": "Standard 5-executor workflow",
        "missing_information": [],
        "replan_needed": False,
        "replan_reason": "",
        "tasks": [
            {
                "task_id": "TASK-001",
                "executor": "document_extraction",
                "expected_output": "structured_claim_data",
                "depends_on": [],
                "success_check": "Fields extracted",
                "failure_handling": "Escalate missing documents",
            },
            {
                "task_id": "TASK-002",
                "executor": "policy_check",
                "expected_output": "policy_validation",
                "depends_on": ["TASK-001"],
                "success_check": "Policy checked",
                "failure_handling": "Escalate policy failures",
            },
            {
                "task_id": "TASK-003",
                "executor": "medical_code_check",
                "expected_output": "medical_validation",
                "depends_on": ["TASK-001"],
                "success_check": "Codes validated",
                "failure_handling": "Escalate invalid codes",
            },
            {
                "task_id": "TASK-004",
                "executor": "fraud_score",
                "expected_output": "fraud_assessment",
                "depends_on": ["TASK-001"],
                "success_check": "Risk scored",
                "failure_handling": "Escalate high risk",
            },
            {
                "task_id": "TASK-005",
                "executor": "payout_calculator",
                "expected_output": "provisional_payout",
                "depends_on": ["TASK-002", "TASK-003"],
                "success_check": "Payout computed",
                "failure_handling": "Hold payout for human",
            },
        ],
    }


def _ollama_http_ok(content: str) -> dict[str, Any]:
    return {
        "model": "qwen3:8b",
        "message": {"role": "assistant", "content": content},
        "prompt_eval_count": 120,
        "eval_count": 48,
    }


class _MinimalProtocolClient:
    """Pure protocol-compatible mock client without inheriting OllamaClient or exposing .config."""

    def __init__(self, responder: Any) -> None:
        self._responder = responder
        self._logs: list[dict[str, Any]] = []

    def check_availability(self) -> dict[str, Any]:
        return {"reachable": True, "model_present": True, "backend": "protocol_mock"}

    def get_call_logs(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._logs)

    def chat_json(
        self,
        *,
        claim_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        result = self._responder(
            claim_id=claim_id,
            agent_name=agent_name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=schema,
        )
        self._logs.append(
            {
                "claim_id": claim_id,
                "agent_name": agent_name,
                "schema_valid": bool(result.get("ok")),
                "error_type": result.get("error_type"),
                "error_message": result.get("error_message"),
                "prompt_eval_count": (result.get("telemetry") or {}).get("prompt_eval_count"),
                "eval_count": (result.get("telemetry") or {}).get("eval_count"),
            }
        )
        return result


class TestProviderProtocolAndOllamaAdapter(unittest.TestCase):
    """Verify StructuredJsonClient compatibility and unmodified Ollama semantics."""

    def setUp(self) -> None:
        self.c7781_docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"

    def test_protocol_conformance_and_config_preservation(self) -> None:
        adapter = OllamaJsonAdapter()
        legacy = OllamaClient()
        minimal = _MinimalProtocolClient(lambda **_: {"ok": True, "data": {}, "telemetry": {}})

        self.assertIsInstance(adapter, StructuredJsonClient)
        self.assertIsInstance(legacy, StructuredJsonClient)
        self.assertIsInstance(minimal, StructuredJsonClient)
        self.assertIsInstance(adapter.client, OllamaClient)

        cfg = adapter.config
        self.assertEqual(cfg, OllamaConfig())
        self.assertEqual(cfg.model, "qwen3:8b")
        self.assertEqual(cfg.temperature, 0.0)
        self.assertEqual(cfg.top_p, 0.9)
        self.assertEqual(cfg.num_ctx, 6144)
        self.assertEqual(cfg.num_predict, 1024)
        self.assertFalse(cfg.think)
        self.assertEqual(cfg.timeout_seconds, 45.0)
        self.assertEqual(cfg.max_technical_retries, 1)
        self.assertEqual(cfg.keep_alive, "15m")

        with self.assertRaises(ValueError):
            OllamaJsonAdapter(config=OllamaConfig(), client=legacy)

    def test_successful_json_response_and_transport_injection(self) -> None:
        seen_urls: list[str] = []
        seen_payloads: list[dict[str, Any]] = []

        def fake_transport(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
            seen_urls.append(url)
            seen_payloads.append(payload)
            return _ollama_http_ok(json.dumps(_valid_plan_payload("C-7781")))

        adapter = OllamaJsonAdapter(OllamaConfig(), transport=fake_transport)
        res = adapter.chat_json(
            claim_id="C-7781",
            agent_name="qwen_planner",
            system_prompt="Plan cleanly",
            user_prompt='{"claim_id": "C-7781"}',
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["claim_id"], "C-7781")
        self.assertEqual(res["telemetry"]["attempts"], 1)
        self.assertEqual(res["telemetry"]["technical_retries"], 0)
        self.assertEqual(res["telemetry"]["prompt_eval_count"], 120)
        self.assertEqual(res["telemetry"]["eval_count"], 48)
        self.assertIn("total_latency_ms", res["telemetry"])
        self.assertEqual(seen_urls, ["http://localhost:11434/api/chat"])
        self.assertEqual(seen_payloads[0]["format"], PLANNER_PLAN_SCHEMA)

        # Wrapping an injected OllamaClient works identically
        wrapped = OllamaJsonAdapter(client=OllamaClient(OllamaConfig(), transport=fake_transport))
        res_wrapped = wrapped.chat_json(
            claim_id="C-7781",
            agent_name="qwen_planner",
            system_prompt="Plan cleanly",
            user_prompt='{"claim_id": "C-7781"}',
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res_wrapped["ok"])
        self.assertEqual(res_wrapped["data"]["claim_id"], "C-7781")

    def test_error_classification_schema_validation_and_retry_limits(self) -> None:
        # 1. Retryable timeout/malformed failures respect max_technical_retries
        attempts = {"count": 0}

        def timeout_transport(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
            attempts["count"] += 1
            raise OllamaCallError("timeout", f"Timed out on attempt {attempts['count']}")

        adapter = OllamaJsonAdapter(OllamaConfig(max_technical_retries=1), transport=timeout_transport)
        res = adapter.chat_json(
            claim_id="C-7781",
            agent_name="qwen_planner",
            system_prompt="sys",
            user_prompt="usr",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_type"], "timeout")
        self.assertIn("Timed out on attempt 2", res["error_message"])
        self.assertEqual(attempts["count"], 2)
        self.assertEqual(res["telemetry"]["attempts"], 2)
        self.assertEqual(res["telemetry"]["technical_retries"], 1)

        # 2. Hard unavailability errors stop without retry
        down_attempts = {"count": 0}

        def down_transport(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
            down_attempts["count"] += 1
            raise OllamaCallError("ollama_unavailable", "Connection refused")

        down_adapter = OllamaJsonAdapter(OllamaConfig(max_technical_retries=2), transport=down_transport)
        down_res = down_adapter.chat_json(
            claim_id="C-7781",
            agent_name="qwen_planner",
            system_prompt="sys",
            user_prompt="usr",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertFalse(down_res["ok"])
        self.assertEqual(down_res["error_type"], "ollama_unavailable")
        self.assertEqual(down_attempts["count"], 1)

        # 3. Malformed JSON, empty response, and Draft 2020-12 schema mismatch
        for label, content, expected_err in (
            ("empty", "   ", "empty_response"),
            ("malformed", "{not json", "malformed_json"),
            ("schema_bad", json.dumps({"claim_id": "C-7781", "extra": True}), "schema_validation_failed"),
        ):
            bad_adapter = OllamaJsonAdapter(
                OllamaConfig(max_technical_retries=0),
                transport=lambda *_, c=content: _ollama_http_ok(c),
            )
            bad_res = bad_adapter.chat_json(
                claim_id="C-7781",
                agent_name="qwen_planner",
                system_prompt="sys",
                user_prompt="usr",
                schema=PLANNER_PLAN_SCHEMA,
            )
            self.assertFalse(bad_res["ok"], msg=label)
            self.assertEqual(bad_res["error_type"], expected_err, msg=label)

    def test_availability_delegation_and_call_log_accessibility(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            log_file = Path(tmpdir) / "ollama_calls.jsonl"
            adapter = OllamaJsonAdapter(
                OllamaConfig(),
                log_path=log_file,
                transport=lambda *_: _ollama_http_ok(json.dumps(_valid_plan_payload("C-7781"))),
            )
            fake_tags = json.dumps({"models": [{"name": "qwen3:8b", "size": 5225374496}]}).encode("utf-8")

            class _FakeResp:
                def __enter__(self) -> _FakeResp:
                    return self

                def __exit__(self, *_: object) -> None:
                    return None

                def read(self) -> bytes:
                    return fake_tags

            with mock.patch("urllib.request.urlopen", return_value=_FakeResp()):
                avail = adapter.check_availability()
            self.assertTrue(avail["reachable"])
            self.assertTrue(avail["model_present"])
            self.assertEqual(avail["available_models"], ["qwen3:8b"])

            adapter.chat_json(
                claim_id="C-7781",
                agent_name="qwen_planner",
                system_prompt="sys",
                user_prompt="usr",
                schema=PLANNER_PLAN_SCHEMA,
            )
            logs = adapter.get_call_logs()
            self.assertEqual(len(logs), 1)
            self.assertEqual(logs[0]["agent_name"], "qwen_planner")
            self.assertTrue(logs[0]["schema_valid"])
            # get_call_logs() returns a deep copy
            logs[0]["agent_name"] = "mutated"
            self.assertEqual(adapter.get_call_logs()[0]["agent_name"], "qwen_planner")
            self.assertTrue(log_file.exists())

    def test_all_agents_and_orchestrator_accept_protocol_mock_without_behavior_change(self) -> None:
        def mock_responder(
            *,
            claim_id: str,
            agent_name: str,
            system_prompt: str,
            user_prompt: str,
            schema: dict[str, Any],
        ) -> dict[str, Any]:
            if schema is PLANNER_PLAN_SCHEMA:
                data = _valid_plan_payload(claim_id)
            elif schema is DOCUMENT_INTERPRETATION_SCHEMA:
                data = {
                    "claim_id": claim_id,
                    "classifications": [],
                    "missing_documents": [],
                    "duplicate_documents": [],
                    "extracted_fields": {
                        "claim_id": claim_id,
                        "patient_id": "PAT-1",
                        "policy_id": "SUR-HLT-2025-101",
                        "hospital_name": "City Hospital",
                        "admission_date": "2026-01-01",
                        "discharge_date": "2026-01-05",
                        "stay_days": 4,
                        "room_rent_per_day": 8000,
                        "doctor_nursing": 40000,
                        "medicines": 25000,
                        "consumables": 6000,
                        "printed_bill_total": 103000,
                        "diagnosis_codes": ["J18.9"],
                        "procedure_codes": ["PROC-01"],
                    },
                    "inconsistencies": [],
                    "uncertainties": [],
                }
            elif schema is POLICY_AGENT_SCHEMA:
                data = {
                    "policy_status": "active",
                    "policy_valid": True,
                    "room_rent_limit": 5000.0,
                    "co_payment_pct": 10.0,
                    "consumables_covered": False,
                    "exclusions": [],
                    "waiting_periods": [],
                    "conflicts_detected": [],
                    "missing_policy_terms": [],
                    "evidence": [{"clause": "Room Rent Limit", "quote": "5000 per day"}],
                }
            elif schema is MEDICAL_AGENT_SCHEMA:
                data = {
                    "diagnosis_codes": ["J18.9"],
                    "procedure_codes": ["PROC-01"],
                    "syntactically_valid_codes": ["J18.9", "PROC-01"],
                    "unsupported_or_invalid_codes": [],
                    "policy_coverage_conflicts": [],
                    "uncertain_mappings": [],
                    "requires_human_review": False,
                    "basis_explanation": "Valid codes",
                }
            elif schema is FRAUD_AGENT_SCHEMA:
                data = {
                    "fraud_risk_level": "low",
                    "risk_score": 0.05,
                    "observed_indicators": [],
                    "uncertainty_notes": [],
                    "requires_human_review": False,
                    "confirmed_fraud": False,
                }
            else:
                raise AssertionError(f"Unexpected schema for agent {agent_name}")
            return {
                "ok": True,
                "data": data,
                "telemetry": {
                    "attempts": 1,
                    "technical_retries": 0,
                    "total_latency_ms": 5.0,
                    "prompt_eval_count": 50,
                    "eval_count": 20,
                },
            }

        mock_client = _MinimalProtocolClient(mock_responder)
        self.assertIsInstance(mock_client, StructuredJsonClient)
        self.assertFalse(hasattr(mock_client, "config"))

        planner = QwenPlannerAgent(mock_client)
        doc_agent = QwenDocumentExtractionAgent(mock_client)
        pol_agent = QwenPolicyCheckAgent(mock_client)
        med_agent = QwenMedicalCodeCheckAgent(mock_client)
        frd_agent = QwenFraudAssessmentAgent(mock_client)

        plan_res = planner.create_plan("C-7781", available_files=["bill.pdf"])
        self.assertTrue(plan_res["ok"])
        self.assertEqual(
            [t.executor.value for t in plan_res["plan"].tasks],
            [t.executor.value for t in Planner().create_plan("C-7781").tasks],
        )

        raw_ing = {
            "missing_documents": [],
            "documents": [
                {
                    "filename": "bill.pdf",
                    "extracted_text": "8000 40000 25000 6000 103000",
                    "detected_mode": "text",
                    "extraction_method": "pymupdf",
                    "ocr_confidence": None,
                }
            ],
            "merged_data": {
                "claim_id": "C-7781",
                "room_rent_per_day": 8000.0,
                "doctor_nursing": 40000.0,
                "medicines": 25000.0,
                "consumables": 6000.0,
                "printed_bill_total": 103000.0,
                "admission_date": "2026-01-01",
                "discharge_date": "2026-01-05",
                "stay_days": 4,
                "diagnosis_codes": ["J18.9"],
                "procedure_codes": ["PROC-01"],
                "policy_record": {
                    "policy_id": "SUR-HLT-2025-101",
                    "policy_status": "active",
                    "policy_start_date": "2025-01-01",
                    "policy_end_date": "2026-12-31",
                    "sum_insured": 500000.0,
                    "room_rent_limit": 5000.0,
                    "co_payment_pct": 10.0,
                    "consumables_covered": False,
                    "exclusions": [],
                },
            },
        }
        self.assertTrue(doc_agent.execute("C-7781", raw_ing["documents"], raw_ing)["ok"])
        self.assertTrue(pol_agent.execute("C-7781", "Room rent limit 5000 per day", raw_ing["merged_data"])["ok"])
        self.assertTrue(med_agent.execute("C-7781", ["J18.9"], ["PROC-01"], [])["ok"])
        self.assertTrue(frd_agent.execute("C-7781", raw_ing["merged_data"])["ok"])

        if self.c7781_docs.exists():
            # Dual injection is rejected cleanly
            with self.assertRaises(ValueError):
                AgentOrchestrator(ollama_client=mock_client, llm_client=mock_client)

            # Protocol mock works via llm_client on AgentOrchestrator and matches C-7781 contract
            orch_mock = AgentOrchestrator(mode="qwen_planner_deterministic_executors", llm_client=mock_client)
            res_mock = orch_mock.process_claim("C-7781", self.c7781_docs)
            self.assertTrue(res_mock["planner_valid"])
            self.assertEqual(res_mock["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
            self.assertIsNone(res_mock["final_decision"])
            self.assertEqual(res_mock["provisional_payout"], 63000.0)

            # OllamaJsonAdapter produces identical C-7781 outcome via AgentOrchestrator
            ollama_adapter = OllamaJsonAdapter(
                OllamaConfig(),
                transport=lambda *_: _ollama_http_ok(json.dumps(_valid_plan_payload("C-7781"))),
            )
            orch_ollama = AgentOrchestrator(mode="qwen_planner_deterministic_executors", llm_client=ollama_adapter)
            res_ollama = orch_ollama.process_claim("C-7781", self.c7781_docs)
            self.assertEqual(res_ollama["provisional_payout"], 63000.0)
            self.assertEqual(res_ollama["recommended_action"], res_mock["recommended_action"])
            self.assertEqual(res_ollama["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)

            # Non-Ollama client without .config safely skips unload_ollama_model when ocr_backend != tesseract
            fail_client = _MinimalProtocolClient(
                lambda **_: {
                    "ok": False,
                    "error_type": "provider_error",
                    "error_message": "simulated failure",
                    "telemetry": {"attempts": 1},
                }
            )
            with (
                mock.patch("suraksha_claim_processor.orchestrator.unload_ollama_model") as m_unload,
                mock.patch(
                    "suraksha_claim_processor.orchestrator.ingest_claim_package",
                    return_value={
                        "documents": [],
                        "document_count": 0,
                        "missing_documents": [],
                        "duplicate_documents": [],
                        "consistency_issues": [],
                        "mean_ocr_confidence": None,
                        "ocr_confidence_available": False,
                    },
                ),
            ):
                orch_non_ollama = AgentOrchestrator(
                    mode="qwen_planner_deterministic_executors",
                    llm_client=fail_client,
                    ocr_backend="glm_ocr_with_tesseract_fallback",
                )
                # Populate 1 prior call log entry so the pre-OCR unload branch evaluates
                fail_client.chat_json(claim_id="C-7781", agent_name="pre", system_prompt="s", user_prompt="u", schema={})
                esc = orch_non_ollama.process_claim("C-7781", self.c7781_docs)
                self.assertFalse(m_unload.called)
                self.assertEqual(esc["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
                self.assertEqual(esc["provisional_payout"], 0.0)
                self.assertEqual(esc["recommended_action"], "RECOMMEND_ESCALATION")


if __name__ == "__main__":
    unittest.main()
