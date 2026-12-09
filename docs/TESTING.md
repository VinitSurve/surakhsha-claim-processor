# Testing Guide — Suraksha Health Insurance

## 1. Deterministic Offline Test Suite (`14` Test Modules)

All offline tests use synthetic fixtures, mocked HTTP transports, fake clocks, and temporary directories — **zero live cloud API calls**, **zero plaintext secrets**, and **zero real claims**.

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

### Suite Breakdown

- **Planner & DAG:** `test_models.py`, `test_planner.py` (acyclic checks, cycle rejection, invalid executor rejection, 5-task topology).
- **Financials, Cost & Security:** `test_financials_cost_and_security.py` (exact `Decimal` vs `fractions.Fraction` parity, `C-7781 = ₹63,000`, parameterized boundaries, INR parser, shared-policy exhaustion, ReAct vs Planner–Executor cost math, `0o600` log permissions, actor blocking).
- **End-to-End Acceptance Scenarios A–L:** `test_acceptance_scenarios.py` (valid claim, missing docs, duplicate bill, unreadable OCR, expired/excluded policy, high fraud risk without confirming fraud, incorrect bill total, exhausted sum insured, provider failures + HTTP `503` stop, privacy gate + bypass check, `C-7781`, officer authority).
- **CLI, Web Demo & Upload Security:** `test_web_demo_and_cli.py` (CLI subcommands, local HTTP UI endpoints, PDF uploads, path traversal / disallowed extension blocks, `403` on non-human actor).
- **Phase 4 Multi-Provider, Credentials & Safety:** `test_provider_protocol.py`, `test_credential_manager.py`, `test_provider_adapters.py`, `test_provider_routing.py`, `test_milestone4a_safety.py` (HTTP `500`/`502`/`503` `AMBIGUOUS_OUTCOME`, pre-dispatch proof override, `6.50 GB` Mac RSS guard, scoped orchestrator privacy context).
- **Pipeline, Phase 3 & OCR Mocks:** `test_pipeline_and_dataset.py`, `test_qwen_pipeline_mocked.py`, `test_glm_ocr_mocked.py`, `test_phase3_semantic_eval.py`.

## 2. Dataset Integrity Check

```bash
uv run python scripts/validate_dataset.py
```

## 3. Live Ollama Tests (Optional, Subject to 16 GB Mac RAM Pre-Load Guard)

```bash
uv run python -m unittest tests/test_qwen_live_integration.py -v
```

Only run live Ollama tests when `evaluate_local_ollama_memory` passes `>= 5.00 GB` available RAM before loading `qwen3:8b`, and never run `glm-ocr:latest` and `qwen3:8b` concurrently on a 16 GB MacBook Air.
