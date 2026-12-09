# API Provider Onboarding & Readiness Report (Phases 1–2 Complete; Live Phase 4 Pending Authorization)

**Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor`  
**Date:** 2026-12-09  
**Readiness Verdict:** **READY FOR SECURE KEYCHAIN REGISTRATION** (Phase 1 audit passed; Phase 2 registration CLI ready; **0 live API calls executed**)

---

## 1. Summary of Completed Phases & Scope Gate

- **Phase 1 (Readiness Audit):** Inspected `APIKeyManager`, `MacOSKeychainSecretStore`, `EnvironmentSecretStore`, `CredentialReservationManager`, `KeyHealthTracker`, `QuotaDomainTracker`, `GeminiJsonAdapter`, `GroqJsonAdapter`, `ProviderRegistry`, `RoutedLLMClient`, `evaluate_failure_policy`, `schema_adapter`, `privacy.py`, `orchestrator.py`, and [two_claim_unseen_experiment.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/two_claim_unseen_experiment.md). Full 15-point assessment recorded in [api_provider_readiness.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/api_provider_readiness.md).
- **Phase 2 (Secure Registration Utility Prepared):** Created interactive Keychain onboarding script [register_provider_keys.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/register_provider_keys.py) and offline tests [test_register_provider_keys.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_register_provider_keys.py) reusing `MacOSKeychainSecretStore` (`/usr/bin/security -q -i` stdin hex pipe) and `APIKeyManager`.
- **Phase 3–5 (Pending User Action & Authorization):** Real macOS Keychain items have **not** been modified yet; no API keys have been entered; no live Gemini or Groq API calls have been made.

---

## 2. Files Added

| File | Role |
|---|---|
| [reports/api_provider_readiness.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/api_provider_readiness.md) | 15-check architectural, privacy, failure-mode, schema, and SDK readiness audit (`0` critical security/routing defects found). |
| [scripts/register_provider_keys.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/register_provider_keys.py) | Interactive CLI using `getpass.getpass`, Keychain `stdin` storage, duplicate/pre-existing Keychain overwrite refusal, non-secret `0o600` metadata JSON outside Git (`~/.config/suraksha-claim-processor/llm_credentials.json`), and `--action list/verify/enable/disable`. |
| [tests/test_register_provider_keys.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_register_provider_keys.py) | `4` isolated unit tests (with fake `/usr/bin/security` binary and temp metadata dirs) confirming multi-key & single-key flows, `argv` secrecy, `0o600` files, duplicate/overwrite refusal, error redaction, and subcommands. |
| [reports/api_provider_onboarding_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/api_provider_onboarding_report.md) | This onboarding & preparation summary. |

*(Core payout logic in `financials.py`/`executors.py`, CLI, and Streamlit files remain completely unchanged; Keypool is excluded everywhere.)*

---

## 3. Credential Aliases, Keychain Status & Quota-Domain Configuration

- **Registered Aliases Currently in macOS Keychain / Metadata:** **None yet (`0`)** — waiting for user execution of the interactive CLI commands below.
- **Recommended Non-Secret Aliases & Keychain References:**
  - Gemini: `gemini-primary` (`keychain://suraksha.llm.gemini/gemini-primary`), optional `gemini-secondary` (`keychain://suraksha.llm.gemini/gemini-secondary`), plus any custom valid alias.
  - Groq: `groq-primary` (`keychain://suraksha.llm.groq/groq-primary`), optional `groq-secondary` (`keychain://suraksha.llm.groq/groq-secondary`), plus any custom valid alias.
  - Single valid key per provider is sufficient for initial smoke tests (`Register another key? [y/N]` defaults to `N`).
- **Quota-Domain Configuration:**
  - Keys default conservatively to `gemini:default` or `groq:default` unless explicitly assigned distinct `gcp-project:<project_id>` / `groq-org:<org_id>` identifiers.
  - Keys sharing a GCP project or Groq org share one quota domain: `QuotaDomainTracker` blocks key rotation within the same exhausted domain and fails over cleanly across providers rather than assuming key rotation increases quota.

---

## 4. Provider Model IDs & SDK Verification

| Provider | Configured Model ID | Installed SDK | Doc Verification & Compatibility |
|---|---|---|---|
| **Google Gemini** | `gemini-3.8-flash` | `google-genai==3.8.0` | Current Google AI Flash model replacing retired `gemini-2.5-flash`. Verified `HttpRetryOptions(attempts=1)` disables hidden retries, `HttpOptions.timeout` expects milliseconds (`timeout_seconds * 1000`), and all `6` Suraksha schemas pass `prepare_gemini_json_schema`. |
| **Groq Cloud** | `openai/gpt-oss-120b` | `groq==1.7.0` | Current Groq 120B MoE model supporting `response_format={"type":"json_schema","strict":true}`. Verified `max_retries=0` disables hidden retries and all `6` Suraksha schemas pass `prepare_groq_json_schema(..., strict=True)`. |
| **Local Fallback** | `qwen3:8b` (`Ollama`) | Stdlib HTTP + `psutil` | Preserved local fallback with `MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50` memory ceiling and fail-closed `PrivacyRequestContext.sensitive_local_only()` default. |

---

## 5. Offline Verification Results (Post-Preparation)

- **Full Offline Test Suite (`16` modules):** **`150 / 150` passed** (`46.468s`, `0` skipped, `0` failed) using `uv sync --all-extras` + `uv run --no-sync`.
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
