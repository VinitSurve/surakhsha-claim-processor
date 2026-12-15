# Final Test Verification Report — Suraksha Health Insurance

> [!NOTE]
> **Point-in-Time Snapshot Notice:** Historical Dec 9, 2026 baseline test log at commit `9af526b` (`11` test suites / `122` tests at that time). The current repository contains **`23` deterministic offline test modules** (plus `3` live local Ollama modules) and **`4` dataset validators**; see [TESTING.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/TESTING.md) and [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md).

**Date:** 2026-12-09  
**Verified Commit Baseline:** `9af526b` (`main`)

---

## 1. Deterministic Offline Test Suite (`140 / 140` Passed)

**Exact Command Executed:**

```bash
uv run python -m unittest \
  tests/test_models.py \
  tests/test_planner.py \
  tests/test_pipeline_and_dataset.py \
  tests/test_financials_cost_and_security.py \
  tests/test_acceptance_scenarios.py \
  tests/test_web_demo_and_cli.py \
  tests/test_qwen_pipeline_mocked.py \
  tests/test_glm_ocr_mocked.py \
  tests/test_phase3_semantic_eval.py \
  tests/test_provider_protocol.py \
  tests/test_credential_manager.py \
  tests/test_provider_adapters.py \
  tests/test_provider_routing.py \
  tests/test_milestone4a_safety.py -v
```

**Result Summary:** `Ran 140 tests in 40.200s` — **`OK`** (`140` passed, `0` failed, `0` errors, `0` skipped).

| Test Module | Coverage Scope | Passed | Failed | Skipped |
|---|---|---:|---:|---:|
| `tests/test_models.py` | Task schemas, DAG cycles, self-dependencies, unknown deps | `10` | `0` | `0` |
| `tests/test_planner.py` | 5-executor plan topology, dependencies, failure handling | `6` | `0` | `0` |
| `tests/test_pipeline_and_dataset.py` | Hand-calculated `C-7781`, PDF/OCR E2E, human authority audit | `16` | `0` | `0` |
| `tests/test_financials_cost_and_security.py` | `Fraction`/`Decimal` parity, INR parser, shared policy, cost model, `0o600` logs | `9` | `0` | `0` |
| `tests/test_acceptance_scenarios.py` | End-to-End Scenarios A–L (Section 17) | `12` | `0` | `0` |
| `tests/test_web_demo_and_cli.py` | CLI subcommands, local HTTP UI, PDF uploads, path traversal, `403` officer block | `3` | `0` | `0` |
| `tests/test_qwen_pipeline_mocked.py` | Bounded replanning, hallucinations, timeouts, prompt injection | `15` | `0` | `0` |
| `tests/test_glm_ocr_mocked.py` | GLM-OCR mocked extraction, Tesseract fallback, unload ordering | `4` | `0` | `0` |
| `tests/test_phase3_semantic_eval.py` | Phase 3 oracle, validator, counterfactual C, Mac checkpoint resume | `16` | `0` | `0` |
| `tests/test_provider_protocol.py` | `StructuredJsonClient` protocol, `OllamaJsonAdapter` parity | `5` | `0` | `0` |
| `tests/test_credential_manager.py` | Keychain/Env secret stores, health cooldown/quarantine, quota domains, locks | `13` | `0` | `0` |
| `tests/test_provider_adapters.py` | `GeminiJsonAdapter`, `GroqJsonAdapter`, Draft 2020-12 strict schema prep, redaction | `8` | `0` | `0` |
| `tests/test_provider_routing.py` | `ProviderRegistry`, privacy gate, ordered failover, orchestrator integration | `9` | `0` | `0` |
| `tests/test_milestone4a_safety.py` | `6.50 GB` Mac RSS, privacy bypass fixes, HTTP `500`/`502`/`503` & timeout `AMBIGUOUS_OUTCOME` | `14` | `0` | `0` |
| **Total Offline** | **14 Modules** | **`140`** | **`0`** | **`0`** |

---

## 2. Static, Dependency, Dataset & Standalone Demo Checks

| Check | Exact Command | Observed Result |
|---|---|---|
| Dependency lock check | `uv lock --check` | Passed (`Resolved 54 packages in 4ms`) |
| Python bytecode compile | `uv run python -m compileall -q src tests scripts` | Exit `0`, zero syntax errors |
| Dataset integrity validator | `uv run python scripts/validate_dataset.py` | `validation_passed: true`, `250` claims, `1,250` PDFs, `C-7781` valid, `0` schema/file/financial errors, `split_leakage_detected: false` |
| Standalone Web UI smoke test | `scripts/demo_ui.py --port 18765` + HTTP checks | Health `LOCAL_ONLY_SENSITIVE_DEFAULT` (`max_rss_gb: 6.5`), `C-7781` -> `PENDING_HUMAN_DECISION` (`₹63,000.0`), `CLM-0218` -> `RECOMMEND_REQUEST_DOCUMENTS` (`['hospital_bill']`, `₹0.0`) |
| Standalone CLI workflows | `uv run suraksha-claim-processor scenarios/cost/process` + `scripts/process_claim.py --claim-id CLM-0218` | Exit `0`; verified valid deductions & missing-doc escalation |

---

## 3. Live Provider & Hardware Check Status

- **Cloud API Smoke Tests (`Gemini` / `Groq`):** **`BLOCKED — LIVE PROVIDER VALIDATION REQUIRES USER-SUPPLIED CREDENTIALS`** (`GEMINI_API_KEY` and `GROQ_API_KEY` are unset in environment; no real API keys or Keychain entries were created).
- **Local Ollama Live Memory Gate Check (`evaluate_local_ollama_memory`):** During live environment probing on MacBook Air M5 (`16 GB` unified memory), available RAM measured `4.085 GB < 5.00 GB` (`is_preload=True`, `model_loaded=False`, `vm_pressure_level=1`). Respecting the hardware safety gate, no live weight load was forced in this session; historical verified live Ollama runs (`Track B 56/56`, `Track B-full 56/56`) remain preserved in `reports/phase3_semantic_evaluation/`.
