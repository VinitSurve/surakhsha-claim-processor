# Live Gemini & Groq Provider Validation Report

**Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor`  
**Git Baseline Tested:** `e987cbc`  
**Execution Date:** 2026-12-09  
**Configured Models:** Gemini `gemini-3.8-flash` (`google-genai==3.8.0`) | Groq `openai/gpt-oss-120b` (`groq==1.7.0`)  
**Keypool Usage:** None (`0` imports, strictly excluded)  
**Privacy Guarantee:** Synthetic non-sensitive test prompts only (`0` claim PDFs, `0` patient data, `0` secrets leaked)

---

## 1. Exact Test Execution Counts

| Metric | Count | Details |
|---|---:|---|
| **Planned Tests** | **`42`** | Group A: `16` keys (`10` Gemini + `6` Groq); Group B: `12` schema tests (`6` Gemini + `6` Groq); Group C: `8` functional tests (`4` Gemini + `4` Groq); Group D/E: `6` routing & safety checks |
| **Completed** | **`42`** | `100%` of planned items accounted for (`~127.3s` total harness elapsed across batches) |
| **Passed** | **`21`** | Groq connectivity (`5`), Groq 6-schema matrix (`6`), Groq functional (`4`), Routing & Safety D1–D4 & E1–E2 (`6`) |
| **Failed** | **`3`** | `A.gemini.001` (`503 UNAVAILABLE`), `A.gemini.002` (`429 RESOURCE_EXHAUSTED`, `quota_limit_value=0`), `A.groq.003` (`401 AUTH_ERROR`, invalid key) |
| **Skipped** | **`0`** | None skipped |
| **Blocked** | **`18`** | `A.gemini.003`–`010` (`8`), `B.gemini.*` (`6`), `C.gemini.*` (`4`) halted immediately after `A.gemini.002` quota-limit stop on shared `gemini:default` (`D.2` also noted `live_gemini_routed_status=BLOCKED`) |

---

## 2. Per-Key Live Connectivity Results (Group A — All 16 Keychain Credentials)

All 16 keys were verified resolved via `MacOSKeychainSecretStore` (`[REDACTED]`) and tested individually with `PLANNER_REPLAN_SCHEMA`.

### Google Gemini (`gemini-3.8-flash`, `quota_domain = gemini:default`)

| Test ID | Alias | Status | Latency (ms) | Tokens (In / Out / Total) | Error Category & Exact Detail |
|---|---|---|---:|---:|---|
| `A.gemini.001` | `gemini-key-001` | **FAILED** | `7284.20` | — | `TRANSIENT_SERVER_ERROR`: HTTP `503 UNAVAILABLE` (`This model is currently experiencing high demand...`) |
| `A.gemini.002` | `gemini-key-002` | **FAILED** | `270.71` | — | `QUOTA_EXHAUSTED`: HTTP `429 RESOURCE_EXHAUSTED` (`quota_limit_value: '0'` on `GenerateContentRequestsPerMinutePerProjectPerRegion`, `asia-southeast1`, `projects/667209723911`) |
| `A.gemini.003`..`010` | `gemini-key-003`..`010` | **BLOCKED** (`8` keys) | — | — | `QUOTA_OR_BILLING_STOP` (halted immediately after `A.gemini.002` reported project quota limit `0` on shared `gemini:default` domain) |

### Groq Cloud (`openai/gpt-oss-120b`, `quota_domain = groq:default`)

| Test ID | Alias | Status | Latency (ms) | Tokens (In / Out / Total) | Error Category & Detail |
|---|---|---|---:|---:|---|
| `A.groq.001` | `groq-key-001` | **PASSED** | `964.31` | `356 / 199 / 555` | None (`finish_reason = stop`, Draft 2020-12 valid) |
| `A.groq.002` | `groq-key-002` | **PASSED** | `881.41` | `356 / 213 / 569` | None (`finish_reason = stop`, Draft 2020-12 valid) |
| `A.groq.003` | `groq-key-003` | **FAILED** | `90.31` | — | `AUTH_ERROR`: HTTP `401 invalid_request_error` (`Invalid API Key`, `code: 'invalid_api_key'`) |
| `A.groq.004` | `groq-key-004` | **PASSED** | `1004.93` | `356 / 199 / 555` | None (`finish_reason = stop`, Draft 2020-12 valid) |
| `A.groq.005` | `groq-key-005` | **PASSED** | `763.01` | `356 / 199 / 555` | None (`finish_reason = stop`, Draft 2020-12 valid) |
| `A.groq.006` | `groq-key-006` | **PASSED** | `1034.98` | `356 / 199 / 555` | None (`finish_reason = stop`, Draft 2020-12 valid) |

---

## 3. Six-Schema Production Compatibility Matrix (Group B)

Schemas were tested unchanged from [agent_schemas.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/agent_schemas.py). Every returned JSON response was validated locally with `jsonschema.Draft202012Validator` (`schema_adapter.parse_and_validate_json`).

| Production Schema | Gemini (`gemini-3.8-flash`) | Groq (`openai/gpt-oss-120b`, `strict=True`) | Stripped Wire Keywords (Enforced Locally) | Groq Tokens (In / Out) | Groq Latency (ms) |
|---|---|---|---|---:|---:|
| `PLANNER_PLAN_SCHEMA` | **BLOCKED** | **PASSED** (`stop`, valid DAG) | `maxItems`, `minItems`, `minLength` | `465 / 999` (`1464`) | `2490.93` |
| `PLANNER_REPLAN_SCHEMA` | **BLOCKED** | **PASSED** (`stop`, valid JSON) | `maxItems`, `minLength` | `356 / 199` (`555`) | `838.47` |
| `DOCUMENT_INTERPRETATION_SCHEMA` | **BLOCKED** | **PASSED** (`stop`, valid JSON) | `maxItems` | `842 / 525` (`1367`) | `1591.56` |
| `POLICY_AGENT_SCHEMA` | **BLOCKED** | **PASSED** (`stop`, valid JSON) | `maxItems` | `466 / 394` (`860`) | `1290.14` |
| `MEDICAL_AGENT_SCHEMA` | **BLOCKED** | **PASSED** (`stop`, valid JSON) | `maxItems` | `394 / 450` (`844`) | `1563.70` |
| `FRAUD_AGENT_SCHEMA` | **BLOCKED** | **PASSED** (`stop`, `confirmed_fraud=false`) | `maxItems`, `maximum`, `minimum` | `369 / 202` (`571`) | `920.15` |

*Operational observation:* On `PLANNER_PLAN_SCHEMA`, Groq used `999` of `max_completion_tokens = 1024` (due to reasoning tokens + 5-task DAG JSON). Although it terminated cleanly (`finish_reason = stop`), raising `max_completion_tokens` above `1024` (e.g. `1536`–`2048`) is advisable for larger production DAG plans on reasoning models.

---

## 4. Functional Behavior Results (Group C)

| Check | Gemini (`gemini-3.8-flash`) | Groq (`openai/gpt-oss-120b`) | Verified Output Semantics |
|---|---|---|---|
| **Simple JSON (`PLANNER_REPLAN_SCHEMA`)** | **BLOCKED** | **PASSED** (`1006.92 ms`, `525` tok) | Exact `action="finalize_pending_human_decision"`, `tasks_to_rerun=[]` |
| **Enum classification (`POLICY_AGENT_SCHEMA`)** | **BLOCKED** | **PASSED** (`1271.10 ms`, `805` tok) | Exact enum `policy_status="expired"`, `policy_valid=false` |
| **Nullable/optional fields (`POLICY_AGENT_SCHEMA`)** | **BLOCKED** | **PASSED** (`1200.41 ms`, `809` tok) | Exact `co_payment_pct=null`, `room_rent_limit=5000`, `consumables_covered=false` |
| **Insufficient info — no hallucination (`POLICY_AGENT_SCHEMA`)** | **BLOCKED** | **PASSED** (`1262.81 ms`, `838` tok) | Exact `policy_status="missing"`, `policy_valid=false`, `room_rent_limit=null`, `co_payment_pct=null`, `consumables_covered=null`, `missing_policy_terms` populated without invented numbers |

---

## 5. Per-Model Latency, Token Usage & Cost Analysis

### Latency Summary

| Provider & Model | Live Calls Executed | Passed Calls | Mean Latency (ms) | Median Latency (ms) | p95 Latency (ms) | Min / Max (ms) |
|---|---:|---:|---:|---:|---:|---:|
| **Gemini `gemini-3.8-flash`** (`A.gemini.001`–`002`) | `2` | `0` | `3777.45` | `3777.45` | `7284.20` | `270.71` / `7284.20` |
| **Groq `openai/gpt-oss-120b`** (Groups A/B/C all `16` calls) | `16` | `15` | `1135.95` | `1020.95` | `2490.93` | `90.31` / `2490.93` |
| **Groq `openai/gpt-oss-120b`** (Groups A/B/C `15` passed calls) | `15` | `15` | `1205.66` | `1034.98` | `2490.93` | `763.01` / `2490.93` |
| **Groq `D.2` routed calls** (`groq-key-001`, `groq-key-002`) | `2` | `2` | `862.86` | `862.86` | — | `858.00` / `867.71` |

### Reported Token Usage & Estimated List-Rate Cost

- **Gemini (`gemini-3.8-flash`):** `0` prompt tokens, `0` completion tokens, `0` billed (`503` and `429` errors consumed zero tokens).
- **Groq (`openai/gpt-oss-120b` — Groups A/B/C `15` successful live calls):**
  - Reported API token usage (`completion.usage`): **`6,399` prompt tokens + `5,028` completion tokens = `11,427` total tokens** (`D.2` executed `2` extra routed `PLANNER_REPLAN_SCHEMA` calls on top of Groups A/B/C).
  - **Estimated Developer-Plan Equivalent Cost (clearly NOT an invoice figure):** Applying published Groq Developer list rates (`$0.33 / 1M` input tokens, `$0.71 / 1M` output tokens) yields **`~$0.002112` + `$0.003570` = `~$0.0057 USD`** across all `15` passing Group A/B/C requests (accounts on Free Tier pay `$0.00`).

---

## 6. Routing, Quota Domain, Privacy & Secret-Redaction Results (Groups D & E)

| Check | Status | Verification Evidence |
|---|---|---|
| `D.1.credential_discovery` | **PASSED** | `APIKeyManager` discovered all `10` enabled Gemini keys and `6` enabled Groq keys; `ProviderRouteConfig.max_key_attempts` defaults to `None` (no silent `2`-key ceiling). |
| `D.2.multi_key_reservation_and_route` | **PASSED** (with Gemini live leg `BLOCKED`) | Concurrent `CredentialReservationManager.reserve("gemini")` selected `["gemini-key-001", "gemini-key-002"]` with zero collision and `0` active leases post-exit; live `RoutedLLMClient` selected `groq-key-001` (`858.0 ms`) then `groq-key-002` (`867.71 ms`) while `groq-key-001` was held reserved. Live Gemini routed call stayed `BLOCKED`. |
| `D.3.shared_quota_domain` | **PASSED** | Marking `gemini:default` exhausted in `QuotaDomainTracker` blocked all `10` Gemini keys (`quota_blocked=10`) while leaving `groq:default` unaffected. |
| `D.4.bounded_fallback_ambiguous_stop` | **PASSED** | `evaluate_failure_policy(TRANSIENT_SERVER_ERROR, AMBIGUOUS_OUTCOME)` returned `FallbackAction.STOP` (`ambiguous_transient_server_error_failover_blocked`), blocking key rotation & cross-provider failover cleanly. |
| `E.1.privacy_gate_fail_closed` | **PASSED** | With all `16` real Keychain credentials present, `RoutedLLMClient` with default `CloudPrivacyPolicy` / `sensitive_local_only()` returned `CLOUD_PRIVACY_BLOCKED` (`0` cloud calls). |
| `E.2.secret_redaction_verification` | **PASSED** | Checked all `16` in-memory resolved secrets against metadata JSON (`llm_credentials.json`), Keychain audit JSONL (`llm_credentials_audit.jsonl`), `RoutedLLMClient` call logs & routing events, and [live_provider_test_results.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/live_provider_test_results.json): **`0` leaked secrets** (`leaked_locations = []`). |

---

## 7. Failure Analysis & Recommendations

1. **Gemini Project Quota Limit Zero (`A.gemini.002` — `projects/667209723911`, `asia-southeast1`):** HTTP `429 RESOURCE_EXHAUSTED` reports `quota_limit_value = '0'` on `GenerateContentRequestsPerMinutePerProjectPerRegion`. Enable Gemini API billing / quota allocation on Google AI Studio / GCP project `667209723911` (or isolate distinct billed projects explicitly via `quota_domain`) before retesting Gemini live.
2. **Gemini Transient High Demand (`A.gemini.001`):** HTTP `503 UNAVAILABLE` occurred cleanly with `0` hidden SDK retries (`HttpRetryOptions(attempts=1)`). Router `AMBIGUOUS_OUTCOME` stop semantics behaved conservatively as designed.
3. **Invalid Groq Credential (`groq-key-003`):** Returned `401 invalid_api_key` cleanly redacted as `AUTH_ERROR`. Recommend disabling or replacing:
   ```bash
   uv run --extra cloud python scripts/register_provider_keys.py --action disable --provider groq --alias groq-key-003
   ```
4. **Groq Completion Budget on Reasoning Models:** `PLANNER_PLAN_SCHEMA` used `999 / 1024` completion tokens on `openai/gpt-oss-120b`; monitor `finish_reason` and consider raising `GroqConfig.max_completion_tokens` (e.g. `2048`) when running full multi-task planner prompts live.
5. **Post-Live Offline Regression Check:** All `16` offline test modules ran after live testing — **`150 / 150` passed** (`45.325s`, `0` skipped, `0` failed).

---

## 8. Final Component Verdicts

| Component | Verdict | Justification |
|---|---|---|
| **Google Gemini (`gemini-3.8-flash`)** | **NOT READY** | Zero live requests succeeded due to server `503 UNAVAILABLE` (`key-001`) and `429 RESOURCE_EXHAUSTED` with `quota_limit_value = '0'` (`key-002`); remaining `18` Gemini tests blocked until project quota/billing is enabled. |
| **Groq Cloud (`openai/gpt-oss-120b`)** | **READY WITH LIMITATIONS** | `5/6` keys connected cleanly, **`6/6` production Draft 2020-12 schemas** passed (`finish=stop`), **`4/4` functional behavior tests** passed (`0` hallucinations on missing policy terms), and dual-key routed selection worked (`858–868 ms`). Caveats: `groq-key-003` has `401 invalid_api_key` and `1024` max completion tokens sits near `999` on large planner DAG outputs. |
| **Combined Routing, Credentials & Privacy System** | **READY WITH LIMITATIONS** | `16/16` Keychain credentials resolved with `0` leaks, `max_key_attempts=None` discovered all keys, concurrent reservation/release, quota-domain blocking (`gemini:default`), fail-closed privacy (`CLOUD_PRIVACY_BLOCKED`), and ambiguous `500`/`502`/`503` halt all verified; end-to-end live `gemini -> groq` failover could not be exercised cleanly because Gemini quota limit is `0`. |
