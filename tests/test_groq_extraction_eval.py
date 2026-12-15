"""Offline mocked unit tests for the Groq-only extraction evaluation harness."""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from suraksha_claim_processor.agent_schemas import DOCUMENT_INTERPRETATION_SCHEMA
from suraksha_claim_processor.groq_extraction_eval import (
    EXPANDED_ROOT,
    EXTRACTION_SYSTEM_PROMPT,
    ExtractionResponseCache,
    aggregate_by_scenario,
    aggregate_model_eval_metrics,
    build_groq_routed_client,
    estimate_groq_cost_usd,
    load_eval_claim_bundle,
    run_groq_extraction_for_claim,
    score_extraction_prediction,
    select_pilot_validation_claims,
    select_validation_scanned_multipage_claims,
    validate_eval_model,
    validate_eval_split,
    verify_synthetic_privacy_gate,
)
from suraksha_claim_processor.llm.credentials.manager import APIKeyManager
from suraksha_claim_processor.llm.credentials.secret_store import InMemorySecretStore
from suraksha_claim_processor.llm.providers.errors import (
    ProviderErrorCategory,
    classify_provider_exception,
)


def _make_keychain_fixture(tmpdir: Path, *, enable_key3: bool = False) -> tuple[APIKeyManager, Path]:
    meta_path = tmpdir / "llm_credentials.json"
    audit_path = tmpdir / "llm_credentials_audit.jsonl"
    store = InMemorySecretStore(scheme="keychain")
    mgr = APIKeyManager(secret_store=store, metadata_path=meta_path, audit_log_path=audit_path)
    for i in range(1, 7):
        alias = f"groq-key-00{i}"
        ref = f"keychain://suraksha.llm.groq/{alias}"
        store.set_secret(ref, f"SYNTH_TEST_SECRET_{i}")
        meta = mgr.register_credential(
            provider="groq",
            alias=alias,
            secret_reference=ref,
            quota_domain="groq:default",
            enabled=True,
        )
        if i == 3 and not enable_key3:
            mgr.disable_credential(meta.credential_id)
    return mgr, meta_path


class _RateLimitOnceThenSuccessSDK:
    """Mock Groq SDK raising 429 once then returning valid strict JSON matching schema."""

    def __init__(self, payload: dict, *, fail_times: int = 1) -> None:
        self.payload = payload
        self.fail_times = fail_times
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if len(self.calls) <= self.fail_times:
            err = RuntimeError("Rate limit reached: Please try again in 0.1s.")
            err.status_code = 429
            raise err
        content = json.dumps(self.payload)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=1500, completion_tokens=500, total_tokens=2000),
        )


def _valid_schema_payload_for_bundle(bundle: dict, *, fill_obscured: bool = False) -> dict:
    gt = bundle["gt_extracted_fields"]
    eff_fields = dict(gt)
    if not fill_obscured:
        for unob in bundle["unreadable_bill_fields"]:
            eff_fields[unob] = None
    return {
        "claim_id": bundle["claim_id"],
        "classifications": [
            {"filename": fn, "document_type": dt, "evidence_quote": "synthetic test"}
            for fn, dt in sorted(bundle["gt_doc_types"].items())
        ],
        "missing_documents": list(bundle["gt_missing_documents"]),
        "duplicate_documents": list(bundle["gt_duplicate_documents"]),
        "extracted_fields": eff_fields,
        "inconsistencies": (
            [{"issue_type": "conflict", "documents_involved": ["claim_form"], "details": "mismatch"}]
            if bundle["has_consistency_override"]
            else []
        ),
        "uncertainties": ["obscured hospital bill"] if bundle["unreadable_bill_fields"] else [],
    }


class TestGroqExtractionEval(unittest.TestCase):
    def test_held_out_test_and_local_models_blocked(self) -> None:
        with self.assertRaises(ValueError):
            validate_eval_split("held_out_test")
        with self.assertRaises(ValueError):
            validate_eval_model("qwen3:8b")
        with self.assertRaises(ValueError):
            validate_eval_model("gemini-3.8-flash")
        self.assertEqual(validate_eval_model("openai/gpt-oss-20b"), "openai/gpt-oss-20b")
        self.assertEqual(validate_eval_model("openai/gpt-oss-120b"), "openai/gpt-oss-120b")

    def test_load_held_out_claim_raises(self) -> None:
        # CLM-0215..CLM-0250 contains held_out_test claims; pick one directly from split_manifest or CSV
        with self.assertRaises(ValueError):
            load_eval_claim_bundle("CLM-0214", expected_split="held_out_test")

    def test_keychain_policy_keeps_groq_003_disabled_and_privacy_blocks_sensitive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mgr, meta_path = _make_keychain_fixture(Path(td), enable_key3=False)
            mock_sdk = _RateLimitOnceThenSuccessSDK({"stub": True}, fail_times=0)
            routed, _m, inv = build_groq_routed_client(
                model="openai/gpt-oss-20b",
                metadata_path=meta_path,
                key_manager=mgr,
                client_factory=lambda **_: mock_sdk,
            )
            self.assertEqual(inv.disabled_aliases, ("groq-key-003",))
            self.assertEqual(len(inv.enabled_aliases), 5)
            privacy = verify_synthetic_privacy_gate(routed)
            self.assertTrue(privacy["sensitive_local_only_blocked"])
            self.assertEqual(privacy["fallback_providers"], [])
            self.assertEqual(len(mock_sdk.calls), 0)

            # Fail closed if groq-key-003 is enabled
            mgr_bad, meta_bad = _make_keychain_fixture(Path(td) / "bad", enable_key3=True)
            with self.assertRaises(RuntimeError):
                build_groq_routed_client(model="openai/gpt-oss-20b", metadata_path=meta_bad, key_manager=mgr_bad)

    def test_pilot_selection_stays_strictly_in_validation_and_covers_15_claims(self) -> None:
        pilot = select_pilot_validation_claims()
        self.assertEqual(len(pilot), 15)
        self.assertEqual(len(set(pilot)), 15)
        # Every pilot claim must load real PDFs cleanly under expected_split="validation" (existing + expanded)
        for cid in pilot:
            b = load_eval_claim_bundle(cid, expected_split="validation")
            self.assertEqual(b["split"], "validation")
            self.assertGreater(len(b["deterministic_ingestion"]["documents"]), 0, cid)
            self.assertIn("<UNTRUSTED_DOCUMENT_TEXT", b["user_prompt"])

    def test_groq_429_tpm_with_billing_url_classifies_as_rate_limit_not_quota_exhausted(self) -> None:
        exc = RuntimeError(
            "Error code: 429 - {'error': {'message': 'Rate limit reached for model `openai/gpt-oss-20b` "
            "on tokens per minute (TPM): Limit 8000, Used 3706, Requested 5070. Please try again in 5.82s. "
            "Upgrade to Dev Tier today at https://console.groq.com/settings/billing', 'code': 'rate_limit_exceeded'}}"
        )
        exc.status_code = 429
        cat, _msg = classify_provider_exception(exc)
        self.assertEqual(cat, ProviderErrorCategory.RATE_LIMIT)

    def test_cache_retries_strict_schema_and_cost_tracking(self) -> None:
        pilot = select_pilot_validation_claims()
        bundle = load_eval_claim_bundle(pilot[0], expected_split="validation")
        payload = _valid_schema_payload_for_bundle(bundle)
        with tempfile.TemporaryDirectory() as td:
            mgr, meta_path = _make_keychain_fixture(Path(td))
            sdk = _RateLimitOnceThenSuccessSDK(payload, fail_times=1)
            routed, _m, _inv = build_groq_routed_client(
                model="openai/gpt-oss-120b",
                metadata_path=meta_path,
                key_manager=mgr,
                client_factory=lambda **_: sdk,
            )
            cache = ExtractionResponseCache(Path(td) / "cache")
            sleeps: list[float] = []
            res1 = run_groq_extraction_for_claim(
                routed_client=routed,
                model="openai/gpt-oss-120b",
                bundle=bundle,
                cache=cache,
                max_retries=2,
                backoff_base_seconds=1.0,
                min_interval_seconds=0.0,
                min_model_interval_seconds=0.0,
                sleeper=sleeps.append,
            )
            self.assertTrue(res1["ok"])
            self.assertFalse(res1["from_cache"])
            self.assertEqual(res1["retry_count"], 1)
            self.assertEqual(len(sleeps), 1)
            self.assertEqual(len(sdk.calls), 2)
            # Confirm strict json_schema wire mode was used with 4096 completion token budget
            req_kw = sdk.calls[-1]
            self.assertTrue(req_kw["response_format"]["json_schema"]["strict"])
            self.assertEqual(req_kw["max_completion_tokens"], 4096)
            expected_cost = estimate_groq_cost_usd("openai/gpt-oss-120b", prompt_tokens=1500, completion_tokens=500)
            self.assertAlmostEqual(res1["estimated_cost_usd"], expected_cost or 0.0, places=7)

            # Repeat call must hit disk cache with zero additional SDK requests
            res2 = run_groq_extraction_for_claim(
                routed_client=routed,
                model="openai/gpt-oss-120b",
                bundle=bundle,
                cache=cache,
                min_interval_seconds=0.0,
                min_model_interval_seconds=0.0,
            )
            self.assertTrue(res2["ok"])
            self.assertTrue(res2["from_cache"])
            self.assertEqual(len(sdk.calls), 2)

            # Ensure cached JSON contains no synthetic secret strings
            raw_cache_files = list((Path(td) / "cache").rglob("*.json"))
            self.assertEqual(len(raw_cache_files), 1)
            self.assertNotIn("SYNTH_TEST_SECRET", raw_cache_files[0].read_text(encoding="utf-8"))

    def test_null_preservation_and_hallucination_detection(self) -> None:
        # CLM-1992 in validation is missing_or_unreadable_amounts with obscured_amounts_scan
        bundle = load_eval_claim_bundle("CLM-1992", expected_split="validation")
        self.assertTrue(bundle["unreadable_bill_fields"])

        good_pred = _valid_schema_payload_for_bundle(bundle, fill_obscured=False)
        sc_good = score_extraction_prediction(bundle, good_pred)
        self.assertEqual(sc_good["hallucination_audit"]["obscured_non_null_fields"], [])
        self.assertEqual(sc_good["hallucination_audit"]["ungrounded_fields"], [])

        bad_pred = _valid_schema_payload_for_bundle(bundle, fill_obscured=True)
        bad_pred["extracted_fields"]["medicines"] = 999999.0  # Fabricated number absent from OCR
        bad_pred["extracted_fields"]["diagnosis_codes"] = ["Z99.99"]  # Fabricated code absent from OCR
        sc_bad = score_extraction_prediction(bundle, bad_pred)
        self.assertTrue(sc_bad["hallucination_audit"]["has_obscured_fill_violation"])
        self.assertIn("medicines", sc_bad["hallucination_audit"]["ungrounded_fields"])
        self.assertIn("diagnosis_codes:Z99.99", sc_bad["hallucination_audit"]["ungrounded_fields"])

        agg = aggregate_model_eval_metrics(label="test", claim_scores=[sc_good, sc_bad], call_records=[])
        self.assertGreater(agg["obscured_fill_violations"], 0)
        self.assertEqual(agg["ungrounded_hallucination_claims"], 1)

    def test_failed_readable_prediction_counts_as_zero_matched_fields(self) -> None:
        bundle = load_eval_claim_bundle("CLM-1807", expected_split="validation")
        good_pred = _valid_schema_payload_for_bundle(bundle)
        sc_ok = score_extraction_prediction(bundle, good_pred)
        sc_err = score_extraction_prediction(bundle, None)
        self.assertTrue(sc_err["readable_eligible"])
        self.assertFalse(sc_err["valid_prediction"])
        self.assertEqual(len(sc_err["field_matches"]), 14)
        self.assertTrue(all(v is False for v in sc_err["field_matches"].values()))
        agg = aggregate_model_eval_metrics(label="m20", claim_scores=[sc_ok, sc_err], call_records=[])
        self.assertEqual(agg["overall_14_field_accuracy"], 0.5)
        self.assertEqual(agg["conditional_valid_14_field_accuracy"], 1.0)

    def test_select_validation_scanned_multipage_claims_count_and_split(self) -> None:
        all_299 = select_validation_scanned_multipage_claims()
        self.assertEqual(len(all_299), 299)
        self.assertEqual(len(set(all_299)), 299)
        self.assertEqual(all_299, sorted(all_299))

        pilot = select_pilot_validation_claims()
        self.assertTrue(set(pilot).issubset(set(all_299)))

        with (EXPANDED_ROOT / "manifests" / "claims_2500.csv").open("r", encoding="utf-8") as f:
            split_by_id = {r["claim_id"]: r["split"] for r in csv.DictReader(f)}
        for cid in all_299:
            self.assertEqual(split_by_id[cid], "validation", cid)

    def test_groq_429_tpd_rpd_classify_as_quota_exhausted_and_abort_retries(self) -> None:
        tpd_exc = RuntimeError(
            "Error code: 429 - {'error': {'message': 'Rate limit reached for model `openai/gpt-oss-120b` "
            "on tokens per day (TPD): Limit 200000, Used 198500, Requested 4300. Please try again in 8m53s. "
            "Need more tokens? Upgrade to Dev Tier today at https://console.groq.com/settings/billing', "
            "'type': 'tokens', 'code': 'rate_limit_exceeded'}}"
        )
        tpd_exc.status_code = 429
        self.assertEqual(classify_provider_exception(tpd_exc)[0], ProviderErrorCategory.QUOTA_EXHAUSTED)

        rpd_exc = RuntimeError(
            "Error code: 429 - {'error': {'message': 'Rate limit reached on requests per day (RPD): "
            "Limit 1000, Used 1000. Please try again in 2m.'}}"
        )
        rpd_exc.status_code = 429
        self.assertEqual(classify_provider_exception(rpd_exc)[0], ProviderErrorCategory.QUOTA_EXHAUSTED)

        class _AlwaysTPDErrorSDK:
            def __init__(self) -> None:
                self.calls: list[dict] = []
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

            def _create(self, **kwargs):
                self.calls.append(kwargs)
                raise tpd_exc

        bundle = load_eval_claim_bundle("CLM-0176", expected_split="validation")
        with tempfile.TemporaryDirectory() as td:
            mgr, meta_path = _make_keychain_fixture(Path(td))
            sdk = _AlwaysTPDErrorSDK()
            routed, _m, _inv = build_groq_routed_client(
                model="openai/gpt-oss-120b",
                metadata_path=meta_path,
                key_manager=mgr,
                client_factory=lambda **_: sdk,
            )
            sleeps: list[float] = []
            res = run_groq_extraction_for_claim(
                routed_client=routed,
                model="openai/gpt-oss-120b",
                bundle=bundle,
                max_retries=3,
                min_interval_seconds=0.0,
                min_model_interval_seconds=0.0,
                sleeper=sleeps.append,
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_type"], ProviderErrorCategory.QUOTA_EXHAUSTED.value)
            self.assertEqual(res["retry_count"], 0)
            self.assertEqual(len(sdk.calls), 1)
            self.assertEqual(sleeps, [])

    def test_runner_single_model_quota_stop_resume_and_scenario_breakdown(self) -> None:
        script_path = Path(__file__).resolve().parent.parent / "scripts" / "run_groq_extraction_eval.py"
        spec = importlib.util.spec_from_file_location("run_groq_extraction_eval", script_path)
        assert spec is not None and spec.loader is not None
        runner_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner_mod)

        claim_ids = ["CLM-0176", "CLM-0177", "CLM-0178"]
        bundles_by_id = {cid: load_eval_claim_bundle(cid, expected_split="validation") for cid in claim_ids}
        det_scores = [score_extraction_prediction(bundles_by_id[cid], runner_mod.deterministic_baseline_prediction(bundles_by_id[cid])) for cid in claim_ids]

        # Test aggregate_by_scenario directly
        sc0 = score_extraction_prediction(bundles_by_id["CLM-0176"], _valid_schema_payload_for_bundle(bundles_by_id["CLM-0176"]))
        scen_agg = aggregate_by_scenario(
            bundles=[bundles_by_id[c] for c in claim_ids],
            det_scores=det_scores,
            model_scores_by_id={"CLM-0176": sc0},
            model_calls_by_id={"CLM-0176": {"ok": True, "from_cache": False, "latency_ms": 100.0, "total_tokens": 500, "prompt_tokens": 300, "completion_tokens": 200, "estimated_cost_usd": 0.001, "retry_count": 0}},
            model_label="openai/gpt-oss-120b",
        )
        scen_first = bundles_by_id["CLM-0176"]["scenario"]
        self.assertEqual(scen_agg[scen_first]["evaluated_claims"], 1)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            mgr, meta_path = _make_keychain_fixture(td_path)
            cache_dir = td_path / "shared_cache"
            out_dir = td_path / "out_299"
            report_path = td_path / "report_299.md"

            # Phase A: Pre-populate cache with CLM-0176, mock call 2 succeeds on CLM-0177, call 3 hits TPD QUOTA_EXHAUSTED on CLM-0178
            calls_seen: list[str] = []

            class _QuotaOnSecondLiveSDK:
                def __init__(self) -> None:
                    self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

                def _create(self, **kwargs):
                    user_msg = next(m["content"] for m in kwargs["messages"] if m["role"] == "user")
                    cid_match = next(cid for cid in claim_ids if f"Claim ID: {cid}" in user_msg)
                    calls_seen.append(cid_match)
                    if cid_match == "CLM-0178":
                        err = RuntimeError(
                            "Error code: 429 - {'error': {'message': 'Rate limit reached on tokens per day (TPD): "
                            "Limit 200000, Used 198000. Upgrade at https://console.groq.com/settings/billing'}}"
                        )
                        err.status_code = 429
                        raise err
                    payload = _valid_schema_payload_for_bundle(bundles_by_id[cid_match])
                    return SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)), finish_reason="stop")],
                        usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=300, total_tokens=1300),
                    )

            sdk1 = _QuotaOnSecondLiveSDK()
            routed1, _m1, inv1 = build_groq_routed_client(
                model="openai/gpt-oss-120b",
                metadata_path=meta_path,
                key_manager=mgr,
                client_factory=lambda **_: sdk1,
            )
            shared_cache = ExtractionResponseCache(cache_dir)
            pre = run_groq_extraction_for_claim(
                routed_client=routed1,
                model="openai/gpt-oss-120b",
                bundle=bundles_by_id["CLM-0176"],
                cache=shared_cache,
                min_interval_seconds=0.0,
                min_model_interval_seconds=0.0,
            )
            self.assertTrue(pre["ok"])
            self.assertEqual(calls_seen, ["CLM-0176"])

            with patch.object(runner_mod, "build_groq_routed_client", return_value=(routed1, mgr, inv1)):
                rc = runner_mod.main([
                    "--split", "validation",
                    "--claim-ids", *claim_ids,
                    "--max-claims", "3",
                    "--models", "openai/gpt-oss-120b",
                    "--cache-dir", str(cache_dir),
                    "--output-dir", str(out_dir),
                    "--results-filename", "partial_results.json",
                    "--report-path", str(report_path),
                    "--min-interval-seconds", "0",
                    "--min-model-interval-seconds", "0",
                    "--stop-on-quota-exhausted",
                ])
            self.assertEqual(rc, 0)
            self.assertEqual(calls_seen, ["CLM-0176", "CLM-0177", "CLM-0178"])

            res_partial = json.loads((out_dir / "partial_results.json").read_text(encoding="utf-8"))
            self.assertFalse(res_partial["completeness"]["is_complete_cohort"])
            self.assertEqual(res_partial["completeness"]["evaluated_by_model"]["openai/gpt-oss-120b"], 2)
            self.assertEqual(res_partial["completeness"]["pending_claims_by_model"]["openai/gpt-oss-120b"], ["CLM-0178"])
            self.assertEqual(res_partial["completeness"]["halt_info_by_model"]["openai/gpt-oss-120b"]["reason"], "QUOTA_EXHAUSTED")
            self.assertEqual(res_partial["aggregates"]["deterministic_baseline"]["claims_total"], 3)
            self.assertEqual(res_partial["aggregates"]["deterministic_matched"]["claims_total"], 2)
            self.assertEqual(res_partial["aggregates"]["openai/gpt-oss-120b"]["claims_total"], 2)
            md_partial = report_path.read_text(encoding="utf-8")
            self.assertIn("PARTIAL EVALUATION STATUS (`2/3` Evaluated, `1` Pending)", md_partial)
            self.assertIn("Per-Scenario Breakdown", md_partial)

            # Phase B: Resume with refreshed quota -> CLM-0176 and CLM-0177 must hit cache (0 new calls for them), only CLM-0178 executes!
            calls_resume: list[str] = []

            class _ResumeSDK:
                def __init__(self) -> None:
                    self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

                def _create(self, **kwargs):
                    user_msg = next(m["content"] for m in kwargs["messages"] if m["role"] == "user")
                    cid_match = next(cid for cid in claim_ids if f"Claim ID: {cid}" in user_msg)
                    calls_resume.append(cid_match)
                    payload = _valid_schema_payload_for_bundle(bundles_by_id[cid_match])
                    return SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)), finish_reason="stop")],
                        usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=300, total_tokens=1300),
                    )

            sdk2 = _ResumeSDK()
            routed2, _m2, inv2 = build_groq_routed_client(
                model="openai/gpt-oss-120b",
                metadata_path=meta_path,
                key_manager=mgr,
                client_factory=lambda **_: sdk2,
            )
            with patch.object(runner_mod, "build_groq_routed_client", return_value=(routed2, mgr, inv2)):
                rc2 = runner_mod.main([
                    "--split", "validation",
                    "--claim-ids", *claim_ids,
                    "--max-claims", "3",
                    "--models", "openai/gpt-oss-120b",
                    "--cache-dir", str(cache_dir),
                    "--output-dir", str(out_dir),
                    "--results-filename", "partial_results.json",
                    "--report-path", str(report_path),
                    "--min-interval-seconds", "0",
                    "--min-model-interval-seconds", "0",
                    "--stop-on-quota-exhausted",
                ])
            self.assertEqual(rc2, 0)
            self.assertEqual(calls_resume, ["CLM-0178"])
            res_full = json.loads((out_dir / "partial_results.json").read_text(encoding="utf-8"))
            self.assertTrue(res_full["completeness"]["is_complete_cohort"])
            self.assertEqual(res_full["completeness"]["evaluated_by_model"]["openai/gpt-oss-120b"], 3)
            self.assertEqual(res_full["aggregates"]["openai/gpt-oss-120b"]["cache_hits"], 2)

    def test_pinning_only_credential_alias_prevents_other_key_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mgr, meta_path = _make_keychain_fixture(Path(td), enable_key3=False)
            ref7 = "keychain://suraksha.llm.groq/groq-key-007"
            meta7 = mgr.register_credential(
                provider="groq",
                alias="groq-key-007",
                secret_reference=ref7,
                quota_domain="groq:default",
                enabled=True,
                secret_value="SYNTH_TEST_SECRET_7",
            )

            keys_called: list[str] = []

            class _InspectKeyFailSDK:
                def __init__(self, api_key: str) -> None:
                    self.api_key = api_key
                    self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

                def _create(self, **kwargs):
                    keys_called.append(self.api_key)
                    err = RuntimeError("Rate limit reached on tokens per day (TPD): Limit 200000, Used 199900.")
                    err.status_code = 429
                    raise err

            routed, _m, inv = build_groq_routed_client(
                model="openai/gpt-oss-120b",
                metadata_path=meta_path,
                key_manager=mgr,
                allowed_credential_aliases=("groq-key-007",),
                client_factory=lambda *, api_key=None, **_: _InspectKeyFailSDK(api_key or ""),
            )
            self.assertEqual(inv.enabled_aliases, ("groq-key-007",))
            self.assertEqual(routed.config.routes["groq"].credential_ids, (meta7.credential_id,))

            bundle = load_eval_claim_bundle("CLM-0176", expected_split="validation")
            res = run_groq_extraction_for_claim(
                routed_client=routed,
                model="openai/gpt-oss-120b",
                bundle=bundle,
                max_retries=2,
                min_interval_seconds=0.0,
                min_model_interval_seconds=0.0,
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["error_type"], ProviderErrorCategory.QUOTA_EXHAUSTED.value)
            self.assertEqual(res["credential_id"], meta7.credential_id)
            self.assertEqual(keys_called, ["SYNTH_TEST_SECRET_7"])

            with self.assertRaises(RuntimeError):
                build_groq_routed_client(
                    model="openai/gpt-oss-120b",
                    metadata_path=meta_path,
                    key_manager=mgr,
                    allowed_credential_aliases=("groq-key-003",),
                )


if __name__ == "__main__":
    unittest.main()
