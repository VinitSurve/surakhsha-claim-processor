# Testing & Verification Guide — Suraksha Claim Processor

All benchmark numbers, dataset counts, and disclosures across tests and docs are anchored to [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md).

> [!IMPORTANT]
> **`uv` Environment Rule:** Always pass `--all-extras` (or `--no-sync` once extras are installed) when running tests or scripts. Running plain `uv run` without extras prunes optional dependencies (`streamlit`, `groq`, `google-genai`, `lightgbm`, etc.) from `.venv`.

---

## 1. Complete Offline Verification Suite (`23` Modules)

Run every deterministic unit, safety, dataset, dashboard, mocked-Groq, mocked-Qwen/GLM-OCR, and metric-consistency suite offline (`0` live cloud calls, `0` Ollama calls, `0` real Keychain mutations):

```bash
uv run --all-extras python -m unittest \
  tests/test_acceptance_scenarios.py \
  tests/test_credential_manager.py \
  tests/test_expanded_dataset.py \
  tests/test_extended_rules_and_history.py \
  tests/test_financials_cost_and_security.py \
  tests/test_glm_ocr_mocked.py \
  tests/test_groq_extraction_eval.py \
  tests/test_groq_live_pipeline.py \
  tests/test_metrics_consistency.py \
  tests/test_milestone4a_safety.py \
  tests/test_models.py \
  tests/test_phase3_semantic_eval.py \
  tests/test_pipeline_and_dataset.py \
  tests/test_planner.py \
  tests/test_provider_adapters.py \
  tests/test_provider_protocol.py \
  tests/test_provider_routing.py \
  tests/test_qwen_pipeline_mocked.py \
  tests/test_real_dataset.py \
  tests/test_real_indian_audit.py \
  tests/test_register_provider_keys.py \
  tests/test_streamlit_dashboard.py \
  tests/test_web_demo_and_cli.py
```

### Opt-In Live Local Ollama Modules (`3` Excluded by Default)

These require a loaded local Ollama runtime (`qwen3:8b` / `glm-ocr:latest`) and respect Mac M5 RAM/swap guards (`MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50`):

- [test_glm_ocr_live.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_glm_ocr_live.py)
- [test_qwen_each_agent_live.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_qwen_each_agent_live.py)
- [test_qwen_live_integration.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_qwen_live_integration.py)

---

## 2. Dataset & Artifact Validators (`4` Scripts)

```bash
uv run --all-extras python scripts/validate_dataset.py
uv run --all-extras python scripts/validate_expanded_dataset.py
uv run --all-extras python scripts/validate_real_dataset.py
uv run --all-extras python scripts/validate_real_indian_audit.py
```

| Validator Script | What It Verifies |
|---|---|
| [validate_dataset.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/validate_dataset.py) | `250` primary synthetic claims (`1,250` PDFs, `21` scenarios) + `C-7781` + split isolation (`175/37/38`) |
| [validate_expanded_dataset.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/validate_expanded_dataset.py) | `2,500` combined synthetic claims (`15,985` PDFs, `41` scenarios), family-grouped `1,750/375/375` splits (`0` cross-split leaks) |
| [validate_real_dataset.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/validate_real_dataset.py) | `1,000` de-identified US CMS 2008 BSA Inpatient records (`700/150/150` splits, `0` overlap w/ synthetic) |
| [validate_real_indian_audit.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/validate_real_indian_audit.py) | `17` Indian regulatory/FHIR/Ombudsman SHA-256 reference artifacts (`449` Ombudsman narratives; `0` synthetic records mixed) |

---

## 3. Focused Checks (Syntax, Lockfile, Dashboard Smoke)

```bash
uv lock --check
uv run --all-extras python -m compileall -q src scripts tests
uv run --all-extras python -m unittest tests/test_streamlit_dashboard.py tests/test_groq_live_pipeline.py tests/test_metrics_consistency.py -v
```
