"""Deterministic End-to-End Acceptance Scenarios A-L (Section 17 verification)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from suraksha_claim_processor.financials import (
    calculate_payout,
    calculate_shared_policy_payouts,
)
from suraksha_claim_processor.human_review import (
    WORKFLOW_PENDING_HUMAN_DECISION,
    HumanDecisionType,
    IssueCategory,
    RecommendedAction,
)
from suraksha_claim_processor.llm import (
    CloudPrivacyPolicy,
    MacMemoryCheckResult,
    PrivacyRequestContext,
    ProviderRegistry,
    ProviderRouteConfig,
    RoutedLLMClient,
    RouterConfig,
)
from suraksha_claim_processor.llm.credentials import (
    APIKeyManager,
    InMemorySecretStore,
    KeyHealthStatus,
    KeyHealthTracker,
)
from suraksha_claim_processor.llm.providers import (
    GeminiConfig,
    GeminiJsonAdapter,
    GroqConfig,
    GroqJsonAdapter,
    ProviderErrorCategory,
)
from suraksha_claim_processor.orchestrator import AgentOrchestrator
from suraksha_claim_processor.runner import ClaimPipelineRunner

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestEndToEndAcceptanceScenarios(unittest.TestCase):
    """Explicit verification of Acceptance Scenarios A through L from Section 17."""

    def setUp(self) -> None:
        self.runner = ClaimPipelineRunner()

    def _run_split_claim(self, claim_id: str, split: str = "test") -> tuple[dict[str, Any], dict[str, Any]]:
        docs_dir = REPO_ROOT / "data" / "generated" / split / "claims" / claim_id
        ann_path = REPO_ROOT / "data" / "annotations" / split / f"{claim_id}.json"
        if not docs_dir.exists() or not ann_path.exists():
            self.skipTest(f"Synthetic bundle missing for {claim_id}")
        gt = json.loads(ann_path.read_text(encoding="utf-8"))
        res = self.runner.process_claim_directory(claim_id, docs_dir)
        return res, gt

    def test_scenario_a_valid_claim(self) -> None:
        res, gt = self._run_split_claim("CLM-0217")
        self.assertEqual(res["missing_documents"], [])
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(res["final_decision"])
        self.assertEqual(res["recommended_action"], RecommendedAction.RECOMMEND_APPROVAL.value)
        self.assertAlmostEqual(
            res["provisional_payout"],
            gt["financial_reconciliation"]["expected_payout"],
            places=2,
        )

    def test_scenario_b_missing_mandatory_document(self) -> None:
        res, _ = self._run_split_claim("CLM-0218")
        self.assertIn("hospital_bill", res["missing_documents"])
        self.assertEqual(res["provisional_payout"], 0.0)
        self.assertEqual(res["recommended_action"], RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value)
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)

    def test_scenario_c_duplicate_bill(self) -> None:
        res, _ = self._run_split_claim("CLM-0227")
        self.assertIn("hospital_bill", res["duplicate_documents"])
        self.assertEqual(res["provisional_payout"], 0.0)
        self.assertEqual(res["recommended_action"], RecommendedAction.RECOMMEND_ESCALATION.value)
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)

    def test_scenario_d_ocr_ambiguity_unreadable_amounts(self) -> None:
        res, _ = self._run_split_claim("CLM-0242")
        self.assertEqual(res["provisional_payout"], 0.0)
        self.assertEqual(res["recommended_action"], RecommendedAction.RECOMMEND_ESCALATION.value)
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertTrue(
            any(
                i.get("issue_type") == "unreadable_bill_amounts"
                for i in res.get("consistency_issues", [])
            )
            or res["task_outputs"]["TASK-005"]["status"] == "failed"
        )

    def test_scenario_e_policy_exclusion_and_expired_policy_human_authority(self) -> None:
        res, _ = self._run_split_claim("CLM-0222")
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(res["final_decision"])
        self.assertIn(IssueCategory.POLICY_EXPIRED.value, res["issue_categories"])
        self.assertTrue(res["task_outputs"]["TASK-002"]["reasons"])

    def test_scenario_f_high_fraud_risk_never_proves_fraud(self) -> None:
        res, _ = self._run_split_claim("CLM-0238")
        fraud = res["task_outputs"]["TASK-004"]
        self.assertEqual(fraud["fraud_risk_level"], "high")
        self.assertGreaterEqual(fraud["risk_score"], 0.55)
        self.assertTrue(fraud["indicators"])
        self.assertFalse(fraud["confirmed_fraud"])
        self.assertEqual(res["recommended_action"], RecommendedAction.RECOMMEND_ESCALATION.value)
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)

    def test_scenario_g_incorrect_bill_total(self) -> None:
        res, _ = self._run_split_claim("CLM-0213")
        self.assertEqual(res["provisional_payout"], 0.0)
        self.assertEqual(res["recommended_action"], RecommendedAction.RECOMMEND_ESCALATION.value)
        self.assertIn(IssueCategory.BILL_DISCREPANCY.value, res["issue_categories"])

    def test_scenario_h_exhausted_sum_insured(self) -> None:
        res = calculate_payout(
            stay_days=3,
            room_rent_per_day=5000.0,
            doctor_nursing=20000.0,
            medicines=10000.0,
            consumables=0.0,
            sum_insured=200000.0,
            prior_utilized_sum_insured=200000.0,
            room_rent_limit=5000.0,
            co_payment_pct=10.0,
            consumables_covered=True,
        )
        self.assertEqual(res["expected_eligible_amount"], 0.0)
        self.assertEqual(res["expected_payout"], 0.0)
        seq = calculate_shared_policy_payouts(
            claims=[
                {"claim_id": "A", "stay_days": 2, "room_rent_per_day": 5000, "doctor_nursing": 40000, "medicines": 0, "consumables": 0},
                {"claim_id": "B", "stay_days": 1, "room_rent_per_day": 5000, "doctor_nursing": 10000, "medicines": 0, "consumables": 0},
            ],
            annual_sum_insured=50000.0,
            room_rent_limit=5000.0,
            co_payment_pct=0.0,
            consumables_covered=True,
        )
        self.assertEqual(seq["claim_results"][0]["expected_payout"], 50000.0)
        self.assertTrue(seq["claim_results"][1]["sum_insured_exhausted_before"])
        self.assertEqual(seq["claim_results"][1]["expected_payout"], 0.0)

    def test_scenario_i_provider_failures_and_ambiguous_stop(self) -> None:
        store = InMemorySecretStore()
        km = APIKeyManager(secret_store=store)
        health = KeyHealthTracker()
        k1 = km.register_credential(
            provider="gemini",
            alias="g1",
            secret_reference="memory://g1",
            quota_domain="proj-1",
            priority=1,
            secret_value="AIzaFakeKey1000000000",
        )
        k2 = km.register_credential(
            provider="gemini",
            alias="g2",
            secret_reference="memory://g2",
            quota_domain="proj-2",
            priority=2,
            secret_value="AIzaFakeKey2000000000",
        )

        # 401 on k1 -> quarantine k1, 429 on k2 -> cooldown k2, Groq succeeds
        def gem_factory_auth_rate(*, credential_id: str, **_: Any) -> Any:
            err_type = (
                ProviderErrorCategory.AUTH_ERROR.value
                if credential_id == k1.credential_id
                else ProviderErrorCategory.RATE_LIMIT.value
            )
            return SimpleNamespace(
                provider_name="gemini",
                config=GeminiConfig(),
                check_availability=lambda: {"reachable": True, "model_present": True},
                get_call_logs=lambda: [],
                chat_json=lambda **__: {
                    "ok": False,
                    "error_type": err_type,
                    "error_message": f"{err_type} failure",
                    "telemetry": {"outcome_certainty": "DEFINITIVE_FAILURE"},
                },
            )

        groq_calls: list[str] = []
        groq_ok = SimpleNamespace(
            provider_name="groq",
            config=GroqConfig(),
            check_availability=lambda: {"reachable": True, "model_present": True},
            get_call_logs=lambda: [],
            chat_json=lambda **kw: groq_calls.append(kw["claim_id"])
            or {"ok": True, "data": {"ok": True}, "telemetry": {"model": "openai/gpt-oss-120b"}},
        )
        reg = ProviderRegistry()
        reg.register("gemini", adapter_factory=gem_factory_auth_rate)
        reg.register("groq", groq_ok)
        client = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(
                primary_provider="gemini",
                fallback_providers=("groq",),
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
            claim_id="SCEN-I-1",
            agent_name="test",
            system_prompt="s",
            user_prompt="u",
            schema={"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}},
        )
        self.assertTrue(res["ok"])
        self.assertEqual(health.get_snapshot(k1.credential_id).status, KeyHealthStatus.QUARANTINED)
        self.assertEqual(health.get_snapshot(k2.credential_id).status, KeyHealthStatus.COOLDOWN)
        self.assertEqual(groq_calls, ["SCEN-I-1"])

        # Ambiguous HTTP 503 on fresh healthy key stops without rotation or Groq fallback
        k3 = km.register_credential(
            provider="gemini",
            alias="g3",
            secret_reference="memory://g3",
            quota_domain="proj-3",
            priority=3,
            secret_value="AIzaFakeKey3000000000",
        )
        reg.register(
            "gemini",
            replace=True,
            adapter_factory=lambda **_: SimpleNamespace(
                provider_name="gemini",
                config=GeminiConfig(),
                check_availability=lambda: {"reachable": True, "model_present": True},
                get_call_logs=lambda: [],
                chat_json=lambda **__: {
                    "ok": False,
                    "error_type": ProviderErrorCategory.TRANSIENT_SERVER_ERROR.value,
                    "error_message": "503 Service Unavailable",
                    "telemetry": {"outcome_certainty": "AMBIGUOUS_OUTCOME"},
                },
            ),
        )
        groq_calls.clear()
        res_503 = client.chat_json(
            claim_id="SCEN-I-503",
            agent_name="test",
            system_prompt="s",
            user_prompt="u",
            schema={"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}},
        )
        self.assertFalse(res_503["ok"])
        self.assertEqual(res_503["telemetry"]["outcome_certainty"], "AMBIGUOUS_OUTCOME")
        self.assertEqual(groq_calls, [])
        self.assertNotEqual(health.get_snapshot(k3.credential_id).status, KeyHealthStatus.QUARANTINED)

    def test_scenario_j_privacy_restriction_and_direct_injection_blocked(self) -> None:
        cloud_calls = {"count": 0}

        class _FakeClient:
            def __init__(self) -> None:
                self.models = self
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

            def generate_content(self, **_: Any) -> Any:
                cloud_calls["count"] += 1
                return SimpleNamespace(text="{}")

            def _create(self, **_: Any) -> Any:
                cloud_calls["count"] += 1
                return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))])

        with tempfile.TemporaryDirectory() as tmp:
            docs = Path(tmp) / "docs"
            docs.mkdir(parents=True, exist_ok=True)
            for adapter in (
                GeminiJsonAdapter(GeminiConfig(), client=_FakeClient()),
                GroqJsonAdapter(GroqConfig(), client=_FakeClient()),
            ):
                orch = AgentOrchestrator(mode="qwen_full_agent_pipeline", llm_client=adapter)
                res = orch.process_claim("CLM-PRIV", docs)
                self.assertEqual(cloud_calls["count"], 0)
                self.assertTrue(any("CLOUD_PRIVACY_BLOCKED" in x for x in res["validation_failures"]))

        # Authorized synthetic test request succeeds via routed client while sensitive default stays local
        cloud_spy = SimpleNamespace(
            provider_name="gemini",
            config=GeminiConfig(),
            check_availability=lambda: {"reachable": True, "model_present": True},
            get_call_logs=lambda: [],
            chat_json=lambda **_: {"ok": True, "data": {"ok": True}, "telemetry": {"model": "gemini-3.8-flash"}},
        )
        local_spy = SimpleNamespace(
            provider_name="ollama",
            config=SimpleNamespace(model="qwen3:8b", base_url="http://localhost:11434"),
            check_availability=lambda: {"reachable": True, "model_present": True},
            get_call_logs=lambda: [],
            chat_json=lambda **_: {"ok": True, "data": {"ok": True}, "telemetry": {"model": "qwen3:8b"}},
        )
        reg = ProviderRegistry()
        reg.register("gemini", cloud_spy)
        reg.register("ollama", local_spy)
        routed = RoutedLLMClient(
            registry=reg,
            config=RouterConfig(
                primary_provider="gemini",
                fallback_providers=("ollama",),
                privacy_policy=CloudPrivacyPolicy(
                    cloud_routing_enabled=True,
                    local_only=False,
                    allow_synthetic_non_sensitive_cloud=True,
                ),
            ),
            ollama_memory_guard=lambda _: MacMemoryCheckResult(ok=True, is_preload=False),
        )
        sens = routed.chat_json(
            claim_id="SENS",
            agent_name="test",
            system_prompt="s",
            user_prompt="u",
            schema={"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}},
        )
        self.assertEqual(sens["telemetry"]["final_provider"], "ollama")
        synth = routed.chat_json(
            claim_id="SYNTH",
            agent_name="test",
            system_prompt="s",
            user_prompt="u",
            schema={"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}},
            privacy_context=PrivacyRequestContext.synthetic_test_request(),
        )
        self.assertEqual(synth["telemetry"]["final_provider"], "gemini")

    def test_scenario_k_c7781_exact_payout_and_intermediates(self) -> None:
        docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        if not docs.exists():
            self.skipTest("C-7781 docs absent")
        res = self.runner.process_claim_directory("C-7781", docs)
        pay = res["task_outputs"]["TASK-005"]
        self.assertEqual(pay["reconciled_line_items_total"], 103000.0)
        self.assertEqual(pay["room_rent_excess_deduction"], 12000.0)
        self.assertEqual(pay["proportionate_deduction"], 15000.0)
        self.assertEqual(pay["excluded_consumables_deduction"], 6000.0)
        self.assertEqual(pay["expected_eligible_amount"], 70000.0)
        self.assertEqual(pay["co_payment_deduction"], 7000.0)
        self.assertEqual(res["provisional_payout"], 63000.0)
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)

    def test_scenario_l_human_decision_authority_enforced(self) -> None:
        docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
        if not docs.exists():
            self.skipTest("C-7781 docs absent")
        res = self.runner.process_claim_directory("C-7781", docs)
        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(res["final_decision"])

        for bad_actor in ("AUTO-1", "BOT", "SYSTEM_1", "UNAUTHORIZED-USER"):
            with self.assertRaises(PermissionError):
                self.runner.record_human_decision(
                    res,
                    officer_id=bad_actor,
                    decision=HumanDecisionType.REJECT,
                    decision_reason="Blocked automation",
                )

        finalized = self.runner.record_human_decision(
            res,
            officer_id="OFFICER-101",
            decision=HumanDecisionType.APPROVE_WITH_DEDUCTIONS,
            decision_reason="Verified C-7781 payable INR 63,000",
        )
        self.assertEqual(finalized["final_decision"], "APPROVED_WITH_DEDUCTIONS")
        self.assertEqual(finalized["approved_payout"], 63000.0)
        self.assertEqual(len(finalized["audit_history"]), 1)


if __name__ == "__main__":
    unittest.main()
