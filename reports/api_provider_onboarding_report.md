# API Provider Onboarding & Readiness Report (Phases 1–2 Complete; Live Phase 4 Pending Authorization)

**Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor`  
**Date:** 2026-12-09  
**Readiness Verdict:** **READY FOR SECURE KEYCHAIN REGISTRATION** (Phase 1 audit passed; Phase 2 registration CLI ready; **0 live API calls executed**)

---

## 1. Summary of Completed Phases & Scope Gate

- **Phase 1 (Readiness Audit):** Inspected `APIKeyManager`, `MacOSKeychainSecretStore`, `EnvironmentSecretStore`, `CredentialReservationManager`, `KeyHealthTracker`, `QuotaDomainTracker`, `GeminiJsonAdapter`, `GroqJsonAdapter`, `ProviderRegistry`, `RoutedLLMClient`, `evaluate_failure_policy`, `schema_adapter`, `privacy.py`, `orchestrator.py`, and [two_claim_unseen_experiment.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/two_claim_unseen_experiment.md). Full 15-point assessment recorded in [api_provider_readiness.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/api_provider_readiness.md).
- **Phase 2 (Secure Registration Utility Prepared):** Created simplified interactive Keychain onboarding script [register_provider_keys.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/register_provider_keys.py) and offline tests [test_register_provider_keys.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_register_provider_keys.py) reusing `MacOSKeychainSecretStore` (`/usr/bin/security -q -i` stdin hex pipe) and `APIKeyManager` (`Select provider (Gemini / Groq):`, hidden `Paste your API key:`, auto-generated `<provider>-key-NNN` aliases, `Add another API key? (y/n):`). Updated `ProviderRouteConfig.max_key_attempts` default to `None` so routing uses all registered enabled keys cleanly.
- **Phase 3–5 (Pending User Action & Authorization):** Real macOS Keychain items have **not** been modified yet; no API keys have been entered; no live Gemini or Groq API calls have been made.

---

## 2. Files Added

| File | Role |
|---|---|
| [reports/api_provider_readiness.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/api_provider_readiness.md) | 15-check architectural, privacy, failure-mode, schema, and SDK readiness audit (`0` critical security/routing defects found). |
| [scripts/register_provider_keys.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/register_provider_keys.py) | Simplified interactive CLI asking only provider + `getpass` secret (`Paste your API key:`), auto-incrementing aliases (`gemini-key-001`, `groq-key-001`), writing Keychain via `stdin`, non-secret `0o600` metadata outside Git, and `--action list/verify/enable/disable`. |
| [routing.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/routing.py), [routed_client.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/routed_client.py) | Changed `ProviderRouteConfig.max_key_attempts` default from `2` to `None` so `RoutedLLMClient` tries all registered enabled keys per provider rather than capping at two, while preserving separate `QuotaDomainTracker` accounting. |
| [tests/test_register_provider_keys.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_register_provider_keys.py), [tests/test_provider_routing.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_provider_routing.py) | Offline tests for simplified auto-alias registration, pre-existing Keychain skip protection, `argv`/error redaction, `--action list/enable/disable`, and >2-key default rotation with separate quota-domain isolation. |
| [reports/api_provider_onboarding_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/api_provider_onboarding_report.md) | This onboarding & preparation summary. |

*(Core payout logic in `financials.py`/`executors.py`, CLI, and Streamlit files remain completely unchanged; Keypool is excluded everywhere.)*

---

## 3. Credential Aliases, Keychain Status & Quota-Domain Configuration

- **Registered Aliases Currently in macOS Keychain / Metadata:** **None yet (`0`)** — waiting for user execution of `uv run --extra cloud python scripts/register_provider_keys.py`.
- **Auto-Generated Aliases & Keychain References (Zero Manual Naming Prompts):**
  - Gemini: `gemini-key-001`, `gemini-key-002`, ... (`keychain://suraksha.llm.gemini/gemini-key-001`, etc.)
  - Groq: `groq-key-001`, `groq-key-002`, ... (`keychain://suraksha.llm.groq/groq-key-001`, etc.)
  - Any number of keys per provider is supported (`1` key per provider suffices for initial testing; existing Keychain entries are never overwritten).
- **Quota-Domain & Key Attempt Configuration:**
  - Auto-registered keys conservatively default to `gemini:default` or `groq:default`, tracked separately from individual keys in `QuotaDomainTracker` (`QuotaDomainTracker` blocks sibling keys in the same exhausted domain without assuming key rotation multiplies quota).
  - `ProviderRouteConfig.max_key_attempts` defaults to `None` so `RoutedLLMClient` can attempt all registered enabled keys per provider (subject to `RouterConfig.max_total_attempts`).

---

## 4. Provider Model IDs & SDK Verification

| Provider | Configured Model ID | Installed SDK | Doc Verification & Compatibility |
|---|---|---|---|
| **Google Gemini** | `gemini-3.8-flash` | `google-genai==3.8.0` | Current Google AI Flash model replacing retired `gemini-2.5-flash`. Verified `HttpRetryOptions(attempts=1)` disables hidden retries, `HttpOptions.timeout` expects milliseconds (`timeout_seconds * 1000`), and all `6` Suraksha schemas pass `prepare_gemini_json_schema`. |
| **Groq Cloud** | `openai/gpt-oss-120b` | `groq==1.7.0` | Current Groq 120B MoE model supporting `response_format={"type":"json_schema","strict":true}`. Verified `max_retries=0` disables hidden retries and all `6` Suraksha schemas pass `prepare_groq_json_schema(..., strict=True)`. |
| **Local Fallback** | `qwen3:8b` (`Ollama`) | Stdlib HTTP + `psutil` | Preserved local fallback with `MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50` memory ceiling and fail-closed `PrivacyRequestContext.sensitive_local_only()` default. |

---

## 5. Offline Verification Results (Post-Preparation)

- **Full Offline Test Suite (`16` modules):** **`150 / 150` passed** (`45.986s`, `0` skipped, `0` failed) using `uv sync --all-extras` + `uv run --no-sync`.
- **CLI & Streamlit Operational Checks:**
  - `uv run --no-sync suraksha-claim-processor process --claim-id C-7781` -> `PENDING_HUMAN_DECISION`, `RECOMMEND_APPROVAL_WITH_DEDUCTIONS`, `INR 63,000.00`.
  - `uv run --no-sync streamlit --version` -> `Streamlit, version 1.68.0`.
  - `uv run --no-sync python scripts/register_provider_keys.py --help` -> exited `0`.
  - `compileall -q src scripts tests` -> exited `0`.
- **Live Cloud Smoke Tests (Phase 4 & Multi-Key Phase 5):** **Not executed yet** (`0` latency/token measurements; awaiting user credential registration and explicit live-test approval).

---

## 6. Remaining Limitations

- Live macOS `/usr/bin/security` round-trip, live `gemini-3.8-flash` / `openai/gpt-oss-120b` authentication, `models.get` / `models.retrieve` model-presence checks, token telemetry, and whether `GroqConfig.max_completion_tokens=1024` leaves sufficient completion budget alongside reasoning tokens on `openai/gpt-oss-120b` remain unverified until Phase 4 runs.
- `uv run ...` without `--extra cloud` or `--no-sync` removes optional `cloud` (`google-genai`, `groq`) and `dashboard` (`streamlit`) dependencies from `.venv`; cloud workflows should use `uv run --extra cloud ...` (or `--all-extras` with `--no-sync`).
- Cloud APIs remain strictly blocked from processing sensitive patient/claim data or the `1,250` generated claim PDFs; Phase 4 smoke tests must use synthetic non-sensitive prompts only.
