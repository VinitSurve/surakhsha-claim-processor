# Phase 4 — Milestone 4A: Post-Implementation Safety & Reliability Verification

## 1. Executive Summary

Milestone 4A audited and remediated three reliability and safety risks identified after Milestone 4 before any live cloud credentials, Keychain writes, or live Milestone 5 verification:

1. **Investigation A — Ollama Memory Ceiling (`6.50 GB` vs `7.00 GB`):** Restored the verified conservative runtime ceiling `MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50` in production routing ([fallback.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/fallback.py)), upgraded RSS measurement to sum deduplicated Ollama GUI, `ollama serve` daemon, and `llama-server`/runner child PIDs without double-counting or catching unrelated processes, and enforced fail-closed checks when `/api/ps` reports a resident model whose runner PID cannot be identified or when `memory_pressure` omits its percentage line.
2. **Investigation B — Cloud Authorization & Privacy Gate Hardening:** Closed direct cloud-adapter bypasses inside [orchestrator.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py), prevented `AgentOrchestrator` claim execution from inheriting a permissive `RoutedLLMClient.default_privacy_context` (`synthetic_test_request()`) via `scoped_privacy_context(...)`, rejected automated/non-human authorizers (`AUTO`, `SYSTEM`, `BOT`, `LLM`, `AI`, `EXECUTOR`, `PIPELINE`, `AGENT`) and blank reasons fail-closed in [privacy.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/privacy.py), added `privacy_data_classification` and `local_only_enforced` to [routing_telemetry.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/routing_telemetry.py), and documented that `authorized_by` / `reason` are caller-asserted application metadata rather than IdP/RBAC identity or verifiable patient consent.
3. **Investigation C — Ambiguous Timeouts, Missing Idempotency & Duplicate Billing Prevention:** Confirmed neither Google Gemini `generateContent` (`google-genai` 3.8.0) nor Groq `/v1/chat/completions` (`groq` 1.7.0) documents or enforces server-side `Idempotency-Key` deduplication for generative completions. Added `OutcomeCertainty` (`DEFINITIVE_FAILURE` vs `AMBIGUOUS_OUTCOME`) in [errors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/errors.py), propagated `outcome_certainty` across provider telemetry and routing audit events, and blocked automatic same-request key rotation and cross-provider failover on `AMBIGUOUS_OUTCOME` by default (`RouterConfig.allow_ambiguous_failover = False`).

All changes were verified strictly **offline** without live API calls, real API keys, real Keychain writes, Keypool usage, or edits to Phase 3 evaluation runners/artifacts or production claim financial/authority rules.

---

## 2. Investigation A — Ollama Memory Threshold Reconciliation

### Historical Finding

- Git history establishes that the original conservative Mac M5 benchmark ceiling introduced in commit `ded714c` was **`6.50 GB`**.
- Commit `60274a0` intentionally raised `MAC_MAX_OLLAMA_TOTAL_RSS_GB = 7.00` **only** inside the Phase 3 offline evaluation runner ([run_phase3_semantic_eval.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/run_phase3_semantic_eval.py)), documented in [mac_execution_config.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/phase3_semantic_evaluation/mac_execution_config.md) and asserted in [test_phase3_semantic_eval.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_phase3_semantic_eval.py#L1369), strictly to permit checkpointed single-claim completion of the Phase 3 `B-full` run under supervised terminal monitoring.
- Milestone 4 commit `7c8306d` copied `7.00` into production routing ([fallback.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/fallback.py)) without justification for always-on production routing, while also using a permissive substring check (`"ollama"` in name/cmdline) that could miss standalone `llama-server` runners, match unrelated scripts mentioning `ollama`, or succeed if `/usr/bin/memory_pressure` returned exit code `0` without a free-percentage line.

### Remediation & Exact Semantics

- **Phase 3 preservation:** [run_phase3_semantic_eval.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/run_phase3_semantic_eval.py) and its historical artifacts remain untouched.
- **Production restoration:** `MAC_MAX_OLLAMA_TOTAL_RSS_GB` is restored to **`6.50`** in [fallback.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/fallback.py).
- **Metric definition:** The threshold measures **combined deduplicated Ollama process RSS** (`ollama_gui_rss_gb + ollama_parent_rss_gb + ollama_runner_rss_gb` across the Ollama desktop app, `ollama serve`, and `llama-server` / runner child processes traced via PID/PPID without double-counting PIDs or unrelated processes).
- **Pre-inference enforcement:** Inside `RoutedLLMClient._record_local_ollama_attempt`, `evaluate_local_ollama_memory(adapter)` executes after `check_availability()` and **before** `adapter.chat_json(...)`. On any breach or telemetry failure (including `/api/ps` showing a resident model without an identifiable runner PID, or unparseable `vm.swapusage` / `memory_pressure`), Ollama inference is aborted before loading weights.

### Verified MacBook Air M5 Production Safeguards

| Safeguard Metric | Threshold | Measurement Basis | Missing Telemetry Behavior |
|---|---:|---|---|
| Pre-load available RAM | `>= 5.00 GB` | `psutil.virtual_memory().available` when target model absent in `/api/ps` | Fail-closed (`ok=False`) |
| Runtime available RAM | `>= 1.25 GB` | `psutil.virtual_memory().available` when target model loaded in `/api/ps` | Fail-closed (`ok=False`) |
| Total swap used | `<= 10.00 GB` | `/usr/sbin/sysctl vm.swapusage` (`used = ...`) | Fail-closed (`ok=False`) |
| Combined Ollama RSS | `<= 6.50 GB` | Deduplicated RSS across Ollama GUI + `ollama serve` + runner PIDs | Fail-closed (`ok=False`) |
| System memory free % | `>= 15%` | `/usr/bin/memory_pressure` free percentage line | Fail-closed (`ok=False`) |
| macOS VM pressure level | `< 4` | `/usr/sbin/sysctl -n kern.memorystatus_vm_pressure_level` | Fail-closed (`ok=False`) |
| Root disk free space | `>= 10.00 GB` | `shutil.disk_usage("/").free` | Fail-closed (`ok=False`) |

---

## 3. Investigation B — Cloud Authorization & Privacy Gate Hardening

### Audit Findings & Fixes

1. **Direct cloud-adapter injection bypass closed:** Previously, `AgentOrchestrator(llm_client=GeminiJsonAdapter(...))` or `GroqJsonAdapter(...)` called `self.client.chat_json(...)` directly without going through `RoutedLLMClient`. `AgentOrchestrator.process_claim` now inspects `getattr(self.client, "provider_name", None)` and evaluates `evaluate_cloud_privacy(self.cloud_privacy_policy, self.privacy_context)` **before** ingestion or any LLM agent runs, returning a safe `PENDING_HUMAN_DECISION` escalation (`CLOUD_PRIVACY_BLOCKED`, `provisional_payout=0.0`) without calling the cloud SDK.
2. **Scoped context isolation:** Previously, a `RoutedLLMClient` constructed with `default_privacy_context=PrivacyRequestContext.synthetic_test_request()` could be passed into `AgentOrchestrator(routed_client=routed)` and leak sensitive claim data as synthetic. `AgentOrchestrator` now defaults `self.privacy_context` to `PrivacyRequestContext.sensitive_local_only()` and binds it cleanly around claim LLM stages using `routed_client.scoped_privacy_context(self.privacy_context)` (`contextvars.ContextVar` safely restored in `finally`).
3. **Fail-closed context & actor validation:** `evaluate_cloud_privacy` rejects non-`PrivacyRequestContext` inputs, non-`CloudPrivacyPolicy` inputs, blank reasons, and automated/non-human authorizer prefixes (`AUTO`, `SYSTEM`, `BOT`, `LLM`, `AI`, `EXECUTOR`, `PIPELINE`, `AGENT`) both at `PrivacyRequestContext.authorized_sensitive_cloud(...)` construction (`PermissionError`) and during `evaluate_cloud_privacy(...)` evaluation (`non_human_authorizer_rejected`). When `local_only=True`, cloud routing stays blocked regardless of request context.
4. **Richer non-sensitive audit logging:** `RoutingAuditEvent` and `RoutingTelemetryRecorder.record` now record `privacy_data_classification` and `local_only_enforced` on every attempt/block alongside `privacy_decision`, `privacy_authorized_by`, and `privacy_reason`, while preserving strict exclusion of PHI, prompts, and secrets.

### Caller-Asserted Metadata Limitation (Explicit Documentation)

`PrivacyRequestContext.authorized_by` and `PrivacyRequestContext.reason` provide **caller-asserted application authorization metadata** suitable for fail-closed routing guards and offline testing. They do **not** implement cryptographic identity verification (IdP/OIDC), enterprise role-based access control (RBAC) lookup, or verifiable patient consent records. Any production deployment authorizing sensitive claim transmission to cloud APIs must enforce authenticated user identity, RBAC permissions, and patient/legal consent verification outside the router before instantiating `PrivacyRequestContext.authorized_sensitive_cloud(...)`.

---

## 4. Investigation C — Ambiguous Timeouts, Idempotency & Duplicate Billing Prevention

### Official SDK & API Idempotency Findings (Verified 2026-12-09)

- **Google Gemini (`google-genai` `3.8.0`):** `GeminiJsonAdapter` calls `models.generate_content` with `HttpRetryOptions(attempts=1)` ([gemini.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/gemini.py)). Official Gemini `generateContent` documentation specifies no client-supplied `Idempotency-Key` header or request deduplication guarantee for standard unary text/JSON generation.
- **Groq (`groq` `1.7.0`):** `GroqJsonAdapter` calls `chat.completions.create` with `max_retries=0` ([groq.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/groq.py)). Groq's OpenAI-compatible Chat Completions API specifies no server-side `Idempotency-Key` deduplication for `/v1/chat/completions`.
- **Consequence:** Once an HTTP request leaves the client (`ReadTimeout`, `APITimeoutError` without a pre-dispatch `ConnectTimeout` cause, HTTP `504`, `TimeoutError`, or mid-stream disconnect), the remote provider may still complete execution, consume rate/quota headroom, and bill tokens. Retrying on a second key or failing over to a second provider under these conditions risks duplicate remote work and double billing.

### Outcome Certainty Policy & Classification

| Outcome Certainty | Classified Failures | Default Routing Policy (`allow_ambiguous_failover=False`) |
|---|---|---|
| `DEFINITIVE_FAILURE` | `ConnectTimeout`, `ConnectError`, `ConnectionRefusedError`, pre-dispatch attributes/headers (`rejected_before_processing`, `x-rejected-before-processing: true`), HTTP `400`/`401`/`403`/`404`/`422`/`429`, `AUTH_ERROR`, `RATE_LIMIT`, `QUOTA_EXHAUSTED`, `INVALID_MODEL`, `INVALID_REQUEST`, `INVALID_JSON`, `SCHEMA_VALIDATION_ERROR`, local Ollama unavailable / memory guard rejected / reservation exhaustion | Follows error-specific policy (key rotation for `401`/`429`/`QUOTA_EXHAUSTED`; bounded provider failover for proven pre-dispatch rejections/connect timeout/`INVALID_MODEL`; `STOP` for `INVALID_REQUEST`/`INVALID_JSON`/`SCHEMA_VALIDATION_ERROR`) |
| `AMBIGUOUS_OUTCOME` | HTTP `500`/`502`/`503` (`INTERNAL`/`UNAVAILABLE` without pre-dispatch proof), `ReadTimeout`, `WriteTimeout`, `PoolTimeout`, `APITimeoutError` without pre-dispatch proof, `TimeoutError`, `socket.timeout`, HTTP `408`/`504`, `RemoteProtocolError`, `ReadError`, generic `APIConnectionError`, `UNKNOWN_PROVIDER_ERROR`, `TRANSIENT_SERVER_ERROR` without pre-dispatch proof | **`STOP` immediately**: blocks same-request key rotation and provider failover, prevents false credential quarantine, records non-quarantine failure telemetry, and preserves `outcome_certainty="AMBIGUOUS_OUTCOME"` in telemetry and audit logs |

- Controlled opt-in: `RouterConfig(allow_ambiguous_failover=True)` permits downstream failover only when an operator explicitly accepts duplicate-execution/billing risk for a non-critical workflow.

### Assumed vs Verified Runtime Scope

- **Verified offline:** Deterministic unit tests ([test_milestone4a_safety.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_milestone4a_safety.py), [test_provider_routing.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_provider_routing.py)) verify exception-chain classification using real `httpx` (`0.29.0`) timeout/protocol exceptions, mocked Gemini/Groq SDK clients, mocked macOS telemetry commands, and `AgentOrchestrator` claim execution on `C-7781`.
- **Assumed / unexercised (no live API calls):** Live Gemini/Groq HTTP wire framing, server billing ledger behavior, and real network latency were intentionally **not** exercised in Milestone 4A. Milestone 5 live validation with authorized accounts should explicitly confirm remote error payloads remain properly classified under live SDK exceptions.

---

## 5. Protected Boundary Verification

- **Keypool exclusion:** Zero Keypool imports, references, config changes, or inspections.
- **Claims & decision authority:** `financials.py`, `executors.py`, and `human_review.py` remain untouched; `workflow_status="PENDING_HUMAN_DECISION"` and `final_decision=None` remain strictly preserved.
- **Phase 3 artifacts & baseline config:** `pyproject.toml`, `uv.lock`, `scripts/run_phase3_semantic_eval.py`, and all protected Phase 3 datasets/checkpoints/reports remain unmodified.
