"""Offline integration tests for Keychain-backed Groq, Hybrid, and Deterministic claim modes.

Uses mocked Groq SDK transports and synthetic temporary Keychain metadata stores so
CI / offline runs never touch live Groq API quota or Keychain secrets while verifying
strict JSON Schema validation, explicit fallback boundaries, C-7781 ₹63,000 parity,
privacy fail-closed enforcement, secret/alias/org redaction, and Streamlit UI wiring.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from suraksha_claim_processor.dashboard_data import (
    build_claim_monitor_view,
    build_provisional_claim_report_pdf,
    run_synthetic_claim_pipeline,
)
from suraksha_claim_processor.groq_service import (
    DEFAULT_GROQ_MODEL,
    GroqExtractionService,
    build_groq_extraction_router,
    scrub_sensitive_diagnostics,
)
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION, RecommendedAction
from suraksha_claim_processor.llm.credentials.manager import APIKeyManager
from suraksha_claim_processor.llm.credentials.secret_store import InMemorySecretStore
from suraksha_claim_processor.llm.privacy import PrivacyRequestContext
from suraksha_claim_processor.orchestrator import AgentOrchestrator

REPO_ROOT = Path(__file__).resolve().parent.parent


def _c7781_valid_groq_payload() -> dict:
    return {
        "claim_id": "C-7781",
        "classifications": [
            {"filename": "C-7781_claim_form.pdf", "document_type": "claim_form", "evidence_quote": "Claim Form"},
            {"filename": "C-7781_discharge_summary.pdf", "document_type": "discharge_summary", "evidence_quote": "Discharge Summary"},
            {"filename": "C-7781_hospital_bill.pdf", "document_type": "hospital_bill", "evidence_quote": "Final Hospital Bill"},
            {"filename": "C-7781_policy_schedule.pdf", "document_type": "policy_schedule", "evidence_quote": "Policy Schedule"},
            {"filename": "C-7781_prescription_or_lab.pdf", "document_type": "prescription_or_lab", "evidence_quote": "Lab Report"},
        ],
        "missing_documents": [],
        "duplicate_documents": [],
        "extracted_fields": {
            "claim_id": "C-7781",
            "patient_id": "PAT-7781",
            "policy_id": "SUR-HLT-2025-7781",
            "hospital_name": "Apex Care Multi-Specialty Hospital, Pune",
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
    }


def _mock_groq_completion(payload_dict: dict, *, prompt_tok: int = 2100, comp_tok: int = 850) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                finish_reason="stop",
                message=SimpleNamespace(content=json.dumps(payload_dict)),
            )
        ],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tok,
            completion_tokens=comp_tok,
            total_tokens=prompt_tok + comp_tok,
        ),
    )


def _temp_groq_key_manager(tmp_dir: str) -> tuple[APIKeyManager, str, str]:
    secret_val = "gsk_test_synthetic_never_real_secret_token_987654"
    alias = "groq-key-099"
    store = InMemorySecretStore()
    ref = f"memory://suraksha.llm.groq/{alias}"
    store.set_secret(ref, secret_val)
    mgr = APIKeyManager(
        secret_store=store,
        metadata_path=Path(tmp_dir) / "creds.json",
    )
    mgr.register_credential(
        provider="groq",
        alias=alias,
        secret_reference=ref,
        quota_domain="groq:default",
        enabled=True,
    )
    return mgr, alias, secret_val


class TestGroqPipelineIntegrationMocked(unittest.TestCase):
    """Verify Groq live-mode integration, schema enforcement, redaction, and explicit hybrid fallback."""

    def setUp(self) -> None:
        self.c7781_docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"

    def test_privacy_gate_blocks_groq_and_hybrid_when_sensitive_local_only(self) -> None:
        sdk_calls = 0

        def _fake_factory(**_kw):
            nonlocal sdk_calls
            sdk_calls += 1
            raise AssertionError("SDK client must never be called when privacy gate blocks cloud routing")

        with tempfile.TemporaryDirectory() as tmp:
            mgr, _, _ = _temp_groq_key_manager(tmp)
            router = build_groq_extraction_router(model=DEFAULT_GROQ_MODEL, key_manager=mgr, client_factory=_fake_factory)
            svc = GroqExtractionService(routed_client=router)

            for mode in ("groq", "hybrid"):
                orch = AgentOrchestrator(
                    mode=mode,
                    privacy_context=PrivacyRequestContext.sensitive_local_only(),
                    groq_service=svc,
                )
                res = orch.process_claim("C-7781", self.c7781_docs)
                self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
                self.assertIsNone(res["final_decision"])
                self.assertEqual(res["provisional_payout"], 0.0)
                self.assertIn("CLOUD_PRIVACY_BLOCKED", res["validation_failures"][0])
                self.assertFalse(res["groq_extraction"]["api_called"])
        self.assertEqual(sdk_calls, 0)

    def test_groq_mode_c7781_mock_succeeds_at_63000_and_redacts_secrets_aliases_orgs(self) -> None:
        observed_calls: list[dict] = []

        class _FakeGroqSDK:
            def __init__(self, **_kw) -> None:
                self.chat = SimpleNamespace(
                    completions=SimpleNamespace(create=self._create)
                )

            def _create(self, **kwargs):
                observed_calls.append(kwargs)
                return _mock_groq_completion(_c7781_valid_groq_payload())

        with tempfile.TemporaryDirectory() as tmp:
            mgr, alias, secret_val = _temp_groq_key_manager(tmp)
            router = build_groq_extraction_router(
                model=DEFAULT_GROQ_MODEL,
                key_manager=mgr,
                client_factory=lambda **_kw: _FakeGroqSDK(),
            )
            svc = GroqExtractionService(model=DEFAULT_GROQ_MODEL, routed_client=router)
            events: list[dict] = []
            res = run_synthetic_claim_pipeline(
                "C-7781",
                repo_root=REPO_ROOT,
                execution_mode="groq",
                groq_service=svc,
                progress_callback=events.append,
            )

        self.assertTrue(res["ok"], msg=res)
        self.assertEqual(len(observed_calls), 1)
        self.assertEqual(observed_calls[0]["model"], DEFAULT_GROQ_MODEL)
        self.assertEqual(observed_calls[0]["max_completion_tokens"], 4096)
        self.assertEqual(observed_calls[0]["response_format"]["type"], "json_schema")
        self.assertTrue(observed_calls[0]["response_format"]["json_schema"]["strict"])

        self.assertEqual(res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertIsNone(res["final_decision"])
        self.assertIsNone(res["approved_payout"])
        self.assertEqual(res["recommended_action"], RecommendedAction.RECOMMEND_APPROVAL_WITH_DEDUCTIONS.value)
        self.assertEqual(res["provisional_payout"], 63000.0)
        self.assertEqual(res["task_outputs"]["TASK-005"]["expected_payout"], 0.0)
        self.assertFalse(res["task_outputs"]["TASK-004"]["confirmed_fraud"])

        gx = res["groq_extraction"]
        self.assertTrue(gx["api_called"])
        self.assertEqual(gx["llm_stage_status"], "success")
        self.assertFalse(gx["fallback_used"])
        self.assertEqual(gx["telemetry"]["prompt_tokens"], 2100)
        self.assertEqual(gx["telemetry"]["completion_tokens"], 850)
        self.assertEqual(gx["telemetry"]["total_tokens"], 2950)
        self.assertIn("groq_api_completed", [e["event"] for e in events])

        # Verify zero API keys, aliases, org IDs, or host paths leak in pipeline result or PDF
        dumped = json.dumps(res)
        self.assertNotIn(secret_val, dumped)
        self.assertNotIn(alias, dumped)
        self.assertNotIn("cred-", dumped)
        self.assertNotIn("groq:default", dumped)
        self.assertNotIn(str(REPO_ROOT), dumped)

        mon = build_claim_monitor_view(res)
        self.assertTrue(mon["groq_summary"]["enabled_in_mode"])
        self.assertTrue(mon["groq_summary"]["api_called"])
        self.assertEqual(mon["groq_summary"]["total_tokens"], 2950)
        pdf_bytes = build_provisional_claim_report_pdf(res)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))

    def test_strict_groq_failure_never_silently_falls_back_while_hybrid_logs_explicit_fallback(self) -> None:
        class _FailingGroqSDK:
            def __init__(self, **_kw) -> None:
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

            def _create(self, **_kwargs):
                raise RuntimeError(
                    "Rate limit exceeded on groq-key-099 org_testorg123 with gsk_secret_should_never_appear"
                )

        with tempfile.TemporaryDirectory() as tmp:
            mgr, alias, secret_val = _temp_groq_key_manager(tmp)
            router = build_groq_extraction_router(
                model=DEFAULT_GROQ_MODEL,
                key_manager=mgr,
                client_factory=lambda **_kw: _FailingGroqSDK(),
            )
            svc = GroqExtractionService(model=DEFAULT_GROQ_MODEL, routed_client=router, max_retries=0)

            # 1. Strict groq mode: MUST fail TASK-001, skip downstream tasks, zero fallback
            strict_res = run_synthetic_claim_pipeline(
                "C-7781",
                repo_root=REPO_ROOT,
                execution_mode="groq",
                groq_service=svc,
            )
            self.assertTrue(strict_res["ok"])
            self.assertEqual(strict_res["task_outputs"]["TASK-001"]["status"], "failed")
            self.assertFalse(strict_res["groq_extraction"]["fallback_used"])
            self.assertEqual(strict_res["groq_extraction"]["llm_stage_status"], "failed")
            self.assertEqual(strict_res["recommended_action"], RecommendedAction.RECOMMEND_ESCALATION.value)
            self.assertEqual(strict_res["provisional_payout"], 0.0)
            self.assertEqual(strict_res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
            self.assertTrue(all(t["status"] == "skipped" for t in strict_res["trace"][1:]))

            # Ensure error strings scrubbed API secret, alias, and org ID
            dumped_strict = json.dumps(strict_res)
            self.assertNotIn(secret_val, dumped_strict)
            self.assertNotIn(alias, dumped_strict)
            self.assertNotIn("org_testorg123", dumped_strict)
            self.assertIn("[REDACTED_ORG_ID]", dumped_strict)

            # 2. Hybrid mode: MUST fall back explicitly to deterministic OCR and preserve C-7781 INR 63,000
            router2 = build_groq_extraction_router(
                model=DEFAULT_GROQ_MODEL,
                key_manager=mgr,
                client_factory=lambda **_kw: _FailingGroqSDK(),
            )
            svc2 = GroqExtractionService(model=DEFAULT_GROQ_MODEL, routed_client=router2, max_retries=0)
            hyb_events: list[dict] = []
            hyb_res = run_synthetic_claim_pipeline(
                "C-7781",
                repo_root=REPO_ROOT,
                execution_mode="hybrid",
                groq_service=svc2,
                progress_callback=hyb_events.append,
            )
            self.assertTrue(hyb_res["ok"])
            self.assertTrue(hyb_res["groq_extraction"]["fallback_used"])
            self.assertIsNotNone(hyb_res["groq_extraction"]["fallback_reason"])
            self.assertEqual(hyb_res["provisional_payout"], 63000.0)
            self.assertEqual(hyb_res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
            self.assertIn("fallback_activated", [e["event"] for e in hyb_events])
            self.assertIn("groq_fallback_to_deterministic", [e["event_type"] for e in hyb_res["audit_events"]])

    def test_schema_validation_rejects_malformed_json_in_groq_mode(self) -> None:
        bad_payload = _c7781_valid_groq_payload()
        del bad_payload["extracted_fields"]["printed_bill_total"]

        class _BadSchemaGroqSDK:
            def __init__(self, **_kw) -> None:
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

            def _create(self, **_kwargs):
                return _mock_groq_completion(bad_payload)

        with tempfile.TemporaryDirectory() as tmp:
            mgr, _, _ = _temp_groq_key_manager(tmp)
            router = build_groq_extraction_router(
                model=DEFAULT_GROQ_MODEL,
                key_manager=mgr,
                client_factory=lambda **_kw: _BadSchemaGroqSDK(),
            )
            svc = GroqExtractionService(model=DEFAULT_GROQ_MODEL, routed_client=router, max_retries=0)
            res = run_synthetic_claim_pipeline(
                "C-7781",
                repo_root=REPO_ROOT,
                execution_mode="groq",
                groq_service=svc,
            )
            self.assertEqual(res["task_outputs"]["TASK-001"]["status"], "failed")
            self.assertFalse(res["groq_extraction"]["telemetry"]["schema_valid"])
            self.assertFalse(res["groq_extraction"]["fallback_used"])
            self.assertEqual(res["provisional_payout"], 0.0)

    def test_hybrid_partial_field_fallback_recovers_missing_room_rent_transparently(self) -> None:
        partial = _c7781_valid_groq_payload()
        partial["extracted_fields"]["room_rent_per_day"] = None

        class _PartialGroqSDK:
            def __init__(self, **_kw) -> None:
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

            def _create(self, **_kwargs):
                return _mock_groq_completion(partial)

        with tempfile.TemporaryDirectory() as tmp:
            mgr, _, _ = _temp_groq_key_manager(tmp)
            # In strict groq mode, missing required room_rent_per_day must escalate cleanly
            r_strict = build_groq_extraction_router(
                model=DEFAULT_GROQ_MODEL,
                key_manager=mgr,
                client_factory=lambda **_kw: _PartialGroqSDK(),
            )
            strict_res = run_synthetic_claim_pipeline(
                "C-7781",
                repo_root=REPO_ROOT,
                execution_mode="groq",
                groq_service=GroqExtractionService(model=DEFAULT_GROQ_MODEL, routed_client=r_strict, max_retries=0),
            )
            self.assertEqual(strict_res["task_outputs"]["TASK-001"]["status"], "failed")
            self.assertEqual(strict_res["provisional_payout"], 0.0)

            # In hybrid mode, deterministic OCR supplies missing room_rent_per_day with explicit provenance
            r_hyb = build_groq_extraction_router(
                model=DEFAULT_GROQ_MODEL,
                key_manager=mgr,
                client_factory=lambda **_kw: _PartialGroqSDK(),
            )
            hyb_res = run_synthetic_claim_pipeline(
                "C-7781",
                repo_root=REPO_ROOT,
                execution_mode="hybrid",
                groq_service=GroqExtractionService(model=DEFAULT_GROQ_MODEL, routed_client=r_hyb, max_retries=0),
            )
            self.assertTrue(hyb_res["groq_extraction"]["fallback_used"])
            self.assertIn("room_rent_per_day", hyb_res["groq_extraction"]["fallback_reason"])
            self.assertEqual(hyb_res["provisional_payout"], 63000.0)
            rr_row = next(r for r in hyb_res["groq_extraction"]["field_provenance"] if r["field"] == "room_rent_per_day")
            self.assertEqual(rr_row["source"], "fallback_deterministic_ocr")
            self.assertEqual(rr_row["validation_status"], "fallback_applied")

    def test_streamlit_apptest_groq_and_hybrid_modes_with_mock_service(self) -> None:
        try:
            from streamlit.testing.v1 import AppTest
        except ImportError:
            self.skipTest("Optional [dashboard] extra (streamlit) is not installed")

        c7781_ok_return = {
            "ok": True,
            "status": "success",
            "provider": "groq",
            "model": DEFAULT_GROQ_MODEL,
            "api_called": True,
            "llm_interpretation": _c7781_valid_groq_payload(),
            "hallucinations_detected": [],
            "truncated_input": False,
            "telemetry": {
                "provider": "groq",
                "model": DEFAULT_GROQ_MODEL,
                "api_called": True,
                "ok": True,
                "schema_valid": True,
                "latency_ms": 1420.5,
                "prompt_tokens": 2100,
                "completion_tokens": 850,
                "total_tokens": 2950,
                "finish_reason": "stop",
                "truncated": False,
                "retry_count": 0,
            },
        }
        hybrid_fail_return = {
            "ok": False,
            "status": "failed",
            "provider": "groq",
            "model": DEFAULT_GROQ_MODEL,
            "api_called": True,
            "error_type": "rate_limit",
            "error_message": "Simulated 429 rate limit",
            "hallucinations_detected": [],
            "truncated_input": False,
            "telemetry": {
                "provider": "groq",
                "model": DEFAULT_GROQ_MODEL,
                "api_called": True,
                "ok": False,
                "schema_valid": False,
                "latency_ms": 210.0,
                "prompt_tokens": None,
                "completion_tokens": None,
                "total_tokens": None,
                "error_category": "rate_limit",
                "error_message": "Simulated 429 rate limit",
            },
        }

        app_path = REPO_ROOT / "scripts" / "streamlit_app.py"
        at = AppTest.from_file(str(app_path), default_timeout=25.0)
        at.run()
        at.sidebar.radio[0].set_value("Run a Synthetic Claim")
        at.run()

        with patch(
            "suraksha_claim_processor.groq_service.GroqExtractionService.extract_claim_documents",
            return_value=c7781_ok_return,
        ):
            groq_opt = next(o for o in at.selectbox[1].options if "Groq Live" in o)
            at.selectbox[1].set_value(groq_opt)
            at.run()
            at.button[0].click()
            at.run()
            self.assertFalse(at.exception, msg=str(at.exception))
            metric_vals = [str(m.value) for m in at.metric]
            self.assertTrue(any("63,000" in v for v in metric_vals), msg=metric_vals)
            self.assertTrue(any("openai/gpt-oss-120b" in v for v in metric_vals), msg=metric_vals)
            self.assertTrue(any("Live Groq API Request Succeeded" in str(s.value) for s in at.success))

        with patch(
            "suraksha_claim_processor.groq_service.GroqExtractionService.extract_claim_documents",
            return_value=hybrid_fail_return,
        ):
            hyb_opt = next(o for o in at.selectbox[1].options if "Hybrid Mode" in o)
            at.selectbox[1].set_value(hyb_opt)
            at.run()
            at.button[0].click()
            at.run()
            self.assertFalse(at.exception, msg=str(at.exception))
            self.assertTrue(any("Explicit Hybrid Fallback Activated" in str(w.value) for w in at.warning))
            self.assertTrue(any("63,000" in str(m.value) for m in at.metric))

    def test_scrub_sensitive_diagnostics_preserves_enums_and_redacts_identifiers(self) -> None:
        from suraksha_claim_processor.models import ExecutorName

        raw = {
            "executor": ExecutorName.PAYOUT_CALCULATOR,
            "alias": "groq-key-001",
            "credential_id": "cred-abc123",
            "org_id": "org_123456",
            "nested": {"msg": "Error on groq-key-004 for org_abcd1234 key gsk_1234567890abcdef"},
        }
        cleaned = scrub_sensitive_diagnostics(raw)
        self.assertEqual(cleaned["executor"], "payout_calculator")
        self.assertNotIn("alias", cleaned)
        self.assertNotIn("credential_id", cleaned)
        self.assertNotIn("org_id", cleaned)
        self.assertNotIn("groq-key-004", cleaned["nested"]["msg"])
        self.assertNotIn("org_abcd1234", cleaned["nested"]["msg"])
        self.assertNotIn("gsk_1234567890abcdef", cleaned["nested"]["msg"])


if __name__ == "__main__":
    unittest.main()
