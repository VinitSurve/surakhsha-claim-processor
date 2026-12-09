"""Offline deterministic safety verification tests for Phase 4 Milestone 4A."""

from __future__ import annotations

import copy
import json
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from suraksha_claim_processor.agent_schemas import PLANNER_PLAN_SCHEMA
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION, IssueCategory
from suraksha_claim_processor.llm import (
    CloudDataClassification,
    CloudPrivacyPolicy,
    MacMemoryCheckResult,
    OutcomeCertainty,
    PrivacyRequestContext,
    ProviderRegistry,
    ProviderRouteConfig,
    RoutedLLMClient,
    RouterConfig,
    classify_outcome_certainty,
    evaluate_cloud_privacy,
    evaluate_failure_policy,
    evaluate_local_ollama_memory,
)
from suraksha_claim_processor.llm.credentials import (
    APIKeyManager,
    InMemorySecretStore,
    KeyHealthStatus,
    KeyHealthTracker,
    QuotaDomainTracker,
)
from suraksha_claim_processor.llm.fallback import (
    MAC_CRITICAL_VM_PRESSURE_LEVEL,
    MAC_MAX_OLLAMA_TOTAL_RSS_GB,
    MAC_MAX_SWAP_USED_GB,
    MAC_MIN_DISK_FREE_GB,
    MAC_MIN_SYS_MEMORY_FREE_PCT,
    MAC_PRELOAD_MIN_RAM_GB,
    MAC_RUNTIME_MIN_RAM_GB,
    FallbackAction,
)
from suraksha_claim_processor.llm.providers import (
    GeminiConfig,
    GeminiJsonAdapter,
    GroqConfig,
    GroqJsonAdapter,
    ProviderErrorCategory,
)
from suraksha_claim_processor.llm_client import OllamaConfig
from suraksha_claim_processor.orchestrator import AgentOrchestrator

REPO_ROOT = Path(__file__).resolve().parent.parent
GB = 1024**3


def _valid_plan(claim_id: str = "SYNTH-4A") -> dict[str, Any]:
    return {
        "claim_id": claim_id,
        "plan_rationale": "Standard synthetic 5-task validation plan",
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


def _ok_resp(data: dict[str, Any], *, model: str = "m1") -> dict[str, Any]:
    return {
        "ok": True,
        "data": data,
        "telemetry": {
            "model": model,
            "prompt_tokens": 40,
            "completion_tokens": 20,
            "total_tokens": 60,
            "prompt_eval_count": 40,
            "eval_count": 20,
        },
    }


def _err_resp(
    category: str,
    message: str = "failed",
    *,
    outcome_certainty: str | None = None,
) -> dict[str, Any]:
    telem: dict[str, Any] = {"prompt_eval_count": None, "eval_count": None}
    if outcome_certainty is not None:
        telem["outcome_certainty"] = outcome_certainty
    return {
        "ok": False,
        "error_type": category,
        "error_message": message,
        "telemetry": telem,
    }


class _SpyAdapter:
    """Thread-safe offline StructuredJsonClient double."""

    def __init__(
        self,
        provider_name: str,
        outcomes: list[dict[str, Any]] | Any,
        *,
        model: str = "fake-model",
    ) -> None:
        self.provider_name = provider_name
        self._outcomes = list(outcomes) if isinstance(outcomes, list) else outcomes
        self.config = OllamaConfig(model=model) if provider_name == "ollama" else GeminiConfig(model=model)
        self.calls: list[dict[str, Any]] = []

    def check_availability(self) -> dict[str, Any]:
        return {"reachable": True, "model_present": True, "provider": self.provider_name, "model": self.config.model}

    def get_call_logs(self) -> list[dict[str, Any]]:
        return []

    def chat_json(
        self,
        *,
        claim_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
    ) -> dict[str, Any]:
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
        if callable(self._outcomes):
            return self._outcomes(claim_id=claim_id, agent_name=agent_name, schema=schema, idx=idx)
        return copy.deepcopy(self._outcomes[idx if idx < len(self._outcomes) else -1])


class _FakePsutil:
    def __init__(self, *, ram_gb: float, procs: list[dict[str, Any]]) -> None:
        self._ram_gb = ram_gb
        self._procs = procs

    def virtual_memory(self) -> Any:
        return SimpleNamespace(available=int(self._ram_gb * GB))

    def process_iter(self, attrs: list[str] | None = None) -> list[Any]:
        out: list[Any] = []
        for row in self._procs:
            out.append(
                SimpleNamespace(
                    info={
                        "pid": row["pid"],
                        "ppid": row.get("ppid", 1),
                        "name": row.get("name", ""),
                        "exe": row.get("exe", ""),
                        "cmdline": row.get("cmdline", []),
                        "memory_info": SimpleNamespace(rss=int(float(row["rss_gb"]) * GB)),
                    }
                )
            )
        return out


def _make_cmd_runner(
    *,
    swap_used_gb: float = 2.0,
    free_pct: int = 65,
    pressure_level: int = 1,
    swap_text: str | None = None,
    mp_text: str | None = None,
) -> Any:
    def _run(args: list[str], **_: Any) -> str:
        joined = " ".join(args)
        if "vm.swapusage" in joined:
            if swap_text is not None:
                return swap_text
            return f"vm.swapusage: total = 10240.00M  used = {swap_used_gb * 1024:.2f}M  free = 8192.00M"
        if "memory_pressure" in joined:
            if mp_text is not None:
                return mp_text
            return f"The system has ...\nSystem-wide memory free percentage: {free_pct}%\n"
        if "kern.memorystatus_vm_pressure_level" in joined:
            return f"{pressure_level}\n"
        raise RuntimeError(f"Unexpected cmd: {args}")

    return _run


class TestInvestigationAOllamaMemoryCeiling(unittest.TestCase):
    """Investigation A: verify restored 6.50 GB Ollama combined RSS ceiling and fail-closed telemetry."""

    def test_restored_threshold_constants(self) -> None:
        self.assertEqual(MAC_MAX_OLLAMA_TOTAL_RSS_GB, 6.50)
        self.assertEqual(MAC_PRELOAD_MIN_RAM_GB, 5.00)
        self.assertEqual(MAC_RUNTIME_MIN_RAM_GB, 1.25)
        self.assertEqual(MAC_MAX_SWAP_USED_GB, 10.00)
        self.assertEqual(MAC_MIN_SYS_MEMORY_FREE_PCT, 15)
        self.assertEqual(MAC_CRITICAL_VM_PRESSURE_LEVEL, 4)
        self.assertEqual(MAC_MIN_DISK_FREE_GB, 10.00)

    def test_rss_below_at_and_above_ceiling(self) -> None:
        adapter = SimpleNamespace(config=OllamaConfig(model="qwen3:8b", base_url="http://localhost:11434"))
        for total_rss, expected_ok in ((6.49, True), (6.50, True), (6.51, False)):
            ps = _FakePsutil(
                ram_gb=5.50,
                procs=[
                    {
                        "pid": 100,
                        "ppid": 1,
                        "name": "ollama",
                        "exe": "/opt/homebrew/bin/ollama",
                        "cmdline": ["/opt/homebrew/bin/ollama", "serve"],
                        "rss_gb": 0.20,
                    },
                    {
                        "pid": 101,
                        "ppid": 100,
                        "name": "llama-server",
                        "exe": "/Applications/Ollama.app/Contents/Resources/llama-server",
                        "cmdline": ["llama-server", "--model", "qwen3:8b"],
                        "rss_gb": round(total_rss - 0.20, 4),
                    },
                ],
            )
            res = evaluate_local_ollama_memory(
                adapter,
                platform_system="Darwin",
                ps_fetcher=lambda _: {"models": [{"name": "qwen3:8b"}]},
                psutil_module=ps,
                cmd_runner=_make_cmd_runner(),
                disk_usage_fn=lambda _: SimpleNamespace(free=120 * GB),
            )
            self.assertEqual(res.ok, expected_ok, msg=f"rss={total_rss}, breaches={res.breaches}")
            self.assertFalse(res.is_preload)
            if not expected_ok:
                self.assertTrue(any("ollama_total_rss_gb=" in b for b in res.breaches))

    def test_combined_multi_process_rss_deduplication_and_non_ollama_ignored(self) -> None:
        adapter = SimpleNamespace(config=OllamaConfig(model="qwen3:8b"))
        base_procs = [
            {
                "pid": 10,
                "ppid": 1,
                "name": "Ollama",
                "exe": "/Applications/Ollama.app/Contents/MacOS/Ollama",
                "cmdline": ["/Applications/Ollama.app/Contents/MacOS/Ollama", "--fast-startup"],
                "rss_gb": 0.30,
            },
            {
                "pid": 20,
                "ppid": 10,
                "name": "ollama",
                "exe": "/Applications/Ollama.app/Contents/Resources/ollama",
                "cmdline": ["ollama", "serve"],
                "rss_gb": 0.15,
            },
            {
                "pid": 30,
                "ppid": 20,
                "name": "llama-server",
                "exe": "/Applications/Ollama.app/Contents/Resources/llama-server",
                "cmdline": ["llama-server", "--ctx", "6144"],
                "rss_gb": 6.00,
            },
            # Unrelated script whose command line mentions "ollama" must NOT be double-counted into Ollama RSS
            {
                "pid": 40,
                "ppid": 1,
                "name": "python3",
                "exe": "/usr/bin/python3",
                "cmdline": ["python3", "monitor_ollama_rss.py"],
                "rss_gb": 2.50,
            },
        ]
        res_ok = evaluate_local_ollama_memory(
            adapter,
            platform_system="Darwin",
            ps_fetcher=lambda _: {"models": [{"name": "qwen3:8b"}]},
            psutil_module=_FakePsutil(ram_gb=5.5, procs=base_procs),
            cmd_runner=_make_cmd_runner(),
            disk_usage_fn=lambda _: SimpleNamespace(free=120 * GB),
        )
        self.assertTrue(res_ok.ok, msg=res_ok.breaches)
        assert res_ok.telemetry is not None
        self.assertAlmostEqual(res_ok.telemetry["ollama_total_rss_gb"], 6.45, places=2)
        self.assertTrue(res_ok.telemetry["runner_rss_identified"])

        over_procs = copy.deepcopy(base_procs)
        over_procs[2]["rss_gb"] = 6.16  # 0.30 + 0.15 + 6.16 = 6.61 > 6.50
        res_over = evaluate_local_ollama_memory(
            adapter,
            platform_system="Darwin",
            ps_fetcher=lambda _: {"models": [{"name": "qwen3:8b"}]},
            psutil_module=_FakePsutil(ram_gb=5.5, procs=over_procs),
            cmd_runner=_make_cmd_runner(),
            disk_usage_fn=lambda _: SimpleNamespace(free=120 * GB),
        )
        self.assertFalse(res_over.ok)
        self.assertTrue(any("ollama_total_rss_gb=" in b for b in res_over.breaches))

    def test_missing_telemetry_fails_closed(self) -> None:
        adapter = SimpleNamespace(config=OllamaConfig(model="qwen3:8b"))

        # 1. /api/ps unavailable
        r_ps = evaluate_local_ollama_memory(
            adapter,
            platform_system="Darwin",
            ps_fetcher=lambda _: (_ for _ in ()).throw(ConnectionRefusedError("down")),
        )
        self.assertFalse(r_ps.ok)
        self.assertTrue(any("telemetry_failure" in b for b in r_ps.breaches))

        # 2. Model loaded in /api/ps but no runner child identified
        ps_no_runner = _FakePsutil(
            ram_gb=6.0,
            procs=[
                {
                    "pid": 100,
                    "ppid": 1,
                    "name": "ollama",
                    "exe": "/opt/homebrew/bin/ollama",
                    "cmdline": ["ollama", "serve"],
                    "rss_gb": 0.2,
                }
            ],
        )
        r_unid = evaluate_local_ollama_memory(
            adapter,
            platform_system="Darwin",
            ps_fetcher=lambda _: {"models": [{"name": "qwen3:8b"}]},
            psutil_module=ps_no_runner,
            cmd_runner=_make_cmd_runner(),
            disk_usage_fn=lambda _: SimpleNamespace(free=120 * GB),
        )
        self.assertFalse(r_unid.ok)
        self.assertTrue(any("runner RSS unidentified" in b for b in r_unid.breaches))

        # 3. memory_pressure returns exit 0 without expected percentage line
        r_mp = evaluate_local_ollama_memory(
            adapter,
            platform_system="Darwin",
            ps_fetcher=lambda _: {"models": []},
            psutil_module=_FakePsutil(ram_gb=6.0, procs=[]),
            cmd_runner=_make_cmd_runner(mp_text="unexpected format"),
            disk_usage_fn=lambda _: SimpleNamespace(free=120 * GB),
        )
        self.assertFalse(r_mp.ok)
        self.assertTrue(any("memory_pressure" in b for b in r_mp.breaches))

        # 4. vm.swapusage unparseable
        r_swap = evaluate_local_ollama_memory(
            adapter,
            platform_system="Darwin",
            ps_fetcher=lambda _: {"models": []},
            psutil_module=_FakePsutil(ram_gb=6.0, procs=[]),
            cmd_runner=_make_cmd_runner(swap_text="bad swap output"),
            disk_usage_fn=lambda _: SimpleNamespace(free=120 * GB),
        )
        self.assertFalse(r_swap.ok)
        self.assertTrue(any("vm.swapusage" in b for b in r_swap.breaches))

    def test_routed_client_refuses_ollama_when_memory_guard_fails(self) -> None:
        oll = _SpyAdapter("ollama", [_ok_resp(_valid_plan())], model="qwen3:8b")
        reg = ProviderRegistry()
        reg.register("ollama", oll)
        client = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(primary_provider="ollama"),
            ollama_memory_guard=lambda _: MacMemoryCheckResult(
                ok=False,
                is_preload=False,
                breaches=("ollama_total_rss_gb=6.510 > 6.50 GB",),
            ),
        )
        res = client.chat_json(
            claim_id="SYNTH-MEM-651",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertFalse(res["ok"])
        self.assertEqual(len(oll.calls), 0)
        self.assertIn("6.510 > 6.50 GB", res["error_message"])


class TestInvestigationBCloudPrivacyGate(unittest.TestCase):
    """Investigation B: verify cloud privacy bypasses closed, non-human actors rejected, audit logged."""

    def test_direct_cloud_adapters_blocked_by_orchestrator_without_authorization(self) -> None:
        class _FakeGenAI:
            def __init__(self) -> None:
                self.calls = 0
                self.models = self

            def generate_content(self, **_: Any) -> Any:
                self.calls += 1
                return SimpleNamespace(text="{}")

        class _FakeGroqSDK:
            def __init__(self) -> None:
                self.calls = 0
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

            def _create(self, **_: Any) -> Any:
                self.calls += 1
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])

        with tempfile.TemporaryDirectory() as tmpdir:
            docs_dir = Path(tmpdir) / "docs"
            docs_dir.mkdir(parents=True, exist_ok=True)

            fake_g = _FakeGenAI()
            g_adapter = GeminiJsonAdapter(GeminiConfig(), client=fake_g)
            orch_g = AgentOrchestrator(mode="qwen_full_agent_pipeline", llm_client=g_adapter)
            res_g = orch_g.process_claim("CLM-BYPASS-G", docs_dir)
            self.assertEqual(fake_g.calls, 0)
            self.assertTrue(any("CLOUD_PRIVACY_BLOCKED" in msg for msg in res_g["validation_failures"]))
            self.assertEqual(res_g["provisional_payout"], 0.0)
            self.assertEqual(res_g["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
            self.assertIsNone(res_g["final_decision"])

            fake_q = _FakeGroqSDK()
            q_adapter = GroqJsonAdapter(GroqConfig(), client=fake_q)
            orch_q = AgentOrchestrator(mode="qwen_full_agent_pipeline", llm_client=q_adapter)
            res_q = orch_q.process_claim("CLM-BYPASS-Q", docs_dir)
            self.assertEqual(fake_q.calls, 0)
            self.assertTrue(any("CLOUD_PRIVACY_BLOCKED" in msg for msg in res_q["validation_failures"]))
            self.assertEqual(res_q["provisional_payout"], 0.0)
            self.assertEqual(res_q["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
            self.assertIsNone(res_q["final_decision"])

    def test_orchestrator_overrides_synthetic_routed_client_default_context(self) -> None:
        gem_spy = _SpyAdapter("gemini", [_ok_resp(_valid_plan("CLM-OVR"), model="gemini-3.8-flash")])
        oll_local = _SpyAdapter("ollama", [_ok_resp(_valid_plan("CLM-OVR"), model="qwen3:8b")], model="qwen3:8b")
        reg = ProviderRegistry()
        reg.register("gemini", gem_spy)
        reg.register("ollama", oll_local)

        routed = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(
                primary_provider="gemini",
                fallback_providers=("ollama",),
                privacy_policy=CloudPrivacyPolicy(
                    cloud_routing_enabled=True,
                    local_only=False,
                    allow_sensitive_claim_cloud=False,
                    allow_synthetic_non_sensitive_cloud=True,
                ),
            ),
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
            ollama_memory_guard=lambda _: MacMemoryCheckResult(ok=True, is_preload=False),
        )

        # Direct call with synthetic default uses Gemini cleanly
        synth_res = routed.chat_json(
            claim_id="SYNTH-CTX",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(synth_res["ok"])
        self.assertEqual(len(gem_spy.calls), 1)
        gem_spy.calls.clear()

        # Inside AgentOrchestrator without explicit privacy_context, sensitive_local_only overrides routed default
        c7781_docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        if c7781_docs.exists():
            orch = AgentOrchestrator(mode="qwen_planner_deterministic_executors", routed_client=routed)
            claim_res = orch.process_claim("C-7781", c7781_docs)
            self.assertEqual(len(gem_spy.calls), 0)
            self.assertEqual(claim_res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
            self.assertIsNone(claim_res["final_decision"])
            self.assertTrue(all(ev["final_provider"] == "ollama" for ev in claim_res["routing_audit_events"]))
        else:
            with routed.scoped_privacy_context(PrivacyRequestContext.sensitive_local_only()):
                scoped_res = routed.chat_json(
                    claim_id="C-7781",
                    agent_name="planner",
                    system_prompt="s",
                    user_prompt="u",
                    schema=PLANNER_PLAN_SCHEMA,
                )
            self.assertTrue(scoped_res["ok"])
            self.assertEqual(len(gem_spy.calls), 0)

        # ContextVar reset restores default behavior after leaving orchestrator scope
        after_res = routed.chat_json(
            claim_id="SYNTH-AFTER",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(after_res["ok"])
        self.assertEqual(after_res["telemetry"]["final_provider"], "gemini")

    def test_missing_context_non_human_authorizer_and_local_only_fail_closed(self) -> None:
        policy = CloudPrivacyPolicy(
            cloud_routing_enabled=True,
            local_only=False,
            allow_sensitive_claim_cloud=True,
            allow_synthetic_non_sensitive_cloud=True,
        )
        d_none = evaluate_cloud_privacy(policy, None)
        self.assertFalse(d_none.allowed)
        self.assertTrue(d_none.local_only_enforced)

        for bot_id in ("AUTO-1", "SYSTEM", "BOT-v1", "LLM", "AI_AGENT", "EXECUTOR", "pipeline-0"):
            with self.assertRaises(PermissionError, msg=bot_id):
                PrivacyRequestContext.authorized_sensitive_cloud(authorized_by=bot_id, reason="auto")
            bypass_ctx = PrivacyRequestContext(
                data_classification=CloudDataClassification.SENSITIVE_HEALTH_CLAIM,
                cloud_authorized=True,
                authorized_by=bot_id,
                reason="direct_bypass_attempt",
            )
            dec = evaluate_cloud_privacy(policy, bypass_ctx)
            self.assertFalse(dec.allowed, msg=bot_id)
            self.assertEqual(dec.reason, "non_human_authorizer_rejected")

        with self.assertRaises(ValueError):
            PrivacyRequestContext.authorized_sensitive_cloud(authorized_by="OFFICER-1", reason="   ")

        # local_only=True prevents escalation to cloud even with human authorization context
        gem_spy = _SpyAdapter("gemini", [_ok_resp(_valid_plan())])
        oll_fail = _SpyAdapter("ollama", [_err_resp("ollama_unavailable")])
        reg = ProviderRegistry()
        reg.register("gemini", gem_spy)
        reg.register("ollama", oll_fail)
        client_local = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(
                primary_provider="ollama",
                fallback_providers=("gemini",),
                privacy_policy=CloudPrivacyPolicy(
                    cloud_routing_enabled=True,
                    local_only=True,
                    allow_sensitive_claim_cloud=True,
                ),
            ),
            ollama_memory_guard=lambda _: MacMemoryCheckResult(ok=True, is_preload=False),
        )
        res = client_local.chat_json(
            claim_id="CLM-LO",
            agent_name="planner",
            system_prompt="PATIENT_NAME",
            user_prompt="BILL_DATA",
            schema=PLANNER_PLAN_SCHEMA,
            privacy_context=PrivacyRequestContext.authorized_sensitive_cloud(
                authorized_by="OFFICER-9",
                reason="manual_audit",
            ),
        )
        self.assertFalse(res["ok"])
        self.assertEqual(len(gem_spy.calls), 0)

    def test_audit_events_record_classification_local_only_and_exclude_phi(self) -> None:
        gem_spy = _SpyAdapter("gemini", [_ok_resp(_valid_plan("AUD-1"))])
        reg = ProviderRegistry()
        reg.register("gemini", gem_spy)
        client = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(
                primary_provider="gemini",
                privacy_policy=CloudPrivacyPolicy(
                    cloud_routing_enabled=True,
                    local_only=False,
                    allow_sensitive_claim_cloud=True,
                ),
            ),
        )
        client.chat_json(
            claim_id="AUD-BLK",
            agent_name="planner",
            system_prompt="PRIVATE_PHI_TOKEN",
            user_prompt="DIAGNOSIS_SECRET_VALUE",
            schema=PLANNER_PLAN_SCHEMA,
        )
        client.chat_json(
            claim_id="AUD-OK",
            agent_name="planner",
            system_prompt="PRIVATE_PHI_TOKEN",
            user_prompt="DIAGNOSIS_SECRET_VALUE",
            schema=PLANNER_PLAN_SCHEMA,
            privacy_context=PrivacyRequestContext.authorized_sensitive_cloud(
                authorized_by="OFFICER-42",
                reason="approved_deidentified_benchmark",
            ),
        )
        events = client.get_routing_events()
        self.assertEqual(len(events), 2)
        self.assertFalse(events[0]["privacy_decision"])
        self.assertEqual(events[0]["privacy_data_classification"], "sensitive_health_claim")
        self.assertTrue(events[0]["local_only_enforced"])
        self.assertTrue(events[1]["privacy_decision"])
        self.assertEqual(events[1]["privacy_authorized_by"], "OFFICER-42")
        self.assertEqual(events[1]["privacy_data_classification"], "sensitive_health_claim")
        self.assertFalse(events[1]["local_only_enforced"])
        dumped = json.dumps(events)
        self.assertNotIn("PRIVATE_PHI_TOKEN", dumped)
        self.assertNotIn("DIAGNOSIS_SECRET_VALUE", dumped)


class TestInvestigationCAmbiguousTimeoutSafety(unittest.TestCase):
    """Investigation C: verify pre-dispatch vs post-dispatch timeout certainty and anti-double-billing gate."""

    def test_outcome_certainty_classifier_distinguishes_pre_vs_post_dispatch(self) -> None:
        import httpx

        dummy_req = httpx.Request("POST", "https://api.example.test/v1/generate")

        class APITimeoutError(Exception):
            pass

        class APIConnectionError(Exception):
            pass

        # Pre-dispatch definitive failures
        self.assertEqual(
            classify_outcome_certainty(httpx.ConnectTimeout("connect timed out", request=dummy_req)),
            OutcomeCertainty.DEFINITIVE_FAILURE,
        )
        wrapped_connect = APITimeoutError("wrapped")
        wrapped_connect.__cause__ = httpx.ConnectTimeout("connect timed out", request=dummy_req)
        self.assertEqual(classify_outcome_certainty(wrapped_connect), OutcomeCertainty.DEFINITIVE_FAILURE)
        self.assertEqual(classify_outcome_certainty(ConnectionRefusedError("refused")), OutcomeCertainty.DEFINITIVE_FAILURE)
        self.assertEqual(
            classify_outcome_certainty(
                None,
                category=ProviderErrorCategory.NETWORK_TIMEOUT,
                message="pre_dispatch connect timeout",
            ),
            OutcomeCertainty.DEFINITIVE_FAILURE,
        )

        # Post-dispatch / ambiguous timeouts and stream drops
        self.assertEqual(
            classify_outcome_certainty(httpx.ReadTimeout("read timed out", request=dummy_req)),
            OutcomeCertainty.AMBIGUOUS_OUTCOME,
        )
        self.assertEqual(
            classify_outcome_certainty(httpx.WriteTimeout("write timed out", request=dummy_req)),
            OutcomeCertainty.AMBIGUOUS_OUTCOME,
        )
        self.assertEqual(
            classify_outcome_certainty(httpx.RemoteProtocolError("server closed connection", request=dummy_req)),
            OutcomeCertainty.AMBIGUOUS_OUTCOME,
        )
        self.assertEqual(classify_outcome_certainty(APITimeoutError("Request timed out.")), OutcomeCertainty.AMBIGUOUS_OUTCOME)
        self.assertEqual(classify_outcome_certainty(TimeoutError("timed out")), OutcomeCertainty.AMBIGUOUS_OUTCOME)
        self.assertEqual(classify_outcome_certainty(socket.timeout("timed out")), OutcomeCertainty.AMBIGUOUS_OUTCOME)
        self.assertEqual(classify_outcome_certainty(APIConnectionError("connection dropped")), OutcomeCertainty.AMBIGUOUS_OUTCOME)

        class _Http504(Exception):
            status_code = 504

        class _Http500(Exception):
            status_code = 500

        class _Http502(Exception):
            status_code = 502

        class _Http503(Exception):
            status_code = 503

        class _Http503PreDispatch(Exception):
            status_code = 503
            rejected_before_processing = True

        class _Http503HeaderPreDispatch(Exception):
            status_code = 503
            response = SimpleNamespace(status_code=503, headers={"x-rejected-before-processing": "true"})

        class InternalServerError(Exception):
            status_code = 500

        class ServerError(Exception):
            status_code = 503
            status = "UNAVAILABLE"

        self.assertEqual(classify_outcome_certainty(_Http504("Gateway Timeout")), OutcomeCertainty.AMBIGUOUS_OUTCOME)
        self.assertEqual(classify_outcome_certainty(_Http500("Internal Server Error")), OutcomeCertainty.AMBIGUOUS_OUTCOME)
        self.assertEqual(classify_outcome_certainty(_Http502("Bad Gateway")), OutcomeCertainty.AMBIGUOUS_OUTCOME)
        self.assertEqual(classify_outcome_certainty(_Http503("Service Unavailable")), OutcomeCertainty.AMBIGUOUS_OUTCOME)
        self.assertEqual(classify_outcome_certainty(InternalServerError("500")), OutcomeCertainty.AMBIGUOUS_OUTCOME)
        self.assertEqual(classify_outcome_certainty(ServerError("503 UNAVAILABLE")), OutcomeCertainty.AMBIGUOUS_OUTCOME)
        self.assertEqual(
            classify_outcome_certainty(_Http503PreDispatch("Service Unavailable")),
            OutcomeCertainty.DEFINITIVE_FAILURE,
        )
        self.assertEqual(
            classify_outcome_certainty(_Http503HeaderPreDispatch("Service Unavailable")),
            OutcomeCertainty.DEFINITIVE_FAILURE,
        )
        self.assertEqual(
            classify_outcome_certainty(_Http503("503 Service Unavailable: rejected before processing")),
            OutcomeCertainty.DEFINITIVE_FAILURE,
        )
        self.assertEqual(
            classify_outcome_certainty(None, category=ProviderErrorCategory.AUTH_ERROR, message="401"),
            OutcomeCertainty.DEFINITIVE_FAILURE,
        )
        self.assertEqual(
            classify_outcome_certainty(None, category=ProviderErrorCategory.RATE_LIMIT, message="429"),
            OutcomeCertainty.DEFINITIVE_FAILURE,
        )

    def test_gemini_and_groq_adapters_record_outcome_certainty(self) -> None:
        import httpx

        dummy_req = httpx.Request("POST", "https://api.example.test/v1/chat")

        class _GeminiClient:
            def __init__(self, exc: Exception) -> None:
                self._exc = exc
                self.models = self

            def generate_content(self, **_: Any) -> Any:
                raise self._exc

        class _GroqClient:
            def __init__(self, exc: Exception) -> None:
                self._exc = exc
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

            def _create(self, **_: Any) -> Any:
                raise self._exc

        g_amb = GeminiJsonAdapter(GeminiConfig(), client=_GeminiClient(httpx.ReadTimeout("read", request=dummy_req)))
        out_g_amb = g_amb.chat_json(
            claim_id="SYNTH-GA",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertFalse(out_g_amb["ok"])
        self.assertEqual(out_g_amb["error_type"], "NETWORK_TIMEOUT")
        self.assertEqual(out_g_amb["telemetry"]["outcome_certainty"], "AMBIGUOUS_OUTCOME")

        q_pre = GroqJsonAdapter(GroqConfig(), client=_GroqClient(httpx.ConnectTimeout("connect", request=dummy_req)))
        out_q_pre = q_pre.chat_json(
            claim_id="SYNTH-QP",
            agent_name="planner",
            system_prompt="s",
            user_prompt="u",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertFalse(out_q_pre["ok"])
        self.assertEqual(out_q_pre["error_type"], "NETWORK_TIMEOUT")
        self.assertEqual(out_q_pre["telemetry"]["outcome_certainty"], "DEFINITIVE_FAILURE")

    def test_ambiguous_timeout_blocks_key_rotation_and_provider_failover(self) -> None:
        store = InMemorySecretStore()
        km = APIKeyManager(secret_store=store)
        health = KeyHealthTracker()
        k1 = km.register_credential(
            provider="gemini",
            alias="gem-1",
            secret_reference="memory://g1",
            quota_domain="proj-1",
            priority=1,
            secret_value="AIzaFakeTimeoutKeyOne",
        )
        km.register_credential(
            provider="gemini",
            alias="gem-2",
            secret_reference="memory://g2",
            quota_domain="proj-2",
            priority=2,
            secret_value="AIzaFakeTimeoutKeyTwo",
        )

        called_keys: list[str] = []

        def make_gem(*, credential_id: str, **_: Any) -> _SpyAdapter:
            def _respond(**__: Any) -> dict[str, Any]:
                called_keys.append(credential_id)
                return _err_resp(
                    ProviderErrorCategory.NETWORK_TIMEOUT.value,
                    "ReadTimeout: upstream read timed out",
                    outcome_certainty=OutcomeCertainty.AMBIGUOUS_OUTCOME.value,
                )

            return _SpyAdapter("gemini", _respond)

        groq_spy = _SpyAdapter("groq", [_ok_resp(_valid_plan("SYNTH-AMB"))])
        oll_spy = _SpyAdapter("ollama", [_ok_resp(_valid_plan("SYNTH-AMB"))])
        reg = ProviderRegistry()
        reg.register("gemini", adapter_factory=make_gem)
        reg.register("groq", groq_spy)
        reg.register("ollama", oll_spy)

        client = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(
                primary_provider="gemini",
                fallback_providers=("groq", "ollama"),
                routes={"gemini": ProviderRouteConfig(provider="gemini", max_key_attempts=3)},
                privacy_policy=CloudPrivacyPolicy(
                    cloud_routing_enabled=True,
                    local_only=False,
                    allow_synthetic_non_sensitive_cloud=True,
                ),
            ),
            key_manager=km,
            health_tracker=health,
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
        )
        res = client.chat_json(
            claim_id="SYNTH-AMB",
            agent_name="planner",
            system_prompt="Exact system prompt",
            user_prompt="Exact user prompt",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_type"], "NETWORK_TIMEOUT")
        self.assertEqual(res["telemetry"]["outcome_certainty"], "AMBIGUOUS_OUTCOME")
        self.assertEqual(res["telemetry"]["attempts"], 1)
        # Blocked: did NOT rotate to gem-2 and did NOT fail over to Groq or Ollama
        self.assertEqual(called_keys, [k1.credential_id])
        self.assertEqual(len(groq_spy.calls), 0)
        self.assertEqual(len(oll_spy.calls), 0)
        self.assertNotEqual(health.get_snapshot(k1.credential_id).status, KeyHealthStatus.QUARANTINED)

        events = client.get_routing_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["outcome_certainty"], "AMBIGUOUS_OUTCOME")
        self.assertEqual(events[0]["fallback_reason"], "ambiguous_network_timeout_failover_blocked")

    def test_pre_dispatch_connect_timeout_and_429_401_fail_over_safely_and_opt_in_works(self) -> None:
        # 1. Pre-dispatch ConnectTimeout fails over safely and preserves inputs
        schema_copy = copy.deepcopy(PLANNER_PLAN_SCHEMA)
        gem_conn = _SpyAdapter(
            "gemini",
            [
                _err_resp(
                    ProviderErrorCategory.NETWORK_TIMEOUT.value,
                    "ConnectTimeout: connect timed out",
                    outcome_certainty=OutcomeCertainty.DEFINITIVE_FAILURE.value,
                )
            ],
        )
        grq_ok = _SpyAdapter("groq", [_ok_resp(_valid_plan("SYNTH-PRE"))])
        reg = ProviderRegistry()
        reg.register("gemini", gem_conn)
        reg.register("groq", grq_ok)
        client = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(
                primary_provider="gemini",
                fallback_providers=("groq",),
                privacy_policy=CloudPrivacyPolicy(
                    cloud_routing_enabled=True,
                    local_only=False,
                    allow_synthetic_non_sensitive_cloud=True,
                ),
            ),
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
        )
        res = client.chat_json(
            claim_id="SYNTH-PRE",
            agent_name="planner",
            system_prompt="SYS-1",
            user_prompt="USR-1",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["telemetry"]["final_provider"], "groq")
        self.assertEqual(grq_ok.calls[0]["system_prompt"], "SYS-1")
        self.assertEqual(grq_ok.calls[0]["user_prompt"], "USR-1")
        self.assertEqual(grq_ok.calls[0]["schema"], schema_copy)
        self.assertEqual(client.get_routing_events()[0]["outcome_certainty"], "DEFINITIVE_FAILURE")

        # 2. Explicit opt-in allow_ambiguous_failover=True permits failover while still logging AMBIGUOUS_OUTCOME
        gem_read = _SpyAdapter(
            "gemini",
            [
                _err_resp(
                    ProviderErrorCategory.NETWORK_TIMEOUT.value,
                    "ReadTimeout",
                    outcome_certainty=OutcomeCertainty.AMBIGUOUS_OUTCOME.value,
                )
            ],
        )
        grq_opt = _SpyAdapter("groq", [_ok_resp(_valid_plan("SYNTH-OPT"))])
        reg_opt = ProviderRegistry()
        reg_opt.register("gemini", gem_read)
        reg_opt.register("groq", grq_opt)
        client_opt = RoutedLLMClient(
            registry=reg_opt,
            config=RouterConfig(
                primary_provider="gemini",
                fallback_providers=("groq",),
                allow_ambiguous_failover=True,
                privacy_policy=CloudPrivacyPolicy(
                    cloud_routing_enabled=True,
                    local_only=False,
                    allow_synthetic_non_sensitive_cloud=True,
                ),
            ),
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
        )
        res_opt = client_opt.chat_json(
            claim_id="SYNTH-OPT",
            agent_name="planner",
            system_prompt="SYS-2",
            user_prompt="USR-2",
            schema=PLANNER_PLAN_SCHEMA,
        )
        self.assertTrue(res_opt["ok"])
        self.assertEqual(res_opt["telemetry"]["final_provider"], "groq")
        self.assertEqual(client_opt.get_routing_events()[0]["outcome_certainty"], "AMBIGUOUS_OUTCOME")

        # 3. Direct evaluate_failure_policy parity for 401/429 vs ambiguous unknown
        d401 = evaluate_failure_policy(ProviderErrorCategory.AUTH_ERROR)
        self.assertEqual(d401.action, FallbackAction.ROTATE_KEY_OR_FAILOVER)
        self.assertEqual(d401.outcome_certainty, OutcomeCertainty.DEFINITIVE_FAILURE)
        d429 = evaluate_failure_policy(ProviderErrorCategory.RATE_LIMIT)
        self.assertEqual(d429.action, FallbackAction.ROTATE_KEY_OR_FAILOVER)
        self.assertEqual(d429.outcome_certainty, OutcomeCertainty.DEFINITIVE_FAILURE)
        d_amb = evaluate_failure_policy(ProviderErrorCategory.NETWORK_TIMEOUT)
        self.assertEqual(d_amb.action, FallbackAction.STOP)
        self.assertEqual(d_amb.outcome_certainty, OutcomeCertainty.AMBIGUOUS_OUTCOME)

    def test_http_500_502_503_default_ambiguous_block_failover_rotation_and_quarantine(self) -> None:
        for status_code in (500, 502, 503):
            store = InMemorySecretStore()
            km = APIKeyManager(secret_store=store)
            health = KeyHealthTracker()
            k1 = km.register_credential(
                provider="gemini",
                alias="gem-5xx-1",
                secret_reference="memory://5xx1",
                quota_domain="proj-1",
                priority=1,
                secret_value="AIzaFakeServerKeyOne",
            )
            km.register_credential(
                provider="gemini",
                alias="gem-5xx-2",
                secret_reference="memory://5xx2",
                quota_domain="proj-2",
                priority=2,
                secret_value="AIzaFakeServerKeyTwo",
            )

            called_keys: list[str] = []

            class _ServerErr(Exception):
                def __init__(self, code: int) -> None:
                    self.status_code = code
                    super().__init__(f"HTTP {code} server error")

            def make_gem(*, credential_id: str, **_: Any) -> GeminiJsonAdapter:
                class _SDK:
                    def __init__(self) -> None:
                        self.models = self

                    def generate_content(self, **_: Any) -> Any:
                        called_keys.append(credential_id)
                        raise _ServerErr(status_code)

                return GeminiJsonAdapter(
                    GeminiConfig(),
                    credential_id=credential_id,
                    key_manager=km,
                    health_tracker=health,
                    client=_SDK(),
                )

            groq_spy = _SpyAdapter("groq", [_ok_resp(_valid_plan(f"SYNTH-{status_code}"))])
            oll_spy = _SpyAdapter("ollama", [_ok_resp(_valid_plan(f"SYNTH-{status_code}"))])
            reg = ProviderRegistry()
            reg.register("gemini", adapter_factory=make_gem)
            reg.register("groq", groq_spy)
            reg.register("ollama", oll_spy)

            client = RoutedLLMClient(
                registry=reg,
                config=RouterConfig(
                    primary_provider="gemini",
                    fallback_providers=("groq", "ollama"),
                    routes={"gemini": ProviderRouteConfig(provider="gemini", max_key_attempts=3)},
                    privacy_policy=CloudPrivacyPolicy(
                        cloud_routing_enabled=True,
                        local_only=False,
                        allow_synthetic_non_sensitive_cloud=True,
                    ),
                ),
                key_manager=km,
                health_tracker=health,
                default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
            )
            res = client.chat_json(
                claim_id=f"SYNTH-{status_code}",
                agent_name="planner",
                system_prompt="s",
                user_prompt="u",
                schema=PLANNER_PLAN_SCHEMA,
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_type"], ProviderErrorCategory.TRANSIENT_SERVER_ERROR.value)
            self.assertEqual(res["telemetry"]["outcome_certainty"], "AMBIGUOUS_OUTCOME")
            self.assertEqual(res["telemetry"]["attempts"], 1)
            self.assertEqual(called_keys, [k1.credential_id])
            self.assertEqual(len(groq_spy.calls), 0)
            self.assertEqual(len(oll_spy.calls), 0)
            self.assertNotEqual(health.get_snapshot(k1.credential_id).status, KeyHealthStatus.QUARANTINED)
            events = client.get_routing_events()
            self.assertEqual(events[-1]["outcome_certainty"], "AMBIGUOUS_OUTCOME")
            self.assertEqual(events[-1]["fallback_reason"], "ambiguous_transient_server_error_failover_blocked")

    def test_parallel_executor_privacy_context_propagation_and_no_unrestricted_fallback(self) -> None:
        c7781_docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        if not c7781_docs.exists():
            self.skipTest("C-7781 documents not generated")

        def _c7781_agent_dispatch(*, claim_id: str, agent_name: str, model: str) -> dict[str, Any]:
            if agent_name == "qwen_planner":
                return _ok_resp(_valid_plan(claim_id), model=model)
            if agent_name == "qwen_document_extraction":
                return _ok_resp(
                    {
                        "claim_id": claim_id,
                        "classifications": [
                            {"filename": "claim_form.pdf", "document_type": "claim_form", "evidence_quote": "Claim Form"},
                        ],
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
                            "room_rent_per_day": 8000.0,
                            "doctor_nursing": 40000.0,
                            "medicines": 25000.0,
                            "consumables": 6000.0,
                            "printed_bill_total": 103000.0,
                            "diagnosis_codes": ["J18.9"],
                            "procedure_codes": ["PROC-PULM-118"],
                        },
                        "inconsistencies": [],
                        "uncertainties": [],
                    },
                    model=model,
                )
            if agent_name == "qwen_policy_check":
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
                        "evidence": [{"clause": "Room Rent Limit", "quote": "5000 per day"}],
                    },
                    model=model,
                )
            if agent_name == "qwen_medical_code_check":
                return _ok_resp(
                    {
                        "diagnosis_codes": ["J18.9"],
                        "procedure_codes": ["PROC-PULM-118"],
                        "syntactically_valid_codes": ["J18.9", "PROC-PULM-118"],
                        "unsupported_or_invalid_codes": [],
                        "policy_coverage_conflicts": [],
                        "uncertain_mappings": [],
                        "requires_human_review": False,
                        "basis_explanation": "Matched catalog codes",
                    },
                    model=model,
                )
            if agent_name == "qwen_fraud_assessment":
                return _ok_resp(
                    {
                        "fraud_risk_level": "low",
                        "risk_score": 0.05,
                        "observed_indicators": [],
                        "uncertainty_notes": [],
                        "requires_human_review": False,
                        "confirmed_fraud": False,
                    },
                    model=model,
                )
            return _ok_resp(
                {
                    "action": "finalize_pending_human_decision",
                    "replan_reason": "Checks completed",
                    "tasks_to_rerun": [],
                    "escalation_notes": [],
                },
                model=model,
            )

        cloud_policy = CloudPrivacyPolicy(
            cloud_routing_enabled=True,
            local_only=False,
            allow_sensitive_claim_cloud=False,
            allow_synthetic_non_sensitive_cloud=True,
        )

        # Case 1: Unrestricted default_privacy_context on RoutedLLMClient must NOT leak into
        # Stage 5 parallel workers when AgentOrchestrator runs with sensitive_local_only().
        groq_blocked_spy = _SpyAdapter(
            "groq",
            lambda **kw: _c7781_agent_dispatch(claim_id=kw["claim_id"], agent_name=kw["agent_name"], model="openai/gpt-oss-120b"),
            model="openai/gpt-oss-120b",
        )
        oll_local_spy = _SpyAdapter(
            "ollama",
            lambda **kw: _c7781_agent_dispatch(claim_id=kw["claim_id"], agent_name=kw["agent_name"], model="qwen3:8b"),
            model="qwen3:8b",
        )
        reg1 = ProviderRegistry()
        reg1.register("groq", groq_blocked_spy)
        reg1.register("ollama", oll_local_spy)
        routed_permissive_default = RoutedLLMClient(
            registry=reg1,
            config=RouterConfig(
                primary_provider="groq",
                fallback_providers=("ollama",),
                privacy_policy=cloud_policy,
            ),
            default_privacy_context=PrivacyRequestContext.synthetic_test_request(),
            ollama_memory_guard=lambda _: MacMemoryCheckResult(ok=True, is_preload=False),
        )
        orch_sensitive = AgentOrchestrator(
            mode="qwen_full_agent_pipeline",
            routed_client=routed_permissive_default,
            privacy_context=PrivacyRequestContext.sensitive_local_only(),
            ocr_backend="tesseract",
        )
        res_sens = orch_sensitive.process_claim("C-7781", c7781_docs)
        self.assertEqual(len(groq_blocked_spy.calls), 0)
        worker_agents = {c["agent_name"] for c in oll_local_spy.calls}
        self.assertTrue({"qwen_policy_check", "qwen_medical_code_check", "qwen_fraud_assessment"}.issubset(worker_agents))
        self.assertTrue(all(ev["final_provider"] == "ollama" for ev in res_sens["routing_audit_events"]))
        self.assertTrue(all(ev["local_only_enforced"] is True and ev["privacy_decision"] is False for ev in res_sens["routing_audit_events"]))
        self.assertEqual(res_sens["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(res_sens["final_decision"])

        # Case 2: Authorized synthetic context on AgentOrchestrator propagates into all Stage 5
        # parallel workers even when RoutedLLMClient.default_privacy_context is restrictive local-only.
        groq_allowed_spy = _SpyAdapter(
            "groq",
            lambda **kw: _c7781_agent_dispatch(claim_id=kw["claim_id"], agent_name=kw["agent_name"], model="openai/gpt-oss-120b"),
            model="openai/gpt-oss-120b",
        )
        reg2 = ProviderRegistry()
        reg2.register("groq", groq_allowed_spy)
        routed_strict_default = RoutedLLMClient(
            registry=reg2,
            config=RouterConfig(
                primary_provider="groq",
                fallback_providers=(),
                privacy_policy=cloud_policy,
            ),
            default_privacy_context=PrivacyRequestContext.sensitive_local_only(),
        )
        orch_synth = AgentOrchestrator(
            mode="qwen_full_agent_pipeline",
            routed_client=routed_strict_default,
            privacy_context=PrivacyRequestContext.synthetic_test_request(cloud_authorized=True, reason="unit_test_synth"),
            ocr_backend="tesseract",
        )
        res_synth = orch_synth.process_claim("C-7781", c7781_docs)
        cloud_agents = {c["agent_name"] for c in groq_allowed_spy.calls}
        self.assertTrue({"qwen_planner", "qwen_document_extraction", "qwen_policy_check", "qwen_medical_code_check", "qwen_fraud_assessment"}.issubset(cloud_agents))
        self.assertEqual(res_synth["provisional_payout"], 63000.0)
        self.assertEqual(res_synth["recommended_action"], "RECOMMEND_APPROVAL_WITH_DEDUCTIONS")
        self.assertEqual(res_synth["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(res_synth["final_decision"])
        self.assertTrue(all(ev["final_provider"] == "groq" and ev["privacy_decision"] is True for ev in res_synth["routing_audit_events"]))

    def test_extraction_truncation_fail_closed_and_no_autonomous_decision(self) -> None:
        c7781_docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        if not c7781_docs.exists():
            self.skipTest("C-7781 documents not generated")

        call_agents: list[str] = []

        class _BranchingFakeGroq:
            def __init__(self) -> None:
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
                self.models = SimpleNamespace(retrieve=lambda m: {"id": m})

            def _create(self, **kwargs: Any) -> Any:
                name = kwargs["response_format"]["json_schema"]["name"]
                call_agents.append(name)
                if name == "qwen_planner":
                    body = json.dumps(_valid_plan("C-7781"))
                    return SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content=body), finish_reason="stop")],
                        usage=SimpleNamespace(prompt_tokens=200, completion_tokens=300, total_tokens=500),
                    )
                if name == "qwen_document_extraction":
                    return SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content='{"claim_id": "C-7781"'), finish_reason="length")],
                        usage=SimpleNamespace(prompt_tokens=900, completion_tokens=1024, total_tokens=1924),
                    )
                body = json.dumps(
                    {
                        "action": "escalate_technical_failure",
                        "replan_reason": "Document extraction truncated at token budget",
                        "tasks_to_rerun": [],
                        "escalation_notes": ["Completion token limit reached"],
                    }
                )
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=body), finish_reason="stop")],
                    usage=SimpleNamespace(prompt_tokens=250, completion_tokens=120, total_tokens=370),
                )

        reg = ProviderRegistry()
        reg.register("groq", GroqJsonAdapter(GroqConfig(), client=_BranchingFakeGroq()))
        routed = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(
                primary_provider="groq",
                fallback_providers=(),
                privacy_policy=CloudPrivacyPolicy(
                    cloud_routing_enabled=True,
                    local_only=False,
                    allow_synthetic_non_sensitive_cloud=True,
                ),
            ),
            default_privacy_context=PrivacyRequestContext.sensitive_local_only(),
        )
        orch = AgentOrchestrator(
            mode="qwen_full_agent_pipeline",
            routed_client=routed,
            privacy_context=PrivacyRequestContext.synthetic_test_request(),
            ocr_backend="tesseract",
        )
        res = orch.process_claim("C-7781", c7781_docs)
        self.assertEqual(call_agents, ["qwen_planner", "qwen_document_extraction", "qwen_planner_replan"])
        self.assertEqual(set(res["task_outputs"].keys()), {"TASK-001"})
        self.assertEqual(res["task_outputs"]["TASK-001"]["status"], "failed")
        self.assertEqual(res["task_outputs"]["TASK-001"]["failure_reason"], "INVALID_JSON")
        self.assertEqual(res["provisional_payout"], 0.0)
        self.assertEqual(res["recommended_action"], "RECOMMEND_ESCALATION")
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(res["final_outcome"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(res["final_decision"])
        self.assertIsNone(res["approved_payout"])
        self.assertTrue(res["requires_human_review"])


if __name__ == "__main__":
    unittest.main()
