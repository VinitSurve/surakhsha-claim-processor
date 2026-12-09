"""Offline mocked tests for GeminiJsonAdapter, GroqJsonAdapter, schema prep, errors, and telemetry."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

import httpx
import groq
from google.genai import errors as genai_errors

from suraksha_claim_processor.agent_schemas import (
    DOCUMENT_INTERPRETATION_SCHEMA,
    FRAUD_AGENT_SCHEMA,
    MEDICAL_AGENT_SCHEMA,
    PLANNER_PLAN_SCHEMA,
    PLANNER_REPLAN_SCHEMA,
    POLICY_AGENT_SCHEMA,
)
from suraksha_claim_processor.llm import ProviderRegistry, RouterConfig, RoutedLLMClient, CloudPrivacyPolicy, PrivacyRequestContext, StructuredJsonClient
from suraksha_claim_processor.llm.credentials import (
    APIKeyManager,
    InMemorySecretStore,
    KeyHealthStatus,
    KeyHealthTracker,
    QuotaDomainTracker,
)
from suraksha_claim_processor.llm.providers.groq import DEFAULT_GROQ_AGENT_MAX_COMPLETION_TOKENS
from suraksha_claim_processor.llm.providers import (
    GeminiConfig,
    GeminiJsonAdapter,
    GroqConfig,
    GroqJsonAdapter,
    OllamaJsonAdapter,
    ProviderErrorCategory,
    classify_provider_exception,
    prepare_gemini_json_schema,
    prepare_groq_json_schema,
)
from suraksha_claim_processor.llm_client import OllamaConfig
from suraksha_claim_processor.orchestrator import AgentOrchestrator
from suraksha_claim_processor.qwen_agents import QwenPlannerAgent


def _valid_plan_dict(claim_id: str = "SYNTH-001") -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "plan_rationale": "Standard synthetic 5-task DAG plan",
        "missing_information": [],
        "replan_needed": False,
        "replan_reason": "",
        "tasks": [
            {
                "task_id": "TASK-001",
                "executor": "document_extraction",
                "expected_output": "structured_claim_data",
                "depends_on": [],
                "success_check": "Extracted required fields",
                "failure_handling": "Escalate missing documents",
            },
            {
                "task_id": "TASK-002",
                "executor": "policy_check",
                "expected_output": "policy_validation",
                "depends_on": ["TASK-001"],
                "success_check": "Policy validated",
                "failure_handling": "Escalate policy issues",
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
                "success_check": "Fraud indicators scored",
                "failure_handling": "Escalate high risk",
            },
            {
                "task_id": "TASK-005",
                "executor": "payout_calculator",
                "expected_output": "provisional_payout",
                "depends_on": ["TASK-002", "TASK-003"],
                "success_check": "Payout computed",
                "failure_handling": "Hold for human officer",
            },
        ],
    }


def _valid_replan_dict() -> dict[str, Any]:
    return {
        "action": "finalize_pending_human_decision",
        "replan_reason": "All checks complete for officer review",
        "tasks_to_rerun": [],
        "escalation_notes": [],
    }


def _valid_doc_dict(claim_id: str = "SYNTH-001") -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "classifications": [
            {"filename": "synthetic_bill.pdf", "document_type": "hospital_bill", "evidence_quote": "Bill Total"}
        ],
        "missing_documents": [],
        "duplicate_documents": [],
        "extracted_fields": {
            "claim_id": claim_id,
            "patient_id": None,
            "policy_id": "POL-SYNTH-1",
            "hospital_name": "General Clinic",
            "admission_date": "2026-01-01",
            "discharge_date": "2026-01-03",
            "stay_days": 2,
            "room_rent_per_day": 4000.0,
            "doctor_nursing": 10000.0,
            "medicines": 5000.0,
            "consumables": None,
            "printed_bill_total": 23000.0,
            "diagnosis_codes": ["J18.9"],
            "procedure_codes": ["PROC-01"],
        },
        "inconsistencies": [],
        "uncertainties": [],
    }


def _valid_policy_dict() -> dict[str, Any]:
    return {
        "policy_status": "active",
        "policy_valid": True,
        "room_rent_limit": 5000.0,
        "co_payment_pct": None,
        "consumables_covered": False,
        "exclusions": [],
        "waiting_periods": [],
        "conflicts_detected": [],
        "missing_policy_terms": [],
        "evidence": [{"clause": "Room limit", "quote": "5000 daily"}],
    }


def _valid_medical_dict() -> dict[str, Any]:
    return {
        "diagnosis_codes": ["J18.9"],
        "procedure_codes": ["PROC-01"],
        "syntactically_valid_codes": ["J18.9", "PROC-01"],
        "unsupported_or_invalid_codes": [],
        "policy_coverage_conflicts": [],
        "uncertain_mappings": [],
        "requires_human_review": False,
        "basis_explanation": "Synthetic test codes match catalog.",
    }


def _valid_fraud_dict() -> dict[str, Any]:
    return {
        "fraud_risk_level": "low",
        "risk_score": 0.1,
        "observed_indicators": [],
        "uncertainty_notes": [],
        "requires_human_review": False,
        "confirmed_fraud": False,
    }


def _make_fake_gemini_client(
    *,
    response_text: str | None = None,
    usage: tuple[int | None, int | None, int | None] = (120, 45, 165),
    finish_reason: str | None = "STOP",
    exc: BaseException | None = None,
    model_exists: bool = True,
) -> Any:
    recorded_calls: list[dict[str, Any]] = []

    class _FakeModels:
        def get(self, *, model: str) -> Any:
            return {"name": model} if model_exists else None

        def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            recorded_calls.append({"model": model, "contents": contents, "config": config})
            if exc is not None:
                raise exc
            p_tok, c_tok, t_tok = usage
            usage_obj = (
                SimpleNamespace(
                    prompt_token_count=p_tok,
                    candidates_token_count=c_tok,
                    total_token_count=t_tok,
                )
                if any(v is not None for v in usage)
                else None
            )
            return SimpleNamespace(
                text=response_text,
                candidates=[SimpleNamespace(finish_reason=finish_reason)] if finish_reason is not None else [],
                usage_metadata=usage_obj,
            )

    return SimpleNamespace(models=_FakeModels(), recorded_calls=recorded_calls)


def _make_fake_groq_client(
    *,
    content: str | None = None,
    usage: tuple[int | None, int | None, int | None] = (90, 35, 125),
    finish_reason: str | None = "stop",
    exc: BaseException | None = None,
    model_exists: bool = True,
) -> Any:
    recorded_calls: list[dict[str, Any]] = []

    class _FakeCompletions:
        def create(self, **kwargs: Any) -> Any:
            recorded_calls.append(dict(kwargs))
            if exc is not None:
                raise exc
            p_tok, c_tok, t_tok = usage
            usage_obj = (
                SimpleNamespace(
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    total_tokens=t_tok,
                )
                if any(v is not None for v in usage)
                else None
            )
            choice = SimpleNamespace(
                message=SimpleNamespace(content=content),
                finish_reason=finish_reason,
            )
            return SimpleNamespace(choices=[choice], usage=usage_obj)

    class _FakeModels:
        def retrieve(self, model: str) -> Any:
            return {"id": model} if model_exists else None

    return SimpleNamespace(
        chat=SimpleNamespace(completions=_FakeCompletions()),
        models=_FakeModels(),
        recorded_calls=recorded_calls,
    )


class TestGeminiAndGroqAdaptersOffline(unittest.TestCase):
    """Comprehensive mocked unit tests covering Gemini, Groq, schemas, errors, telemetry, and credentials."""

    def _setup_credentials(self) -> tuple[APIKeyManager, str, str, str, str]:
        store = InMemorySecretStore()
        manager = APIKeyManager(secret_store=store)
        g1 = manager.register_credential(
            provider="gemini",
            alias="gem-primary",
            secret_reference="memory://gem-1",
            quota_domain="gcp-project:test-alpha",
            secret_value="AIzaFakeTestGeminiSecret0001",
        )
        g2 = manager.register_credential(
            provider="gemini",
            alias="gem-backup",
            secret_reference="memory://gem-2",
            quota_domain="gcp-project:test-beta",
            secret_value="AIzaFakeTestGeminiSecret0002",
        )
        q1 = manager.register_credential(
            provider="groq",
            alias="groq-primary",
            secret_reference="memory://groq-1",
            quota_domain="groq-org:test-alpha",
            secret_value="gsk_FakeTestGroqSecret0001",
        )
        q2 = manager.register_credential(
            provider="groq",
            alias="groq-backup",
            secret_reference="memory://groq-2",
            quota_domain="groq-org:test-beta",
            secret_value="gsk_FakeTestGroqSecret0002",
        )
        return manager, g1.credential_id, g2.credential_id, q1.credential_id, q2.credential_id

    # ------------------------------------------------------------------
    # Gemini 18 Scenarios
    # ------------------------------------------------------------------

    def test_gemini_success_prompts_model_timeout_and_usage(self) -> None:
        manager, g1, _, _, _ = self._setup_credentials()
        seen_keys: list[str | None] = []
        fake_client = _make_fake_gemini_client(
            response_text=json.dumps(_valid_plan_dict("SYNTH-001")),
            usage=(210, 88, 298),
            finish_reason="STOP",
        )

        def factory(*, api_key: str | None, config: GeminiConfig) -> Any:
            seen_keys.append(api_key)
            return fake_client

        cfg = GeminiConfig(model="gemini-3.8-flash", timeout_seconds=18.5, temperature=0.0, top_p=0.9)
        adapter = GeminiJsonAdapter(cfg, credential_id=g1, key_manager=manager, client_factory=factory)

        # Verify default SDK client builder applies ms timeout and disables automatic retries cleanly
        default_sdk = adapter._build_default_client("dummy-key-offline-only")
        self.assertEqual(default_sdk._api_client._http_options.timeout, 18500)
        self.assertEqual(default_sdk._api_client._http_options.retry_options.attempts, 1)

        orig_schema_snapshot = copy.deepcopy(PLANNER_PLAN_SCHEMA)
        res = adapter.chat_json(
            claim_id="SYNTH-001",
            agent_name="qwen_planner",
            system_prompt="System instruction text",
            user_prompt="User claim JSON payload",
            schema=PLANNER_PLAN_SCHEMA,
        )
        # Original authoritative schema must remain untouched
        self.assertEqual(PLANNER_PLAN_SCHEMA, orig_schema_snapshot)

        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["claim_id"], "SYNTH-001")
        self.assertEqual(seen_keys, ["AIzaFakeTestGeminiSecret0001"])

        call = fake_client.recorded_calls[0]
        self.assertEqual(call["model"], "gemini-3.8-flash")
        self.assertEqual(call["contents"], "User claim JSON payload")
        self.assertEqual(call["config"].system_instruction, "System instruction text")
        self.assertEqual(call["config"].response_mime_type, "application/json")
        self.assertEqual(call["config"].temperature, 0.0)
        self.assertIn("minLength", res["telemetry"]["stripped_schema_keywords"])

        telem = res["telemetry"]
        self.assertEqual(telem["provider"], "gemini")
        self.assertEqual(telem["model"], "gemini-3.8-flash")
        self.assertEqual(telem["claim_id"], "SYNTH-001")
        self.assertEqual(telem["agent_name"], "qwen_planner")
        self.assertTrue(telem["success"])
        self.assertEqual(telem["prompt_tokens"], 210)
        self.assertEqual(telem["completion_tokens"], 88)
        self.assertEqual(telem["total_tokens"], 298)
        self.assertEqual(telem["finish_reason"], "STOP")
        self.assertIsNone(telem["error_category"])

        # Unavailable metrics remain None rather than being fabricated
        fake_no_usage = _make_fake_gemini_client(
            response_text=json.dumps(_valid_plan_dict("SYNTH-002")),
            usage=(None, None, None),
            finish_reason=None,
        )
        custom_adapter = GeminiJsonAdapter(
            GeminiConfig(model="gemini-3.5-flash-lite"),
            client=fake_no_usage,
        )
        res2 = custom_adapter.chat_json(
            claim_id="SYNTH-002",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["telemetry"]["model"], "gemini-3.5-flash-lite")
        self.assertIsNone(res2["telemetry"]["prompt_tokens"])
        self.assertIsNone(res2["telemetry"]["completion_tokens"])
        self.assertIsNone(res2["telemetry"]["total_tokens"])
        self.assertIsNone(res2["telemetry"]["finish_reason"])

    def test_gemini_json_and_original_schema_validation_failures(self) -> None:
        manager, g1, _, _, _ = self._setup_credentials()

        # Malformed JSON & empty output (never repaired)
        for bad_text in ("{not: json", "", "   ", '{"unterminated": [1, 2}'):
            adapter = GeminiJsonAdapter(
                credential_id=g1,
                key_manager=manager,
                client=_make_fake_gemini_client(response_text=bad_text),
            )
            res = adapter.chat_json(
                claim_id="SYNTH-ERR",
                agent_name="planner",
                system_prompt="s",
                user_prompt="u",
                schema=PLANNER_PLAN_SCHEMA,
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_type"], ProviderErrorCategory.INVALID_JSON.value)

        # Missing required field
        missing_req = _valid_plan_dict("SYNTH-001")
        missing_req.pop("tasks")
        # Invalid enum value
        bad_enum = _valid_plan_dict("SYNTH-001")
        bad_enum["tasks"][0]["executor"] = "invented_executor"
        # Empty string violating original minLength=1 (even though stripped on wire)
        bad_minlen = _valid_plan_dict("SYNTH-001")
        bad_minlen["plan_rationale"] = ""
        # Array output (non-object JSON)
        for label, payload in (
            ("missing_req", json.dumps(missing_req)),
            ("bad_enum", json.dumps(bad_enum)),
            ("min_length_local", json.dumps(bad_minlen)),
            ("non_object", json.dumps([1, 2, 3])),
        ):
            adapter = GeminiJsonAdapter(
                credential_id=g1,
                key_manager=manager,
                client=_make_fake_gemini_client(response_text=payload),
            )
            res = adapter.chat_json(
                claim_id="SYNTH-SCH",
                agent_name="planner",
                system_prompt="s",
                user_prompt="u",
                schema=PLANNER_PLAN_SCHEMA,
            )
            self.assertFalse(res["ok"], msg=label)
            self.assertEqual(res["error_type"], ProviderErrorCategory.SCHEMA_VALIDATION_ERROR.value, msg=label)

        # Null and numeric field handling cleanly preserved across DOCUMENT & POLICY schemas
        doc_adapter = GeminiJsonAdapter(
            client=_make_fake_gemini_client(response_text=json.dumps(_valid_doc_dict("SYNTH-DOC")))
        )
        doc_res = doc_adapter.chat_json(
            claim_id="SYNTH-DOC",
            agent_name="doc_agent",
            system_prompt="s",
            user_prompt="u",
            schema=DOCUMENT_INTERPRETATION_SCHEMA,
        )
        self.assertTrue(doc_res["ok"])
        self.assertIsNone(doc_res["data"]["extracted_fields"]["consumables"])
        self.assertEqual(doc_res["data"]["extracted_fields"]["stay_days"], 2)

        pol_adapter = GeminiJsonAdapter(
            client=_make_fake_gemini_client(response_text=json.dumps(_valid_policy_dict()))
        )
        pol_res = pol_adapter.chat_json(
            claim_id="SYNTH-POL",
            agent_name="pol_agent",
            system_prompt="s",
            user_prompt="u",
            schema=POLICY_AGENT_SCHEMA,
        )
        self.assertTrue(pol_res["ok"])
        self.assertIsNone(pol_res["data"]["co_payment_pct"])
        self.assertEqual(pol_res["data"]["room_rent_limit"], 5000.0)

    def test_gemini_error_normalization_secret_redaction_and_availability(self) -> None:
        manager, g1, _, _, _ = self._setup_credentials()
        health = KeyHealthTracker()
        quotas = QuotaDomainTracker()
        secret = "AIzaFakeTestGeminiSecret0001"

        cases = (
            (
                "auth_401",
                genai_errors.ClientError(401, {"error": {"code": 401, "message": f"Invalid key {secret}", "status": "UNAUTHENTICATED"}}),
                ProviderErrorCategory.AUTH_ERROR,
            ),
            (
                "auth_400_key_invalid",
                genai_errors.ClientError(400, {"error": {"code": 400, "message": "API key not valid (API_KEY_INVALID)", "status": "INVALID_ARGUMENT"}}),
                ProviderErrorCategory.AUTH_ERROR,
            ),
            (
                "rate_limit_429",
                genai_errors.ClientError(429, {"error": {"code": 429, "message": "Too many requests per minute", "status": "RESOURCE_EXHAUSTED"}}),
                ProviderErrorCategory.RATE_LIMIT,
            ),
            (
                "quota_429",
                genai_errors.ClientError(429, {"error": {"code": 429, "message": "Quota exceeded for quota metric", "status": "RESOURCE_EXHAUSTED"}}),
                ProviderErrorCategory.QUOTA_EXHAUSTED,
            ),
            (
                "timeout",
                TimeoutError(f"Request timed out with bearer {secret}"),
                ProviderErrorCategory.NETWORK_TIMEOUT,
            ),
            (
                "server_503",
                genai_errors.ServerError(503, {"error": {"code": 503, "message": "Service unavailable", "status": "UNAVAILABLE"}}),
                ProviderErrorCategory.TRANSIENT_SERVER_ERROR,
            ),
            (
                "invalid_model_404",
                genai_errors.ClientError(404, {"error": {"code": 404, "message": "Model not found for API version", "status": "NOT_FOUND"}}),
                ProviderErrorCategory.INVALID_MODEL,
            ),
            (
                "invalid_request_400",
                genai_errors.ClientError(400, {"error": {"code": 400, "message": "Invalid schema argument", "status": "INVALID_ARGUMENT"}}),
                ProviderErrorCategory.INVALID_REQUEST,
            ),
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            log_file = Path(tmpdir) / "gemini_calls.jsonl"
            for label, exc, expected in cases:
                # Fresh trackers per case so earlier AUTH_ERROR doesn't block subsequent mock assertions
                h = KeyHealthTracker()
                q = QuotaDomainTracker()
                adapter = GeminiJsonAdapter(
                    credential_id=g1,
                    key_manager=manager,
                    health_tracker=h,
                    quota_tracker=q,
                    client=_make_fake_gemini_client(exc=exc),
                    log_path=log_file,
                )
                res = adapter.chat_json(
                    claim_id=f"SYNTH-{label}",
                    agent_name="planner",
                    system_prompt="s",
                    user_prompt="u",
                    schema=PLANNER_PLAN_SCHEMA,
                )
                self.assertFalse(res["ok"], msg=label)
                self.assertEqual(res["error_type"], expected.value, msg=label)
                self.assertEqual(res["telemetry"]["error_category"], expected.value, msg=label)
                self.assertNotIn(secret, res["error_message"], msg=label)
                self.assertNotIn(secret, repr(adapter), msg=label)
                self.assertNotIn(secret, json.dumps(adapter.get_call_logs()), msg=label)
                if expected == ProviderErrorCategory.QUOTA_EXHAUSTED:
                    self.assertFalse(q.is_domain_eligible("gcp-project:test-alpha"))
                if expected == ProviderErrorCategory.AUTH_ERROR:
                    self.assertEqual(h.get_snapshot(g1).status, KeyHealthStatus.QUARANTINED)

            # Verify availability check & log file omits secret
            avail_ok = GeminiJsonAdapter(
                credential_id=g1,
                key_manager=manager,
                client=_make_fake_gemini_client(model_exists=True),
            ).check_availability()
            self.assertTrue(avail_ok["reachable"])
            self.assertTrue(avail_ok["model_present"])
            self.assertNotIn(secret, log_file.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------
    # Groq 18 Scenarios
    # ------------------------------------------------------------------

    def test_groq_success_prompts_model_timeout_and_usage(self) -> None:
        manager, _, _, q1, _ = self._setup_credentials()
        seen_keys: list[str | None] = []
        fake_client = _make_fake_groq_client(
            content=json.dumps(_valid_plan_dict("SYNTH-GRQ-1")),
            usage=(140, 62, 202),
            finish_reason="stop",
        )

        def factory(*, api_key: str | None, config: GroqConfig) -> Any:
            seen_keys.append(api_key)
            return fake_client

        cfg = GroqConfig(model="openai/gpt-oss-120b", timeout_seconds=12.5, strict_schema=True)
        adapter = GroqJsonAdapter(cfg, credential_id=q1, key_manager=manager, client_factory=factory)

        # Verify default SDK client builder configures timeout (seconds) & max_retries=0
        default_sdk = adapter._build_default_client("dummy-groq-offline-only")
        self.assertEqual(default_sdk.timeout, 12.5)
        self.assertEqual(default_sdk.max_retries, 0)

        orig_schema_snapshot = copy.deepcopy(PLANNER_PLAN_SCHEMA)
        res = adapter.chat_json(
            claim_id="SYNTH-GRQ-1",
            agent_name="qwen_planner",
            system_prompt="Groq system prompt",
            user_prompt="Groq user prompt",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertEqual(PLANNER_PLAN_SCHEMA, orig_schema_snapshot)

        self.assertTrue(res["ok"])
        self.assertEqual(res["data"]["claim_id"], "SYNTH-GRQ-1")
        self.assertEqual(seen_keys, ["gsk_FakeTestGroqSecret0001"])

        call = fake_client.recorded_calls[0]
        self.assertEqual(call["model"], "openai/gpt-oss-120b")
        self.assertEqual(call["timeout"], 12.5)
        self.assertEqual(
            call["messages"],
            [
                {"role": "system", "content": "Groq system prompt"},
                {"role": "user", "content": "Groq user prompt"},
            ],
        )
        self.assertEqual(call["response_format"]["type"], "json_schema")
        self.assertTrue(call["response_format"]["json_schema"]["strict"])
        self.assertEqual(call["response_format"]["json_schema"]["name"], "qwen_planner")
        self.assertIn("minLength", res["telemetry"]["stripped_schema_keywords"])
        self.assertIn("maxItems", res["telemetry"]["stripped_schema_keywords"])

        telem = res["telemetry"]
        self.assertEqual(telem["provider"], "groq")
        self.assertEqual(telem["model"], "openai/gpt-oss-120b")
        self.assertEqual(telem["prompt_tokens"], 140)
        self.assertEqual(telem["completion_tokens"], 62)
        self.assertEqual(telem["total_tokens"], 202)
        self.assertEqual(telem["finish_reason"], "stop")

        # Unavailable usage stays None (never fabricated)
        no_usage_adapter = GroqJsonAdapter(
            GroqConfig(model="openai/gpt-oss-20b"),
            client=_make_fake_groq_client(
                content=json.dumps(_valid_plan_dict("SYNTH-GRQ-2")),
                usage=(None, None, None),
                finish_reason=None,
            ),
        )
        res2 = no_usage_adapter.chat_json(
            claim_id="SYNTH-GRQ-2",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["telemetry"]["model"], "openai/gpt-oss-20b")
        self.assertIsNone(res2["telemetry"]["prompt_tokens"])
        self.assertIsNone(res2["telemetry"]["completion_tokens"])
        self.assertIsNone(res2["telemetry"]["total_tokens"])
        self.assertIsNone(res2["telemetry"]["finish_reason"])

    def test_groq_json_and_original_schema_validation_failures(self) -> None:
        manager, _, _, q1, _ = self._setup_credentials()

        for bad_text in ("not valid json", "", "   "):
            adapter = GroqJsonAdapter(
                credential_id=q1,
                key_manager=manager,
                client=_make_fake_groq_client(content=bad_text),
            )
            res = adapter.chat_json(
                claim_id="SYNTH-GRQ-BAD",
                agent_name="planner",
                system_prompt="s",
                user_prompt="u",
                schema=PLANNER_PLAN_SCHEMA,
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_type"], ProviderErrorCategory.INVALID_JSON.value)

        missing_req = _valid_plan_dict("SYNTH-1")
        missing_req.pop("claim_id")
        bad_enum = _valid_plan_dict("SYNTH-1")
        bad_enum["tasks"][0]["executor"] = "invalid_exec"
        too_many_items = _valid_plan_dict("SYNTH-1")
        too_many_items["missing_information"] = ["1", "2", "3", "4", "5", "6", "7"]
        out_of_bounds_fraud = _valid_fraud_dict()
        out_of_bounds_fraud["risk_score"] = 1.5

        for label, sch, payload in (
            ("missing_req", PLANNER_PLAN_SCHEMA, json.dumps(missing_req)),
            ("bad_enum", PLANNER_PLAN_SCHEMA, json.dumps(bad_enum)),
            ("max_items_local", PLANNER_PLAN_SCHEMA, json.dumps(too_many_items)),
            ("maximum_local", FRAUD_AGENT_SCHEMA, json.dumps(out_of_bounds_fraud)),
        ):
            adapter = GroqJsonAdapter(
                credential_id=q1,
                key_manager=manager,
                client=_make_fake_groq_client(content=payload),
            )
            res = adapter.chat_json(
                claim_id="SYNTH-SCH",
                agent_name="agent",
                system_prompt="s",
                user_prompt="u",
                schema=sch,
            )
            self.assertFalse(res["ok"], msg=label)
            self.assertEqual(res["error_type"], ProviderErrorCategory.SCHEMA_VALIDATION_ERROR.value, msg=label)

        # Nullable and numeric handling preserved
        doc_res = GroqJsonAdapter(
            client=_make_fake_groq_client(content=json.dumps(_valid_doc_dict("SYNTH-DOC")))
        ).chat_json(
            claim_id="SYNTH-DOC",
            agent_name="doc_agent",
            system_prompt="s",
            user_prompt="u",
            schema=DOCUMENT_INTERPRETATION_SCHEMA,
        )
        self.assertTrue(doc_res["ok"])
        self.assertIsNone(doc_res["data"]["extracted_fields"]["patient_id"])
        self.assertEqual(doc_res["data"]["extracted_fields"]["printed_bill_total"], 23000.0)

    def test_groq_error_normalization_secret_redaction_and_availability(self) -> None:
        manager, _, _, q1, _ = self._setup_credentials()
        secret = "gsk_FakeTestGroqSecret0001"
        req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")

        cases = (
            (
                "auth_401",
                groq.AuthenticationError(f"Invalid key {secret}", response=httpx.Response(401, request=req), body=None),
                ProviderErrorCategory.AUTH_ERROR,
            ),
            (
                "rate_limit_429",
                groq.RateLimitError("Rate limit exceeded", response=httpx.Response(429, request=req), body=None),
                ProviderErrorCategory.RATE_LIMIT,
            ),
            (
                "quota_429",
                groq.RateLimitError("insufficient_quota: credit exhausted", response=httpx.Response(429, request=req), body={"error": {"code": "insufficient_quota"}}),
                ProviderErrorCategory.QUOTA_EXHAUSTED,
            ),
            (
                "timeout",
                groq.APITimeoutError(request=req),
                ProviderErrorCategory.NETWORK_TIMEOUT,
            ),
            (
                "server_503",
                groq.InternalServerError("Upstream error", response=httpx.Response(503, request=req), body=None),
                ProviderErrorCategory.TRANSIENT_SERVER_ERROR,
            ),
            (
                "connection_drop",
                groq.APIConnectionError(message="Connection reset", request=req),
                ProviderErrorCategory.TRANSIENT_SERVER_ERROR,
            ),
            (
                "invalid_model_404",
                groq.NotFoundError("model_not_found: bad model", response=httpx.Response(404, request=req), body=None),
                ProviderErrorCategory.INVALID_MODEL,
            ),
            (
                "invalid_request_400",
                groq.BadRequestError("Invalid schema parameter", response=httpx.Response(400, request=req), body=None),
                ProviderErrorCategory.INVALID_REQUEST,
            ),
        )

        for label, exc, expected in cases:
            h = KeyHealthTracker()
            q = QuotaDomainTracker()
            adapter = GroqJsonAdapter(
                credential_id=q1,
                key_manager=manager,
                health_tracker=h,
                quota_tracker=q,
                client=_make_fake_groq_client(exc=exc),
            )
            res = adapter.chat_json(
                claim_id=f"SYNTH-{label}",
                agent_name="planner",
                system_prompt="s",
                user_prompt="u",
                schema=PLANNER_PLAN_SCHEMA,
            )
            self.assertFalse(res["ok"], msg=label)
            self.assertEqual(res["error_type"], expected.value, msg=label)
            self.assertNotIn(secret, res["error_message"], msg=label)
            self.assertNotIn(secret, repr(adapter), msg=label)
            self.assertNotIn(secret, json.dumps(adapter.get_call_logs()), msg=label)
            if expected == ProviderErrorCategory.QUOTA_EXHAUSTED:
                self.assertFalse(q.is_domain_eligible("groq-org:test-alpha"))
            if expected == ProviderErrorCategory.AUTH_ERROR:
                self.assertEqual(h.get_snapshot(q1).status, KeyHealthStatus.QUARANTINED)

        avail = GroqJsonAdapter(
            credential_id=q1,
            key_manager=manager,
            client=_make_fake_groq_client(model_exists=True),
        ).check_availability()
        self.assertTrue(avail["reachable"])
        self.assertTrue(avail["model_present"])

    # ------------------------------------------------------------------
    # Shared compatibility, anti-routing & isolation tests (1-12)
    # ------------------------------------------------------------------

    def test_protocol_all_schemas_and_agent_compatibility(self) -> None:
        schemas_and_payloads = (
            (PLANNER_PLAN_SCHEMA, _valid_plan_dict("SYNTH-ALL")),
            (PLANNER_REPLAN_SCHEMA, _valid_replan_dict()),
            (DOCUMENT_INTERPRETATION_SCHEMA, _valid_doc_dict("SYNTH-ALL")),
            (POLICY_AGENT_SCHEMA, _valid_policy_dict()),
            (MEDICAL_AGENT_SCHEMA, _valid_medical_dict()),
            (FRAUD_AGENT_SCHEMA, _valid_fraud_dict()),
        )
        for idx, (schema, payload) in enumerate(schemas_and_payloads):
            txt = json.dumps(payload)
            g_adapter = GeminiJsonAdapter(client=_make_fake_gemini_client(response_text=txt))
            q_adapter = GroqJsonAdapter(client=_make_fake_groq_client(content=txt))
            self.assertIsInstance(g_adapter, StructuredJsonClient)
            self.assertIsInstance(q_adapter, StructuredJsonClient)

            g_res = g_adapter.chat_json(
                claim_id="SYNTH-ALL",
                agent_name=f"agent_{idx}",
                system_prompt="sys",
                user_prompt="usr",
                schema=schema,
            )
            q_res = q_adapter.chat_json(
                claim_id="SYNTH-ALL",
                agent_name=f"agent_{idx}",
                system_prompt="sys",
                user_prompt="usr",
                schema=schema,
            )
            self.assertTrue(g_res["ok"], msg=idx)
            self.assertTrue(q_res["ok"], msg=idx)
            self.assertEqual(g_res["data"], payload)
            self.assertEqual(q_res["data"], payload)

        # Integration with QwenPlannerAgent & AgentOrchestrator works through StructuredJsonClient
        plan_txt = json.dumps(_valid_plan_dict("SYNTH-PLAN"))
        gem_adapter = GeminiJsonAdapter(client=_make_fake_gemini_client(response_text=plan_txt))
        grq_adapter = GroqJsonAdapter(client=_make_fake_groq_client(content=plan_txt))
        gem_planner = QwenPlannerAgent(gem_adapter)
        grq_planner = QwenPlannerAgent(grq_adapter)
        self.assertTrue(gem_planner.create_plan("SYNTH-PLAN", available_files=["synthetic_bill.pdf"])["ok"])
        self.assertTrue(grq_planner.create_plan("SYNTH-PLAN", available_files=["synthetic_bill.pdf"])["ok"])
        self.assertIs(AgentOrchestrator(llm_client=gem_adapter).client, gem_adapter)
        self.assertIs(AgentOrchestrator(llm_client=grq_adapter).client, grq_adapter)

    def test_adapters_use_api_key_manager_never_env_never_rotate_or_failover(self) -> None:
        manager, g1, g2, q1, q2 = self._setup_credentials()

        # Verify adapters never read os.environ directly even when cloud env vars exist
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "wrong-env-key", "GROQ_API_KEY": "wrong-env-key"}):
            seen_g: list[str | None] = []
            seen_q: list[str | None] = []
            gem = GeminiJsonAdapter(
                credential_id=g1,
                key_manager=manager,
                client_factory=lambda *, api_key, config: (
                    seen_g.append(api_key) or _make_fake_gemini_client(exc=TimeoutError("simulated rate/timeout"))
                ),
            )
            grq = GroqJsonAdapter(
                credential_id=q1,
                key_manager=manager,
                client_factory=lambda *, api_key, config: (
                    seen_q.append(api_key)
                    or _make_fake_groq_client(
                        exc=groq.RateLimitError(
                            "429",
                            response=httpx.Response(429, request=httpx.Request("POST", "https://api.groq.com")),
                            body=None,
                        )
                    )
                ),
            )

            # No key rotation to g2/q2 and no provider failover occurs
            g_fail = gem.chat_json(
                claim_id="SYNTH-NO-ROT",
                agent_name="planner",
                system_prompt="s",
                user_prompt="u",
                schema=PLANNER_PLAN_SCHEMA,
            )
            q_fail = grq.chat_json(
                claim_id="SYNTH-NO-ROT",
                agent_name="planner",
                system_prompt="s",
                user_prompt="u",
                schema=PLANNER_PLAN_SCHEMA,
            )
            self.assertFalse(g_fail["ok"])
            self.assertEqual(g_fail["error_type"], ProviderErrorCategory.NETWORK_TIMEOUT.value)
            self.assertEqual(seen_g, ["AIzaFakeTestGeminiSecret0001"])
            self.assertEqual(q_fail["error_type"], ProviderErrorCategory.RATE_LIMIT.value)
            self.assertEqual(seen_q, ["gsk_FakeTestGroqSecret0001"])

            # Verify neither secret is stored on adapter instance state
            self.assertNotIn("AIzaFakeTestGeminiSecret0001", repr(gem.__dict__))
            self.assertNotIn("gsk_FakeTestGroqSecret0001", repr(grq.__dict__))

        # Disabled credentials cannot invoke SDK factory
        manager.disable_credential(g2)
        manager.disable_credential(q2)
        factory_called = {"count": 0}

        def guarded_factory(**_: Any) -> Any:
            factory_called["count"] += 1
            return _make_fake_gemini_client()

        disabled_gem = GeminiJsonAdapter(credential_id=g2, key_manager=manager, client_factory=guarded_factory)
        disabled_grq = GroqJsonAdapter(credential_id=q2, key_manager=manager, client_factory=guarded_factory)
        self.assertEqual(disabled_gem.chat_json(claim_id="C1", agent_name="p", system_prompt="s", user_prompt="u", schema=PLANNER_PLAN_SCHEMA)["error_type"], "AUTH_ERROR")
        self.assertEqual(disabled_grq.chat_json(claim_id="C1", agent_name="p", system_prompt="s", user_prompt="u", schema=PLANNER_PLAN_SCHEMA)["error_type"], "AUTH_ERROR")
        self.assertEqual(factory_called["count"], 0)

        # Invalid JSON / schema validation must NOT penalize credential health
        health = KeyHealthTracker()
        bad_json_gem = GeminiJsonAdapter(
            credential_id=g1,
            key_manager=manager,
            health_tracker=health,
            client=_make_fake_gemini_client(response_text="{bad json"),
        )
        res_bad_json = bad_json_gem.chat_json(
            claim_id="C2", agent_name="p", system_prompt="s", user_prompt="u", schema=PLANNER_PLAN_SCHEMA
        )
        self.assertEqual(res_bad_json["error_type"], ProviderErrorCategory.INVALID_JSON.value)
        self.assertEqual(health.get_snapshot(g1).status, KeyHealthStatus.HEALTHY)
        self.assertEqual(health.get_snapshot(g1).failure_count, 0)

        # Schema preparation helpers reject malformed non-strict Groq inputs and preserve Ollama compatibility
        with self.assertRaises(Exception):
            prepare_groq_json_schema({"type": "object", "properties": {"a": {"type": "string"}}}, strict=True)
        gem_prep = prepare_gemini_json_schema(PLANNER_PLAN_SCHEMA)
        self.assertEqual(gem_prep.stripped_keywords, ("minLength",))
        groq_prep = prepare_groq_json_schema(PLANNER_PLAN_SCHEMA, strict=True)
        self.assertEqual(groq_prep.stripped_keywords, ("maxItems", "minItems", "minLength"))
        self.assertEqual(OllamaJsonAdapter().config, OllamaConfig())

        # Classify directly checks unknown error fallback cleanly
        unknown_cat, _ = classify_provider_exception(ValueError("unexpected bug"))
        self.assertEqual(unknown_cat, ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR)

    def test_groq_agent_specific_completion_token_budgets_and_registry_preservation(self) -> None:
        default_cfg = GroqConfig()
        self.assertEqual(default_cfg.resolve_max_completion_tokens("qwen_document_extraction"), 4096)
        self.assertEqual(default_cfg.resolve_max_completion_tokens("qwen_planner"), 2048)
        self.assertEqual(default_cfg.resolve_max_completion_tokens("qwen_policy_check"), 2048)
        self.assertEqual(default_cfg.resolve_max_completion_tokens("qwen_medical_code_check"), 1536)
        self.assertEqual(default_cfg.resolve_max_completion_tokens("qwen_fraud_assessment"), 1536)
        self.assertEqual(default_cfg.resolve_max_completion_tokens("qwen_planner_replan"), 1024)
        self.assertEqual(default_cfg.resolve_max_completion_tokens("unmapped_agent"), 1024)
        self.assertEqual(DEFAULT_GROQ_AGENT_MAX_COMPLETION_TOKENS["qwen_document_extraction"], 4096)

        # Scalar max_completion_tokens override governs when agent_max_completion_tokens is omitted
        scalar_cfg = GroqConfig(max_completion_tokens=512)
        self.assertEqual(scalar_cfg.resolve_max_completion_tokens("qwen_document_extraction"), 512)

        # Explicit per-agent map overrides cleanly
        custom_cfg = GroqConfig(
            max_completion_tokens=900,
            agent_max_completion_tokens={"qwen_document_extraction": 3072},
        )
        self.assertEqual(custom_cfg.resolve_max_completion_tokens("qwen_document_extraction"), 3072)
        self.assertEqual(custom_cfg.resolve_max_completion_tokens("qwen_planner"), 900)

        for bad in (0, -5, True):
            with self.assertRaises(ValueError):
                GroqConfig(max_completion_tokens=bad)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                GroqConfig(agent_max_completion_tokens={"qwen_document_extraction": bad})  # type: ignore[dict-item]

        manager, _, _, q1, _ = self._setup_credentials()
        reg = ProviderRegistry()
        fake_groq = _make_fake_groq_client(content=json.dumps(_valid_doc_dict("SYNTH-BUDGET")), usage=(900, 1450, 2350))
        reg.register("groq", GroqJsonAdapter(custom_cfg, client=fake_groq))
        cred_adapter = reg.get_or_build_credential_adapter("groq", credential_id=q1, key_manager=manager)
        res = cred_adapter.chat_json(
            claim_id="SYNTH-BUDGET",
            agent_name="qwen_document_extraction",
            system_prompt="s",
            user_prompt="u",
            schema=DOCUMENT_INTERPRETATION_SCHEMA,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(fake_groq.recorded_calls[0]["max_completion_tokens"], 3072)
        self.assertEqual(res["telemetry"]["completion_token_budget"], 3072)
        self.assertFalse(res["telemetry"]["truncated"])

    def test_groq_large_document_extraction_and_completion_token_exhaustion_fail_safely(self) -> None:
        manager, _, _, _, _ = self._setup_credentials()

        # 1. Large 5-document extraction JSON (>1,200 completion tokens) succeeds under 4096 budget + Draft 2020-12
        large_doc_payload = {
            "claim_id": "CLM-0073",
            "classifications": [
                {"filename": f"CLM-0073_doc_{i}.pdf", "document_type": dt, "evidence_quote": f"Evidence header {i}"}
                for i, dt in enumerate(
                    ["claim_form", "hospital_bill", "discharge_summary", "prescription_or_lab", "policy_schedule"],
                    start=1,
                )
            ],
            "missing_documents": [],
            "duplicate_documents": [],
            "extracted_fields": {
                "claim_id": "CLM-0073",
                "patient_id": "PAT-1073",
                "policy_id": "SUR-HLT-2025-3073",
                "hospital_name": "Deccan Medicity & Trauma Hospital",
                "admission_date": "2025-05-11",
                "discharge_date": "2025-05-14",
                "stay_days": 3,
                "room_rent_per_day": 7000.0,
                "doctor_nursing": 32400.0,
                "medicines": 17100.0,
                "consumables": 5500.0,
                "printed_bill_total": 76000.0,
                "diagnosis_codes": ["E11.10"],
                "procedure_codes": ["PROC-ENDO-132"],
            },
            "inconsistencies": [
                {
                    "issue_type": f"cross_check_{i}",
                    "documents_involved": ["claim_form.pdf", "hospital_bill.pdf"],
                    "details": f"Detailed reconciliation observation {i} across scanned records.",
                }
                for i in range(4)
            ],
            "uncertainties": ["Lab values faint on page 1"],
        }
        large_client = _make_fake_groq_client(
            content=json.dumps(large_doc_payload),
            usage=(3100, 1580, 4680),
            finish_reason="stop",
        )
        adapter_ok = GroqJsonAdapter(GroqConfig(), client=large_client)
        ok_res = adapter_ok.chat_json(
            claim_id="CLM-0073",
            agent_name="qwen_document_extraction",
            system_prompt="s",
            user_prompt="u",
            schema=DOCUMENT_INTERPRETATION_SCHEMA,
        )
        self.assertTrue(ok_res["ok"], msg=ok_res.get("error_message"))
        self.assertEqual(large_client.recorded_calls[0]["max_completion_tokens"], 4096)
        self.assertEqual(ok_res["telemetry"]["completion_token_budget"], 4096)
        self.assertEqual(ok_res["telemetry"]["completion_tokens"], 1580)
        self.assertFalse(ok_res["telemetry"]["truncated"])
        self.assertEqual(len(ok_res["data"]["classifications"]), 5)

        # 2. Completion-token exhaustion (finish_reason="length") rejects partial/even close JSON WITHOUT parsing
        # Note: pass structurally valid-looking prefix string to prove we reject strictly on finish_reason="length"!
        trunc_adapter = GroqJsonAdapter(
            GroqConfig(),
            client=_make_fake_groq_client(
                content=json.dumps(large_doc_payload),
                usage=(3000, 1024, 4024),
                finish_reason="length",
            ),
        )
        trunc_res = trunc_adapter.chat_json(
            claim_id="CLM-0073",
            agent_name="qwen_document_extraction",
            system_prompt="s",
            user_prompt="u",
            schema=DOCUMENT_INTERPRETATION_SCHEMA,
        )
        self.assertFalse(trunc_res["ok"])
        self.assertEqual(trunc_res["error_type"], ProviderErrorCategory.INVALID_JSON.value)
        self.assertIn("truncated", trunc_res["error_message"].lower())
        self.assertEqual(trunc_res["telemetry"]["finish_reason"], "length")
        self.assertEqual(trunc_res["telemetry"]["completion_token_budget"], 4096)
        self.assertTrue(trunc_res["telemetry"]["truncated"])
        self.assertEqual(trunc_res["telemetry"]["outcome_certainty"], "DEFINITIVE_FAILURE")

        # 3. Groq HTTP 400 json_validate_failed truncation inside RoutedLLMClient fails safely with no key rotation
        req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        groq_400_trunc = groq.BadRequestError(
            "Error code: 400 - {'error': {'message': 'max completion tokens reached before generating a valid document', 'code': 'json_validate_failed', 'failed_generation': '{\"claim_id\":\"CLM-0073\"}'}}",
            response=httpx.Response(400, request=req),
            body={"error": {"code": "json_validate_failed"}},
        )
        called_keys: list[str] = []

        def _trunc_factory(*, credential_id: str, key_manager: APIKeyManager, **_: Any) -> GroqJsonAdapter:
            called_keys.append(credential_id)
            return GroqJsonAdapter(
                GroqConfig(),
                credential_id=credential_id,
                key_manager=key_manager,
                client=_make_fake_groq_client(exc=groq_400_trunc),
            )

        reg_trunc = ProviderRegistry()
        reg_trunc.register("groq", adapter_factory=_trunc_factory)
        routed = RoutedLLMClient(
            registry=reg_trunc,
            config=RouterConfig(
                primary_provider="groq",
                fallback_providers=(),
                privacy_policy=CloudPrivacyPolicy(
                    cloud_routing_enabled=True,
                    local_only=False,
                    allow_synthetic_non_sensitive_cloud=True,
                ),
            ),
            key_manager=manager,
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
        )
        routed_trunc = routed.chat_json(
            claim_id="CLM-0073",
            agent_name="qwen_document_extraction",
            system_prompt="s",
            user_prompt="u",
            schema=DOCUMENT_INTERPRETATION_SCHEMA,
        )
        self.assertFalse(routed_trunc["ok"])
        self.assertEqual(routed_trunc["error_type"], ProviderErrorCategory.INVALID_REQUEST.value)
        self.assertEqual(len(called_keys), 1)
        self.assertTrue(routed_trunc["telemetry"]["truncated"])
        self.assertIsNone(routed_trunc["telemetry"]["finish_reason"])
        self.assertNotIn("data", routed_trunc)

        # 4. Strict Draft 2020-12 post-response validation rejects missing required doc fields & invalid enum
        missing_doc_fields = copy.deepcopy(large_doc_payload)
        missing_doc_fields.pop("uncertainties")
        bad_doc_res = GroqJsonAdapter(
            GroqConfig(),
            client=_make_fake_groq_client(content=json.dumps(missing_doc_fields), finish_reason="stop"),
        ).chat_json(
            claim_id="CLM-0073",
            agent_name="qwen_document_extraction",
            system_prompt="s",
            user_prompt="u",
            schema=DOCUMENT_INTERPRETATION_SCHEMA,
        )
        self.assertFalse(bad_doc_res["ok"])
        self.assertEqual(bad_doc_res["error_type"], ProviderErrorCategory.SCHEMA_VALIDATION_ERROR.value)
        self.assertFalse(bad_doc_res["telemetry"]["truncated"])


if __name__ == "__main__":
    unittest.main()
