"""Offline mocked tests for ProviderRegistry, RoutedLLMClient, privacy gates, failover, and orchestrator integration."""

from __future__ import annotations

import copy
import json
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

from suraksha_claim_processor.agent_schemas import (
    DOCUMENT_INTERPRETATION_SCHEMA,
    FRAUD_AGENT_SCHEMA,
    MEDICAL_AGENT_SCHEMA,
    PLANNER_PLAN_SCHEMA,
    PLANNER_REPLAN_SCHEMA,
    POLICY_AGENT_SCHEMA,
)
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION
from suraksha_claim_processor.llm import (
    CloudPrivacyPolicy,
    MacMemoryCheckResult,
    PrivacyRequestContext,
    ProviderRegistry,
    ProviderRouteConfig,
    RoutedLLMClient,
    RouterConfig,
    StructuredJsonClient,
)
from suraksha_claim_processor.llm.credentials import (
    APIKeyManager,
    CredentialError,
    InMemorySecretStore,
    KeyHealthStatus,
    KeyHealthTracker,
    QuotaDomainTracker,
)
from suraksha_claim_processor.llm.providers import (
    GeminiConfig,
    OllamaJsonAdapter,
    ProviderErrorCategory,
)
from suraksha_claim_processor.llm_client import OllamaConfig
from suraksha_claim_processor.orchestrator import AgentOrchestrator

REPO_ROOT = Path(__file__).resolve().parent.parent


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self._now = float(start)
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self._now

    def advance(self, seconds: float) -> float:
        with self._lock:
            self._now += float(seconds)
            return self._now


class _ScriptedAdapter:
    """Thread-safe fake StructuredJsonClient recording calls without network I/O."""

    def __init__(
        self,
        provider_name: str,
        outcomes: list[dict[str, Any]] | Any,
        *,
        reachable: bool = True,
        model_present: bool = True,
        model: str = "fake-model",
        before_return: Any = None,
    ) -> None:
        self.provider_name = provider_name
        self._outcomes = list(outcomes) if isinstance(outcomes, list) else outcomes
        self.reachable = reachable
        self.model_present = model_present
        self.config = OllamaConfig(model=model) if provider_name == "ollama" else GeminiConfig(model=model)
        self.before_return = before_return
        self._lock = threading.Lock()
        self.calls: list[dict[str, Any]] = []
        self.availability_checks = 0
        self._logs: list[dict[str, Any]] = []

    def check_availability(self) -> dict[str, Any]:
        with self._lock:
            self.availability_checks += 1
        return {
            "reachable": self.reachable,
            "model_present": self.model_present,
            "provider": self.provider_name,
            "model": self.config.model,
        }

    def get_call_logs(self) -> list[dict[str, Any]]:
        with self._lock:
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
        with self._lock:
            idx = len(self.calls)
            self.calls.append(
                {
                    "claim_id": claim_id,
                    "agent_name": agent_name,
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                    "schema": schema,
                }
            )
        if callable(self.before_return):
            self.before_return(claim_id=claim_id, agent_name=agent_name, idx=idx)
        if callable(self._outcomes):
            res = self._outcomes(claim_id=claim_id, agent_name=agent_name, schema=schema, idx=idx)
        elif idx < len(self._outcomes):
            res = copy.deepcopy(self._outcomes[idx])
        else:
            res = copy.deepcopy(self._outcomes[-1])
        with self._lock:
            self._logs.append({"claim_id": claim_id, "agent_name": agent_name, "schema_valid": bool(res.get("ok"))})
        return res


def _ok_resp(data: dict[str, Any], *, model: str = "m1") -> dict[str, Any]:
    return {
        "ok": True,
        "data": data,
        "telemetry": {
            "model": model,
            "prompt_tokens": 50,
            "completion_tokens": 25,
            "total_tokens": 75,
            "prompt_eval_count": 50,
            "eval_count": 25,
        },
    }


def _err_resp(category: str, message: str = "failed") -> dict[str, Any]:
    return {
        "ok": False,
        "error_type": category,
        "error_message": message,
        "telemetry": {"prompt_eval_count": None, "eval_count": None},
    }


def _valid_plan(claim_id: str = "SYNTH-100") -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "plan_rationale": "Standard synthetic 5-task plan",
        "missing_information": [],
        "replan_needed": False,
        "replan_reason": "",
        "tasks": [
            {
                "task_id": "TASK-001",
                "executor": "document_extraction",
                "expected_output": "structured_claim_data",
                "depends_on": [],
                "success_check": "Extracted",
                "failure_handling": "Escalate",
            },
            {
                "task_id": "TASK-002",
                "executor": "policy_check",
                "expected_output": "policy_validation",
                "depends_on": ["TASK-001"],
                "success_check": "Checked",
                "failure_handling": "Escalate",
            },
            {
                "task_id": "TASK-003",
                "executor": "medical_code_check",
                "expected_output": "medical_validation",
                "depends_on": ["TASK-001"],
                "success_check": "Validated",
                "failure_handling": "Escalate",
            },
            {
                "task_id": "TASK-004",
                "executor": "fraud_score",
                "expected_output": "fraud_assessment",
                "depends_on": ["TASK-001"],
                "success_check": "Scored",
                "failure_handling": "Escalate",
            },
            {
                "task_id": "TASK-005",
                "executor": "payout_calculator",
                "expected_output": "provisional_payout",
                "depends_on": ["TASK-002", "TASK-003"],
                "success_check": "Calculated",
                "failure_handling": "Hold",
            },
        ],
    }


class TestProviderRegistryAndRouting(unittest.TestCase):
    """Verify Milestone 4 registry, routing, multi-key health/quotas, privacy, fallback, and orchestrator."""

    def _make_cloud_enabled_policy(self, *, allow_sensitive: bool = False) -> CloudPrivacyPolicy:
        return CloudPrivacyPolicy(
            cloud_routing_enabled=True,
            local_only=False,
            allow_sensitive_claim_cloud=allow_sensitive,
            allow_synthetic_non_sensitive_cloud=True,
        )

    # ------------------------------------------------------------------
    # ProviderRegistry (Requirements 1-7, 37)
    # ------------------------------------------------------------------

    def test_provider_registry_registration_validation_disabled_and_lazy(self) -> None:
        registry = ProviderRegistry()
        gem = _ScriptedAdapter("gemini", [_ok_resp({"x": 1})])
        grq = _ScriptedAdapter("groq", [_ok_resp({"x": 2})])
        oll = OllamaJsonAdapter(OllamaConfig(), transport=lambda *_: {})

        # Override check_availability spy on oll to ensure registry lookup does NOT probe/load Ollama
        oll_checks = {"count": 0}
        orig_avail = oll.check_availability

        def spy_avail() -> dict[str, Any]:
            oll_checks["count"] += 1
            return orig_avail()

        oll.check_availability = spy_avail  # type: ignore[method-assign]

        registry.register("gemini", gem)
        registry.register("groq", grq)
        registry.register("ollama", oll)
        self.assertEqual(registry.list_providers(), ["gemini", "groq", "ollama"])
        self.assertIs(registry.get("gemini").adapter, gem)
        self.assertIs(registry.get("groq").adapter, grq)
        self.assertIs(registry.get("ollama").adapter, oll)
        # Zero Ollama checks/loads occurred during registration or get()
        self.assertEqual(oll_checks["count"], 0)

        # Reject duplicate registration unless replace=True
        with self.assertRaises(ValueError):
            registry.register("gemini", gem)
        registry.register("gemini", gem, replace=True)

        # Reject invalid adapter & unsupported provider
        with self.assertRaises(TypeError):
            registry.register("gemini", object(), replace=True)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            registry.register("unknown_provider", gem)

        # Disabled provider filtered when include_disabled=False
        registry.set_enabled("groq", False)
        self.assertEqual(registry.list_providers(include_disabled=False), ["gemini", "ollama"])

    # ------------------------------------------------------------------
    # Routing, fallback, error-specific policies & bounds (Requirements 8-26)
    # ------------------------------------------------------------------

    def test_primary_and_ordered_fallback_preserve_prompt_and_schema(self) -> None:
        # 8-12, 25-26: Failover on proven pre-dispatch 503 & pre-dispatch connect timeout preserves inputs
        schema_orig = copy.deepcopy(PLANNER_PLAN_SCHEMA)
        gem_down = _ScriptedAdapter(
            "gemini",
            [_err_resp(ProviderErrorCategory.TRANSIENT_SERVER_ERROR.value, "503 Service Unavailable: rejected before processing")],
        )
        grq_timeout = _ScriptedAdapter(
            "groq",
            [
                _err_resp(
                    ProviderErrorCategory.NETWORK_TIMEOUT.value,
                    "ConnectTimeout: pre_dispatch connect timeout",
                )
            ],
        )
        oll_ok = _ScriptedAdapter("ollama", [_ok_resp(_valid_plan("SYNTH-FB"), model="qwen3:8b")])

        registry = ProviderRegistry()
        registry.register("gemini", gem_down)
        registry.register("groq", grq_timeout)
        registry.register("ollama", oll_ok)

        cfg = RouterConfig(
            primary_provider="gemini",
            fallback_providers=("groq", "ollama"),
            privacy_policy=self._make_cloud_enabled_policy(),
        )
        client = RoutedLLMClient(
            registry=registry,
            config=cfg,
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
            ollama_memory_guard=lambda _: MacMemoryCheckResult(ok=True, is_preload=False),
        )
        self.assertIsInstance(client, StructuredJsonClient)

        res = client.chat_json(
            claim_id="SYNTH-FB",
            agent_name="qwen_planner",
            system_prompt="Exact system prompt",
            user_prompt="Exact user prompt",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["telemetry"]["final_provider"], "ollama")
        self.assertEqual(res["telemetry"]["attempts"], 3)
        self.assertEqual(PLANNER_PLAN_SCHEMA, schema_orig)

        # Prompt & schema preserved verbatim across Gemini -> Groq -> Ollama
        for ad in (gem_down, grq_timeout, oll_ok):
            self.assertEqual(len(ad.calls), 1)
            self.assertEqual(ad.calls[0]["system_prompt"], "Exact system prompt")
            self.assertEqual(ad.calls[0]["user_prompt"], "Exact user prompt")
            self.assertEqual(ad.calls[0]["schema"], PLANNER_PLAN_SCHEMA)

    def test_multi_key_auth_quarantine_rate_limit_quota_and_no_repeat(self) -> None:
        # 13-18: Auth quarantine + key rotation, rate-limit cooldown, shared quota domain, independent domain, no repeats
        clock = _FakeClock(500.0)
        store = InMemorySecretStore()
        key_mgr = APIKeyManager(secret_store=store)
        health = KeyHealthTracker(clock=clock)
        quotas = QuotaDomainTracker(clock=clock)

        g_a1 = key_mgr.register_credential(
            provider="gemini",
            alias="gem-a1",
            secret_reference="memory://ga1",
            quota_domain="gcp-project:proj-A",
            priority=10,
            secret_value="AIzaFakeKeyA1000001",
        )
        g_a2 = key_mgr.register_credential(
            provider="gemini",
            alias="gem-a2",
            secret_reference="memory://ga2",
            quota_domain="gcp-project:proj-A",
            priority=20,
            secret_value="AIzaFakeKeyA2000002",
        )
        g_b1 = key_mgr.register_credential(
            provider="gemini",
            alias="gem-b1",
            secret_reference="memory://gb1",
            quota_domain="gcp-project:proj-B",
            priority=30,
            secret_value="AIzaFakeKeyB1000003",
        )

        # Outcomes scripted per credential_id cleanly via adapter_factory
        used_credentials: list[str] = []
        cred_outcomes: dict[str, dict[str, Any]] = {
            g_a1.credential_id: _err_resp(ProviderErrorCategory.AUTH_ERROR.value, "401 bad key AIzaFakeKeyA1000001"),
            g_a2.credential_id: _err_resp(ProviderErrorCategory.RATE_LIMIT.value, "429 rate limited"),
            g_b1.credential_id: _ok_resp(_valid_plan("SYNTH-MK"), model="gemini-3.8-flash"),
        }

        def make_cred_adapter(*, credential_id: str, **_: Any) -> _ScriptedAdapter:
            return _ScriptedAdapter(
                "gemini",
                lambda **__: used_credentials.append(credential_id) or cred_outcomes[credential_id],
                model="gemini-3.8-flash",
            )

        registry = ProviderRegistry()
        registry.register("gemini", adapter_factory=make_cred_adapter)
        grq_fallback = _ScriptedAdapter("groq", [_ok_resp(_valid_plan("SYNTH-MK"), model="openai/gpt-oss-120b")])
        registry.register("groq", grq_fallback)

        cfg = RouterConfig(
            primary_provider="gemini",
            fallback_providers=("groq",),
            routes={
                "gemini": ProviderRouteConfig(provider="gemini", max_key_attempts=3),
            },
            privacy_policy=self._make_cloud_enabled_policy(),
        )
        client = RoutedLLMClient(
            registry=registry,
            config=cfg,
            key_manager=key_mgr,
            health_tracker=health,
            quota_tracker=quotas,
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
            clock=clock,
        )

        res = client.chat_json(
            claim_id="SYNTH-MK",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(used_credentials, [g_a1.credential_id, g_a2.credential_id, g_b1.credential_id])
        self.assertEqual(len(used_credentials), len(set(used_credentials)))  # never repeated failed credential
        self.assertEqual(res["telemetry"]["final_provider"], "gemini")
        self.assertEqual(res["telemetry"]["credential_id"], g_b1.credential_id)
        self.assertEqual(health.get_snapshot(g_a1.credential_id).status, KeyHealthStatus.QUARANTINED)
        self.assertEqual(health.get_snapshot(g_a2.credential_id).status, KeyHealthStatus.COOLDOWN)
        self.assertEqual(len(grq_fallback.calls), 0)

        # Verify shared quota-domain exhaustion blocks sibling g_a2 without calling it!
        clock.advance(120.0)  # expire rate limit on g_a2 so proj-A keys would otherwise be healthy
        used_credentials.clear()
        cred_outcomes[g_b1.credential_id] = _err_resp(ProviderErrorCategory.QUOTA_EXHAUSTED.value, "proj-B exhausted")
        # Clear quarantine on g_a1 and switch roles: g_a1 hits QUOTA_EXHAUSTED -> blocks g_a2 -> moves to groq
        health.clear_quarantine(g_a1.credential_id)
        cred_outcomes[g_a1.credential_id] = _err_resp(ProviderErrorCategory.QUOTA_EXHAUSTED.value, "proj-A quota full")
        res2 = client.chat_json(
            claim_id="SYNTH-QDOM",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res2["ok"])
        # g_a2 was skipped automatically because g_a1 exhausted shared domain "gcp-project:proj-A"!
        self.assertEqual(used_credentials, [g_a1.credential_id, g_b1.credential_id])
        self.assertEqual(res2["telemetry"]["final_provider"], "groq")
        self.assertFalse(quotas.is_domain_eligible("gcp-project:proj-A"))
        self.assertFalse(quotas.is_domain_eligible("gcp-project:proj-B"))

    def test_terminal_errors_stop_immediately_invalid_model_and_bounds(self) -> None:
        # 19-24: Stop on invalid request / schema error / invalid JSON; invalid_model skips key loop; enforce bounds
        for term_err in (
            ProviderErrorCategory.INVALID_REQUEST.value,
            ProviderErrorCategory.SCHEMA_VALIDATION_ERROR.value,
            ProviderErrorCategory.INVALID_JSON.value,
        ):
            gem = _ScriptedAdapter("gemini", [_err_resp(term_err, f"terminal {term_err}")])
            grq = _ScriptedAdapter("groq", [_ok_resp(_valid_plan("SYNTH-T"))])
            reg = ProviderRegistry()
            reg.register("gemini", gem)
            reg.register("groq", grq)
            client = RoutedLLMClient(
                registry=reg,
                config=RouterConfig(
                    primary_provider="gemini",
                    fallback_providers=("groq",),
                    privacy_policy=self._make_cloud_enabled_policy(),
                ),
                default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
            )
            res = client.chat_json(
                claim_id="SYNTH-T",
                agent_name="planner",
                system_prompt="s",
                user_prompt="u",
                schema=PLANNER_PLAN_SCHEMA,
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_type"], term_err)
            self.assertEqual(len(gem.calls), 1)
            self.assertEqual(len(grq.calls), 0)

        # INVALID_MODEL marks (provider, model) route unavailable cleanly without key rotation
        store = InMemorySecretStore()
        km = APIKeyManager(secret_store=store)
        health = KeyHealthTracker()
        km.register_credential(provider="gemini", alias="g1", secret_reference="memory://g1", priority=1)
        km.register_credential(provider="gemini", alias="g2", secret_reference="memory://g2", priority=2)
        gem_bad_model_calls: list[str] = []
        reg2 = ProviderRegistry()
        reg2.register(
            "gemini",
            adapter_factory=lambda *, credential_id, **_: _ScriptedAdapter(
                "gemini",
                lambda **__: gem_bad_model_calls.append(credential_id)
                or _err_resp(ProviderErrorCategory.INVALID_MODEL.value, "model unknown"),
            ),
        )
        grq_ok = _ScriptedAdapter("groq", [_ok_resp(_valid_plan("SYNTH-M"))])
        reg2.register("groq", grq_ok)
        client2 = RoutedLLMClient(
            registry=reg2,
            config=RouterConfig(
                primary_provider="gemini",
                fallback_providers=("groq",),
                routes={"gemini": ProviderRouteConfig(provider="gemini", model="bad-model", max_key_attempts=2)},
                privacy_policy=self._make_cloud_enabled_policy(),
            ),
            key_manager=km,
            health_tracker=health,
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
        )
        r_m = client2.chat_json(
            claim_id="SYNTH-M", agent_name="planner", system_prompt="s", user_prompt="u", schema=PLANNER_PLAN_SCHEMA
        )
        self.assertTrue(r_m["ok"])
        self.assertEqual(len(gem_bad_model_calls), 1)  # Did not rotate pointlessly to g2
        self.assertEqual(r_m["telemetry"]["final_provider"], "groq")

        # Next request skips the marked INVALID_MODEL route immediately
        r_m2 = client2.chat_json(
            claim_id="SYNTH-M2", agent_name="planner", system_prompt="s", user_prompt="u", schema=PLANNER_PLAN_SCHEMA
        )
        self.assertTrue(r_m2["ok"])
        self.assertEqual(len(gem_bad_model_calls), 1)

        # Enforce max_provider_attempts=1 & all-unavailable handling even on failover-eligible failures
        gem_fail = _ScriptedAdapter(
            "gemini",
            [_err_resp(ProviderErrorCategory.TRANSIENT_SERVER_ERROR.value, "503 Service Unavailable: rejected before processing")],
        )
        grq_never = _ScriptedAdapter("groq", [_ok_resp(_valid_plan("SYNTH-B"))])
        reg3 = ProviderRegistry()
        reg3.register("gemini", gem_fail)
        reg3.register("groq", grq_never)
        bounded = RoutedLLMClient(
            registry=reg3,
            config=RouterConfig(
                primary_provider="gemini",
                fallback_providers=("groq", "ollama"),
                max_provider_attempts=1,
                privacy_policy=self._make_cloud_enabled_policy(),
            ),
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
        )
        res_bound = bounded.chat_json(
            claim_id="SYNTH-B", agent_name="planner", system_prompt="s", user_prompt="u", schema=PLANNER_PLAN_SCHEMA
        )
        self.assertFalse(res_bound["ok"])
        self.assertEqual(len(grq_never.calls), 0)

    # ------------------------------------------------------------------
    # Privacy & cloud authorization (Requirements 27-34)
    # ------------------------------------------------------------------

    def test_privacy_gate_blocks_unauthorized_sensitive_data_and_local_only_never_uses_cloud(self) -> None:
        gem_spy = _ScriptedAdapter("gemini", [_ok_resp(_valid_plan("SENS-1"))])
        grq_spy = _ScriptedAdapter("groq", [_ok_resp(_valid_plan("SENS-1"))])
        oll_down = _ScriptedAdapter("ollama", [_err_resp("ollama_unavailable")], reachable=False, model_present=False)
        oll_up = _ScriptedAdapter("ollama", [_ok_resp(_valid_plan("SENS-1"), model="qwen3:8b")])

        # 27-29 & 33: Default policy blocks sensitive claim data from Gemini & Groq even if primary=gemini
        reg = ProviderRegistry()
        reg.register("gemini", gem_spy)
        reg.register("groq", grq_spy)
        reg.register("ollama", oll_up)

        cfg_default = RouterConfig(primary_provider="gemini", fallback_providers=("groq", "ollama"))
        client_default = RoutedLLMClient(
            registry=reg,
            config=cfg_default,
            ollama_memory_guard=lambda _: MacMemoryCheckResult(ok=True, is_preload=False),
        )
        res_sens = client_default.chat_json(
            claim_id="SENS-1",
            agent_name="planner",
            system_prompt="Sensitive patient details",
            user_prompt="Real policy details",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res_sens["ok"])
        self.assertEqual(res_sens["telemetry"]["final_provider"], "ollama")
        self.assertEqual(len(gem_spy.calls), 0)
        self.assertEqual(len(grq_spy.calls), 0)

        # 30-31: Local-only mode never falls back to cloud when Ollama is unavailable
        reg_no_local = ProviderRegistry()
        reg_no_local.register("gemini", gem_spy)
        reg_no_local.register("groq", grq_spy)
        reg_no_local.register("ollama", oll_down)
        client_local_only = RoutedLLMClient(
            registry=reg_no_local,
            config=RouterConfig(primary_provider="ollama", fallback_providers=("gemini", "groq")),
        )
        res_fail = client_local_only.chat_json(
            claim_id="SENS-2", agent_name="planner", system_prompt="s", user_prompt="u", schema=PLANNER_PLAN_SCHEMA
        )
        self.assertFalse(res_fail["ok"])
        self.assertEqual(len(gem_spy.calls), 0)
        self.assertEqual(len(grq_spy.calls), 0)

        # Cloud primary with cloud disabled and no Ollama returns CLOUD_PRIVACY_BLOCKED
        reg_cloud_only = ProviderRegistry()
        reg_cloud_only.register("gemini", gem_spy)
        client_blocked = RoutedLLMClient(
            registry=reg_cloud_only,
            config=RouterConfig(primary_provider="gemini"),
        )
        blocked = client_blocked.chat_json(
            claim_id="SENS-3", agent_name="planner", system_prompt="s", user_prompt="u", schema=PLANNER_PLAN_SCHEMA
        )
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["error_type"], "CLOUD_PRIVACY_BLOCKED")
        self.assertEqual(len(gem_spy.calls), 0)

        # 32: Explicit policy + explicit sensitive authorization permits cloud and records audit without PII
        cfg_auth = RouterConfig(
            primary_provider="gemini",
            privacy_policy=self._make_cloud_enabled_policy(allow_sensitive=True),
        )
        client_auth = RoutedLLMClient(registry=reg_cloud_only, config=cfg_auth)
        res_auth = client_auth.chat_json(
            claim_id="SENS-4",
            agent_name="planner",
            system_prompt="PATIENT_PII_DO_NOT_LOG",
            user_prompt="CLAIM_CONTENT_DO_NOT_LOG",
            schema=PLANNER_PLAN_SCHEMA,
            privacy_context=PrivacyRequestContext.authorized_sensitive_cloud(
                authorized_by="OFFICER-101",
                reason="approved_deidentified_review",
            ),
        )
        self.assertTrue(res_auth["ok"])
        self.assertEqual(len(gem_spy.calls), 1)
        events_json = json.dumps(client_auth.get_routing_events())
        self.assertIn("OFFICER-101", events_json)
        self.assertNotIn("PATIENT_PII_DO_NOT_LOG", events_json)
        self.assertNotIn("CLAIM_CONTENT_DO_NOT_LOG", events_json)

    # ------------------------------------------------------------------
    # Ollama availability & Mac memory safeguards (Requirements 35-38)
    # ------------------------------------------------------------------

    def test_ollama_memory_safeguard_prevents_model_load_and_fails_gracefully(self) -> None:
        oll = _ScriptedAdapter("ollama", [_ok_resp(_valid_plan("SYNTH-MEM"))], reachable=True, model_present=True)
        reg = ProviderRegistry()
        reg.register("ollama", oll)

        guard_calls = {"count": 0}

        def low_ram_guard(_: Any) -> MacMemoryCheckResult:
            guard_calls["count"] += 1
            return MacMemoryCheckResult(
                ok=False,
                is_preload=True,
                breaches=("ram_available_gb=3.200 < 5.00 GB",),
            )

        client = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(primary_provider="ollama"),
            ollama_memory_guard=low_ram_guard,
        )
        res = client.chat_json(
            claim_id="SYNTH-MEM", agent_name="planner", system_prompt="s", user_prompt="u", schema=PLANNER_PLAN_SCHEMA
        )
        self.assertFalse(res["ok"])
        self.assertEqual(guard_calls["count"], 1)
        self.assertEqual(len(oll.calls), 0)  # Never called chat_json / loaded model
        self.assertIn("ram_available_gb=3.200", res["error_message"])

        # Unavailable server also handles failure cleanly without calling chat_json
        oll_unavail = _ScriptedAdapter("ollama", [_ok_resp(_valid_plan("SYNTH-U"))], reachable=False, model_present=False)
        reg2 = ProviderRegistry()
        reg2.register("ollama", oll_unavail)
        c2 = RoutedLLMClient(registry=reg2, config=RouterConfig(primary_provider="ollama"))
        res2 = c2.chat_json(
            claim_id="SYNTH-U", agent_name="planner", system_prompt="s", user_prompt="u", schema=PLANNER_PLAN_SCHEMA
        )
        self.assertFalse(res2["ok"])
        self.assertEqual(len(oll_unavail.calls), 0)

    # ------------------------------------------------------------------
    # Concurrency & Non-sensitive Audit Logging (Requirements 39-44)
    # ------------------------------------------------------------------

    def test_concurrent_requests_reserve_distinct_keys_release_cleanly_and_sanitize_logs(self) -> None:
        clock = _FakeClock(700.0)
        store = InMemorySecretStore()
        key_mgr = APIKeyManager(secret_store=store)
        health = KeyHealthTracker(clock=clock)
        quotas = QuotaDomainTracker(clock=clock)

        k1 = key_mgr.register_credential(
            provider="gemini",
            alias="g-1",
            secret_reference="memory://conc-g1",
            quota_domain="gcp-project:shared",
            priority=10,
            secret_value="AIzaFakeConcurrentSecretOne",
        )
        k2 = key_mgr.register_credential(
            provider="gemini",
            alias="g-2",
            secret_reference="memory://conc-g2",
            quota_domain="gcp-project:shared",
            priority=20,
            secret_value="AIzaFakeConcurrentSecretTwo",
        )

        barrier = threading.Barrier(2)
        active_cids: list[str] = []
        active_lock = threading.Lock()

        def concurrent_factory(*, credential_id: str, **_: Any) -> _ScriptedAdapter:
            def responder(**__: Any) -> dict[str, Any]:
                with active_lock:
                    active_cids.append(credential_id)
                barrier.wait(timeout=2.0)
                return _ok_resp(_valid_plan("SYNTH-CONC"), model="gemini-3.8-flash")

            return _ScriptedAdapter("gemini", responder)

        reg = ProviderRegistry()
        reg.register("gemini", adapter_factory=concurrent_factory)

        with tempfile.TemporaryDirectory() as tmpdir:
            audit_path = Path(tmpdir) / "routing_audit.jsonl"
            client = RoutedLLMClient(
                registry=reg,
                config=RouterConfig(
                    primary_provider="gemini",
                    privacy_policy=self._make_cloud_enabled_policy(),
                ),
                key_manager=key_mgr,
                health_tracker=health,
                quota_tracker=quotas,
                default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
                audit_log_path=audit_path,
                clock=clock,
            )

            results: list[dict[str, Any]] = []
            res_lock = threading.Lock()

            def worker(idx: int) -> None:
                out = client.chat_json(
                    claim_id=f"SYNTH-W{idx}",
                    agent_name="planner",
                    system_prompt="SECRET_PROMPT_DO_NOT_LOG",
                    user_prompt="PATIENT_PHI_DO_NOT_LOG",
                    schema=PLANNER_PLAN_SCHEMA,
                )
                with res_lock:
                    results.append(out)

            t1 = threading.Thread(target=worker, args=(1,))
            t2 = threading.Thread(target=worker, args=(2,))
            t1.start()
            t2.start()
            t1.join(timeout=3.0)
            t2.join(timeout=3.0)

            self.assertEqual(len(results), 2)
            self.assertTrue(all(r["ok"] for r in results))
            # Two concurrent workers atomically took distinct keys g1 and g2
            self.assertEqual(set(active_cids), {k1.credential_id, k2.credential_id})
            # Reservations released cleanly after completion
            assert client.reservation_manager is not None
            self.assertEqual(client.reservation_manager.active_reservation_count(), 0)
            self.assertEqual(health.get_snapshot(k1.credential_id).success_count, 1)
            self.assertEqual(health.get_snapshot(k2.credential_id).success_count, 1)

            # Audit file has 0o600 permissions & zero secrets/prompts
            self.assertEqual(stat.S_IMODE(audit_path.stat().st_mode), 0o600)
            audit_text = audit_path.read_text(encoding="utf-8")
            self.assertNotIn("AIzaFakeConcurrentSecretOne", audit_text)
            self.assertNotIn("AIzaFakeConcurrentSecretTwo", audit_text)
            self.assertNotIn("SECRET_PROMPT_DO_NOT_LOG", audit_text)
            self.assertNotIn("PATIENT_PHI_DO_NOT_LOG", audit_text)

            # Exception during external call still releases reservation
            def raising_factory(*, credential_id: str, **_: Any) -> _ScriptedAdapter:
                def boom(**__: Any) -> dict[str, Any]:
                    raise RuntimeError("boom")

                return _ScriptedAdapter("gemini", boom)

            reg.register("gemini", adapter_factory=raising_factory, replace=True)
            with self.assertRaises(RuntimeError):
                client.chat_json(
                    claim_id="SYNTH-EXC",
                    agent_name="planner",
                    system_prompt="s",
                    user_prompt="u",
                    schema=PLANNER_PLAN_SCHEMA,
                )
            self.assertEqual(client.reservation_manager.active_reservation_count(), 0)

            # Audit validator rejects forbidden sensitive keys
            from suraksha_claim_processor.llm.routing_telemetry import _assert_safe_audit_payload

            with self.assertRaises(CredentialError):
                _assert_safe_audit_payload({"system_prompt": "secret", "patient_id": "PAT-1"})

    # ------------------------------------------------------------------
    # AgentOrchestrator integration & non-secret config examples (Section 7 & 9)
    # ------------------------------------------------------------------

    def test_orchestrator_integration_all_five_agents_payout_and_human_authority(self) -> None:
        c7781_docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        if not c7781_docs.exists():
            self.skipTest("C-7781 local PDF bundle absent")

        def responder(*, claim_id: str, agent_name: str, schema: dict[str, Any], idx: int) -> dict[str, Any]:
            if schema is PLANNER_PLAN_SCHEMA:
                return _ok_resp(_valid_plan(claim_id))
            if schema is PLANNER_REPLAN_SCHEMA:
                return _ok_resp(
                    {
                        "action": "finalize_pending_human_decision",
                        "replan_reason": "Proceed cleanly to human officer decision",
                        "tasks_to_rerun": [],
                        "escalation_notes": [],
                    }
                )
            if schema is DOCUMENT_INTERPRETATION_SCHEMA:
                return _ok_resp(
                    {
                        "claim_id": claim_id,
                        "classifications": [],
                        "missing_documents": [],
                        "duplicate_documents": [],
                        "extracted_fields": {
                            "claim_id": claim_id,
                            "patient_id": "PAT-7781",
                            "policy_id": "SUR-HLT-2025-7781",
                            "hospital_name": "Sahyadri Specialty Care Hospital",
                            "admission_date": "2026-01-12",
                            "discharge_date": "2026-01-16",
                            "stay_days": 4,
                            "room_rent_per_day": 8000,
                            "doctor_nursing": 40000,
                            "medicines": 25000,
                            "consumables": 6000,
                            "printed_bill_total": 103000,
                            "diagnosis_codes": ["J18.9"],
                            "procedure_codes": ["PROC-PULM-118"],
                        },
                        "inconsistencies": [],
                        "uncertainties": [],
                    }
                )
            if schema is POLICY_AGENT_SCHEMA:
                return _ok_resp(
                    {
                        "policy_status": "active",
                        "policy_valid": True,
                        "room_rent_limit": 5000.0,
                        "co_payment_pct": 10.0,
                        "consumables_covered": False,
                        "exclusions": [],
                        "waiting_periods": [],
                        "conflicts_detected": [],
                        "missing_policy_terms": [],
                        "evidence": [{"clause": "Room Rent Limit", "quote": "5000"}],
                    }
                )
            if schema is MEDICAL_AGENT_SCHEMA:
                return _ok_resp(
                    {
                        "diagnosis_codes": ["J18.9"],
                        "procedure_codes": ["PROC-PULM-118"],
                        "syntactically_valid_codes": ["J18.9", "PROC-PULM-118"],
                        "unsupported_or_invalid_codes": [],
                        "policy_coverage_conflicts": [],
                        "uncertain_mappings": [],
                        "requires_human_review": False,
                        "basis_explanation": "Valid codes",
                    }
                )
            if schema is FRAUD_AGENT_SCHEMA:
                return _ok_resp(
                    {
                        "fraud_risk_level": "low",
                        "risk_score": 0.05,
                        "observed_indicators": [],
                        "uncertainty_notes": [],
                        "requires_human_review": False,
                        "confirmed_fraud": False,
                    }
                )
            raise AssertionError(f"Unexpected schema for {agent_name}")

        cloud_spy = _ScriptedAdapter("gemini", [_err_resp("UNEXPECTED")])
        local_mock = _ScriptedAdapter("ollama", responder, model="qwen3:8b")
        reg = ProviderRegistry()
        reg.register("gemini", cloud_spy)
        reg.register("ollama", local_mock)

        # Sensitive claim runs local-only through RoutedLLMClient even if primary is Gemini
        routed = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(primary_provider="gemini", fallback_providers=("ollama",)),
            ollama_memory_guard=lambda _: MacMemoryCheckResult(ok=True, is_preload=False),
        )
        with self.assertRaises(ValueError):
            AgentOrchestrator(routed_client=routed, llm_client=cloud_spy)

        orch = AgentOrchestrator(mode="qwen_full_agent_pipeline", routed_client=routed)
        result = orch.process_claim("C-7781", c7781_docs)

        # All 5 agents executed locally via Ollama (cloud spy touched 0 times), payout deterministic, human authority intact
        self.assertEqual(len(cloud_spy.calls), 0)
        self.assertEqual(len(local_mock.calls), 5)
        self.assertEqual(result["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(result["final_decision"])
        self.assertTrue(result["requires_human_review"])
        self.assertEqual(result["provisional_payout"], 63000.0)
        self.assertEqual(len(result["routing_audit_events"]), 5)
        self.assertTrue(all(ev["final_provider"] == "ollama" for ev in result["routing_audit_events"]))

    def test_example_routing_configs_load_cleanly_without_secrets(self) -> None:
        cfg_path = REPO_ROOT / "docs" / "phase4" / "llm_routing.example.json"
        self.assertTrue(cfg_path.exists())
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        for profile_name, profile in raw["profiles"].items():
            cfg = RouterConfig.from_dict(profile)
            self.assertIn(cfg.primary_provider, ("gemini", "groq", "ollama"), msg=profile_name)

        # Embedded secrets rejected strictly
        bad = copy.deepcopy(raw["profiles"]["local_only_default"])
        bad["api_key"] = "AIzaForbiddenInConfig123456"
        with self.assertRaises(CredentialError):
            RouterConfig.from_dict(bad)

    def test_default_max_key_attempts_uses_all_enabled_keys_and_tracks_quota_separately(self) -> None:
        clock = _FakeClock()
        store = InMemorySecretStore()
        km = APIKeyManager(secret_store=store)
        health = KeyHealthTracker(clock=clock)
        quotas = QuotaDomainTracker(clock=clock)

        # Register 4 enabled auto-style keys + 1 disabled key (no manual max_key_attempts override)
        keys = [
            km.register_credential(
                provider="gemini",
                alias=f"gemini-key-{i:03d}",
                secret_reference=f"memory://g-{i}",
                quota_domain=f"gcp-project:proj-{i}",
                priority=100,
                secret_value=f"AIzaFakeAutoKeySecret00000{i}",
            )
            for i in range(1, 5)
        ]
        km.register_credential(
            provider="gemini",
            alias="gemini-key-005",
            secret_reference="memory://g-5",
            quota_domain="gcp-project:proj-5",
            enabled=False,
            priority=100,
            secret_value="AIzaFakeAutoKeySecret000005",
        )

        called: list[str] = []
        outcomes = {
            keys[0].credential_id: _err_resp(ProviderErrorCategory.AUTH_ERROR.value, "invalid key 1"),
            keys[1].credential_id: _err_resp(ProviderErrorCategory.AUTH_ERROR.value, "invalid key 2"),
            keys[2].credential_id: _err_resp(ProviderErrorCategory.AUTH_ERROR.value, "invalid key 3"),
            keys[3].credential_id: _ok_resp(_valid_plan("SYNTH-4K"), model="gemini-3.8-flash"),
        }
        reg = ProviderRegistry()
        reg.register(
            "gemini",
            adapter_factory=lambda *, credential_id, **_: _ScriptedAdapter(
                "gemini",
                lambda **__: called.append(credential_id) or outcomes[credential_id],
            ),
        )
        client = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(
                primary_provider="gemini",
                routes={"gemini": ProviderRouteConfig(provider="gemini")},
                privacy_policy=self._make_cloud_enabled_policy(),
            ),
            key_manager=km,
            health_tracker=health,
            quota_tracker=quotas,
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
            clock=clock,
        )
        self.assertIsNone(client.config.get_route("gemini").max_key_attempts)

        res = client.chat_json(
            claim_id="SYNTH-4K",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(called, [k.credential_id for k in keys])
        self.assertEqual(res["telemetry"]["credential_id"], keys[3].credential_id)

        # Shared quota-domain tracking remains separate from individual keys
        called.clear()
        shared_k1 = km.register_credential(
            provider="gemini",
            alias="gemini-key-006",
            secret_reference="memory://g-6",
            quota_domain="gcp-project:shared-billing",
            priority=50,
            secret_value="AIzaFakeAutoKeySecret000006",
        )
        shared_k2 = km.register_credential(
            provider="gemini",
            alias="gemini-key-007",
            secret_reference="memory://g-7",
            quota_domain="gcp-project:shared-billing",
            priority=60,
            secret_value="AIzaFakeAutoKeySecret000007",
        )
        outcomes[shared_k1.credential_id] = _err_resp(ProviderErrorCategory.QUOTA_EXHAUSTED.value, "quota exceeded")
        outcomes[shared_k2.credential_id] = _ok_resp(_valid_plan("SYNTH-SHOULD-NOT-RUN"))
        # Disable keys[3] so only shared_k1, shared_k2 remain eligible
        km.disable_credential(keys[3].credential_id)

        res_q = client.chat_json(
            claim_id="SYNTH-QDOM",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertFalse(res_q["ok"])
        # shared_k2 was never called because quota_domain "gcp-project:shared-billing" was marked exhausted on shared_k1
        self.assertEqual(called, [shared_k1.credential_id])
        self.assertFalse(quotas.is_domain_eligible("gcp-project:shared-billing"))

    def test_provider_error_preserved_alongside_subsequent_reservation_error(self) -> None:
        store = InMemorySecretStore()
        km = APIKeyManager(secret_store=store)
        health = KeyHealthTracker()
        quotas = QuotaDomainTracker()
        k1 = km.register_credential(
            provider="groq",
            alias="groq-key-001",
            secret_reference="memory://groq-err-1",
            quota_domain="groq:default",
            priority=10,
        )
        km.register_credential(
            provider="groq",
            alias="groq-key-002",
            secret_reference="memory://groq-err-2",
            quota_domain="groq:default",
            priority=20,
        )
        km.register_credential(
            provider="groq",
            alias="groq-key-003",
            secret_reference="memory://groq-err-3",
            quota_domain="groq:default",
            priority=30,
        )
        km.disable_credential(km.list_credentials("groq", include_disabled=True)[-1].credential_id)

        reg = ProviderRegistry()
        reg.register(
            "groq",
            adapter_factory=lambda *, credential_id, **_: _ScriptedAdapter(
                "groq",
                [
                    _err_resp(
                        ProviderErrorCategory.QUOTA_EXHAUSTED.value,
                        "RateLimitError: Free tier TPM 8000 exceeded on groq-key-001",
                    )
                ],
            ),
        )
        client = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(
                primary_provider="groq",
                fallback_providers=(),
                routes={"groq": ProviderRouteConfig(provider="groq", max_key_attempts=None)},
                privacy_policy=self._make_cloud_enabled_policy(),
            ),
            key_manager=km,
            health_tracker=health,
            quota_tracker=quotas,
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
        )

        # Case 1: Attempt #1 runs against groq-key-001 and hits QUOTA_EXHAUSTED, blocking sibling keys
        res1 = client.chat_json(
            claim_id="CLM-0014",
            agent_name="qwen_document_extraction",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertFalse(res1["ok"])
        self.assertEqual(res1["error_type"], ProviderErrorCategory.QUOTA_EXHAUSTED.value)
        self.assertIn("Free tier TPM 8000 exceeded", res1["error_message"])
        self.assertEqual(res1["telemetry"]["provider_error_type"], ProviderErrorCategory.QUOTA_EXHAUSTED.value)
        self.assertIn("Free tier TPM 8000 exceeded", res1["telemetry"]["provider_error_message"])
        self.assertEqual(res1["telemetry"]["reservation_error_type"], ProviderErrorCategory.QUOTA_EXHAUSTED.value)
        self.assertIn("No eligible credentials available", res1["telemetry"]["reservation_error_message"])
        log1 = client.get_call_logs()[-1]
        self.assertIn("Free tier TPM 8000 exceeded", log1["error_message"])
        self.assertIn("Free tier TPM 8000 exceeded", log1["provider_error_message"])
        self.assertIn("No eligible credentials available", log1["reservation_error_message"])

        # Case 2: Subsequent request with zero eligible keys before any attempt retains reservation error cleanly
        res2 = client.chat_json(
            claim_id="CLM-0014-NEXT",
            agent_name="qwen_planner_replan",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertFalse(res2["ok"])
        self.assertEqual(res2["error_type"], ProviderErrorCategory.QUOTA_EXHAUSTED.value)
        self.assertIsNone(res2["telemetry"]["provider_error_type"])
        self.assertIsNone(res2["telemetry"]["provider_error_message"])
        self.assertIn("No eligible credentials available", res2["error_message"])
        self.assertIn("No eligible credentials available", res2["telemetry"]["reservation_error_message"])
        self.assertEqual(k1.provider, "groq")


if __name__ == "__main__":
    unittest.main()
