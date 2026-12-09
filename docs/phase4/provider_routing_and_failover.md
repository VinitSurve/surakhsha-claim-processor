# Phase 4 — Provider Registry, Privacy-Gated Routing & Controlled Failover (Milestone 4)

## 1. Architecture Overview

Milestone 4 unifies Milestone 1 (`StructuredJsonClient`, `OllamaJsonAdapter`), Milestone 2 (`APIKeyManager`, `KeyHealthTracker`, `QuotaDomainTracker`, `CredentialReservationManager`), and Milestone 3 (`GeminiJsonAdapter`, `GroqJsonAdapter`) under a single privacy-first routing facade:

- [registry.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/registry.py): `ProviderRegistry` manages registered `gemini`, `groq`, and `ollama` adapters/factories without triggering SDK calls or loading Ollama models on lookup.
- [routing.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/routing.py): `RouterConfig` and `ProviderRouteConfig` define deterministic primary/fallback order, credential ID/alias lists, attempt bounds, timeouts, and `CloudPrivacyPolicy` without storing API keys.
- [privacy.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/privacy.py): `CloudPrivacyPolicy`, `PrivacyRequestContext`, `CloudDataClassification`, and `evaluate_cloud_privacy` enforce fail-closed cloud transmission authorization.
- [fallback.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/fallback.py): Deterministic `evaluate_failure_policy` and Mac memory safeguard evaluation (`evaluate_local_ollama_memory`).
- [routing_telemetry.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/routing_telemetry.py): Non-sensitive `RoutingAuditEvent` recorder strictly separated from raw prompts, claim payloads, and API keys.
- [routed_client.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/routed_client.py): `RoutedLLMClient` implementing `StructuredJsonClient` and wired cleanly into `AgentOrchestrator` (`routed_client=...`).

---

## 2. Routing & Privacy Flow

```mermaid
sequenceDiagram
    participant Agent as Planner / Specialized Agent
    participant Router as RoutedLLMClient
    participant Privacy as evaluate_cloud_privacy
    participant Pool as CredentialReservationManager
    participant Cloud as Gemini / Groq Adapter
    participant Mem as evaluate_local_ollama_memory
    participant Local as OllamaJsonAdapter

    Agent->>Router: chat_json(claim_id, agent_name, prompts, schema)
    Router->>Privacy: evaluate(CloudPrivacyPolicy, PrivacyRequestContext)
    alt Cloud routing NOT authorized
        Privacy-->>Router: allowed=False (exclude gemini, groq)
    else Cloud routing authorized
        Privacy-->>Router: allowed=True
        Router->>Pool: reserve(provider, exclude=failed_ids)
        Pool-->>Router: ActiveReservation(lease)
        Router->>Cloud: chat_json(unmodified prompt & schema)
        Cloud-->>Router: ok or normalized ProviderErrorCategory
        Router->>Pool: release reservation in finally
    end
    opt Local Ollama fallback selected
        Router->>Local: check_availability()
        Router->>Mem: evaluate_local_ollama_memory()
        alt Sufficient Mac RAM/swap/pressure & model present
            Router->>Local: chat_json(unmodified prompt & schema)
        else Memory safeguard or availability rejected
            Router-->>Agent: Controlled escalation (ok=False)
        end
    end
```

---

## 3. Fail-Closed Privacy Rules

1. **Default sensitive local-only:** `CloudPrivacyPolicy()` defaults to `cloud_routing_enabled=False` and `local_only=True`. Missing or invalid privacy contexts fail closed as `SENSITIVE_HEALTH_CLAIM`.
2. **Caller-asserted sensitive cloud authorization & production limitation:** Cloud transmission of sensitive claim data requires both `CloudPrivacyPolicy.allow_sensitive_claim_cloud=True` and explicit `PrivacyRequestContext.authorized_sensitive_cloud(authorized_by=..., reason=...)`, which rejects blank reasons and automated/non-human identifiers (`AUTO`, `SYSTEM`, `BOT`, `LLM`, `AI`, `EXECUTOR`, `PIPELINE`, `AGENT`). **Important limitation:** `authorized_by` and `reason` are caller-asserted application metadata, not IdP/RBAC identity or verifiable patient consent; production cloud deployments require external identity, RBAC, and consent enforcement before creating sensitive cloud contexts.
3. **Orchestrator-level enforcement & scoped context binding:** `AgentOrchestrator` enforces `privacy_context` (defaulting to `PrivacyRequestContext.sensitive_local_only()`) even when injected directly with `GeminiJsonAdapter` / `GroqJsonAdapter` via `llm_client` (blocking before ingestion/agents with `CLOUD_PRIVACY_BLOCKED`) and binds its `privacy_context` through `RoutedLLMClient.scoped_privacy_context(...)` so a permissive `RoutedLLMClient.default_privacy_context` (such as `synthetic_test_request()`) never leaks into claim runs.
4. **No silent local-to-cloud escape:** Unauthorized requests filter out all cloud providers immediately and either execute on eligible local Ollama or fail with `CLOUD_PRIVACY_BLOCKED`. When `local_only=True`, cloud providers are excluded even if caller authorization metadata is supplied.

---

## 4. Multi-Key Selection, Quota Domains & Error-Specific Fallback

| Error Category | Credential / Domain Impact | Routing Action |
|---|---|---|
| `AUTH_ERROR` | Quarantine affected `credential_id` | Retry next eligible key (`<= max_key_attempts`) or fall back to next provider |
| `RATE_LIMIT` | Apply cooldown to affected `credential_id` | Retry next eligible key or fall back to next provider |
| `QUOTA_EXHAUSTED` | Cool down shared `quota_domain` (all keys in same project/org blocked together) | Try key in another `quota_domain` or fall back to next provider |
| `TRANSIENT_SERVER_ERROR` | Record transient failure on key (no quarantine) | HTTP `500`/`502`/`503` and connection drops (`RemoteProtocolError`, generic `APIConnectionError`) default to `AMBIGUOUS_OUTCOME` and **STOP** unless reliable pre-dispatch proof (`rejected_before_processing`) or `allow_ambiguous_failover=True` |
| `NETWORK_TIMEOUT` | Record network timeout on key (no quarantine) | Only pre-dispatch connect failures (`ConnectTimeout`, `ConnectionRefusedError`, `DEFINITIVE_FAILURE`) fail over; post-dispatch/read/gateway timeouts (`ReadTimeout`, `APITimeoutError`, `504`, `AMBIGUOUS_OUTCOME`) **STOP** to avoid duplicate remote execution/billing unless `allow_ambiguous_failover=True` |
| `INVALID_MODEL` | Disable `(provider, model)` route for session | Do not quarantine/rotate keys; fall back to next provider |
| `INVALID_REQUEST` | No key blame | **STOP** immediately (no failover) |
| `INVALID_JSON` | No key blame | **STOP** immediately (no key rotation or failover) |
| `SCHEMA_VALIDATION_ERROR` | No key blame | **STOP** immediately (no key rotation or failover) |
| `UNKNOWN_PROVIDER_ERROR` | Ambiguous outcome by default | **STOP** unless `allow_ambiguous_failover=True` |

Atomic reservations via `CredentialReservationManager.reserve(..., exclude_credential_ids=...)` ensure failed credentials are never repeated in the same request, locks are released before SDK/HTTP execution, and concurrent workers select distinct eligible keys deterministically.

---

## 5. Local Ollama Fallback & Mac Memory Safeguards

- `ProviderRegistry.get("ollama")` and `RoutedLLMClient.check_availability(probe_providers=False)` perform zero network or model-loading calls.
- Before calling `OllamaJsonAdapter.chat_json(...)`, `RoutedLLMClient` checks both `check_availability()` and `evaluate_local_ollama_memory()` (monitoring `/api/ps` resident model status, pre-load `>= 5.00 GB` available RAM when not loaded, runtime `>= 1.25 GB`, swap `<= 10.00 GB`, combined deduplicated Ollama RSS `<= 6.50 GB` across GUI, `ollama serve`, and `llama-server`/runner children, free memory `>= 15%`, VM pressure `< 4`, disk `>= 10.00 GB`, and fail-closed telemetry checks including unidentified runner RSS when a model is loaded).
- When memory safeguards reject or Ollama is unavailable, `RoutedLLMClient` returns a controlled failure without loading a large model.

---

## 6. AgentOrchestrator Integration & Authority Boundaries

- `AgentOrchestrator(..., routed_client=...)` injects `RoutedLLMClient` identically alongside `ollama_client` and `llm_client` while preserving all prompts, Draft 2020-12 schemas, deterministic payout calculations (`PayoutCalculatorExecutor`), and mandatory `PENDING_HUMAN_DECISION` human claims-officer final authority.
- Claim results include `routing_audit_events` filtered cleanly by `claim_id`, excluding API keys, headers, prompts, and patient/claim details.

---

## 7. Non-Secret Configuration & Limitations

- Example routing profiles: [llm_routing.example.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/llm_routing.example.json). Provider quota thresholds and rate limits depend on your actual Google Cloud / Groq account plan and cannot be inferred statically.
- Limitation: Actual end-to-end cloud throughput, latency, HTTP timeout behavior, and billing behavior require live credentials in an authorized environment; Milestones 4 and 4A verify routing, privacy, memory, and outcome-certainty logic offline with deterministic mocks, exception doubles, and clocks (`allow_ambiguous_failover` defaults to `False`). See [milestone4a_safety_verification.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/milestone4a_safety_verification.md) for full safety audit evidence.
