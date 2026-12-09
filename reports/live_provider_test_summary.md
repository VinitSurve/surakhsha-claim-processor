# Live Provider Validation Executive Summary

**Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor` | **Commit Baseline:** `e987cbc` | **Date:** 2026-12-09

## Outcome Snapshot

- **Planned / Completed:** `42 / 42` (`0` skipped)
- **Passed:** **`21`** | **Failed:** **`3`** | **Blocked:** **`18`**
- **Post-Live Offline Suite (`16` modules):** **`150 / 150` passed** (`45.325s`, `0` failed, `0` skipped)
- **Privacy & Secret Audit:** **`0` secret leaks** across `16` Keychain secrets; `sensitive_local_only` returned `CLOUD_PRIVACY_BLOCKED` (`0` cloud calls); zero claim PDFs or patient data sent externally; Keypool not used.

## Verdicts by Provider & System

| System / Provider | Verdict | Summary |
|---|---|---|
| **Google Gemini (`gemini-3.8-flash`)** | **NOT READY** | `gemini-key-001` hit HTTP `503 UNAVAILABLE` (`7284.20 ms`); `gemini-key-002` hit HTTP `429 RESOURCE_EXHAUSTED` (`quota_limit_value = '0'` for `projects/667209723911` in `asia-southeast1`); remaining `18` Gemini tests cleanly halted & marked `BLOCKED`. |
| **Groq (`openai/gpt-oss-120b`)** | **READY WITH LIMITATIONS** | `5 / 6` keys (`001, 002, 004, 005, 006`) passed connectivity (`763–1035 ms`, mean passed `1205.66 ms`, p95 `2490.93 ms`); `6 / 6` production schemas & `4 / 4` functional tests passed (`6,399` in / `5,028` out = `11,427` tokens in Groups A/B/C, `~$0.0057` developer list-rate equivalent). `groq-key-003` failed HTTP `401 invalid_api_key` (`AUTH_ERROR`). |
| **Routing & Safety Layer** | **READY WITH LIMITATIONS** | `16` enabled keys discovered (`max_key_attempts = None`), concurrent reservations acquired/released cleanly (`0` leaked leases), shared `gemini:default` quota block prevented wasted multi-key retries, `AMBIGUOUS_OUTCOME` halted on `503`, and `groq-key-001` -> `groq-key-002` routed live (`858.0 ms` / `867.71 ms`). Live `gemini -> groq` failover remains unverified until Gemini quota is active. |

See full tables, per-key latencies, schema compatibility matrix, and error logs in [live_provider_test_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/live_provider_test_report.md) and [live_provider_test_results.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/live_provider_test_results.json).
