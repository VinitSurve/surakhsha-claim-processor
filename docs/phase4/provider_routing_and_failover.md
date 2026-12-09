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

1. **Default sensitive local-only:** `CloudPrivacyPolicy()` defaults to `cloud_routing_enabled=False` and `local_only=True`. Missing privacy contexts fail closed as `SENSITIVE_HEALTH_CLAIM`.
2. **Sensitive health claims:** Cloud transmission requires both `CloudPrivacyPolicy.allow_sensitive_claim_cloud=True` and explicit `PrivacyRequestContext.authorized_sensitive_cloud(authorized_by=..., reason=...)`.
3. **Synthetic tests:** `PrivacyRequestContext.synthetic_test_request()` allows mocked/non-sensitive tests to exercise Gemini/Groq adapters when `allow_synthetic_non_sensitive_cloud=True`, without relaxing sensitive-claim checks.
4. **No silent local-to-cloud escape:** Unauthorized requests filter out all cloud providers immediately and either execute on eligible local Ollama or fail with `CLOUD_PRIVACY_BLOCKED`.

---

## 4. Multi-Key Selection, Quota Domains & Error-Specific Fallback

| Error Category | Credential / Domain Impact | Routing Action |
|---|---|---|
| `AUTH_ERROR` | Quarantine affected `credential_id` | Retry next eligible key (`<= max_key_attempts`) or fall back to next provider |
| `RATE_LIMIT` | Apply cooldown to affected `credential_id` | Retry next eligible key or fall back to next provider |
| `QUOTA_EXHAUSTED` | Cool down shared `quota_domain` (all keys in same project/org blocked together) | Try key in another `quota_domain` or fall back to next provider |
| `TRANSIENT_SERVER_ERROR` | Record transient failure on key | Skip extra keys; fall back to next provider |
| `NETWORK_TIMEOUT` | Record network timeout on key | Skip extra keys; fall back to next provider |
| `INVALID_MODEL` | Disable `(provider, model)` route for session | Do not quarantine/rotate keys; fall back to next provider |
| `INVALID_REQUEST` | No key blame | **STOP** immediately (no failover) |
| `INVALID_JSON` | No key blame | **STOP** immediately (no key rotation or failover) |
| `SCHEMA_VALIDATION_ERROR` | No key blame | **STOP** immediately (no key rotation or failover) |
| `UNKNOWN_PROVIDER_ERROR` | Unclassified | Conservative bounded provider failover (`<= max_provider_attempts`) |

Atomic reservations via `CredentialReservationManager.reserve(..., exclude_credential_ids=...)` ensure failed credentials are never repeated in the same request, locks are released before SDK/HTTP execution, and concurrent workers select distinct eligible keys deterministically.

---

## 5. Local Ollama Fallback & Mac Memory Safeguards

- `ProviderRegistry.get("ollama")` and `RoutedLLMClient.check_availability(probe_providers=False)` perform zero network or model-loading calls.
- Before calling `OllamaJsonAdapter.chat_json(...)`, `RoutedLLMClient` checks both `check_availability()` and `evaluate_local_ollama_memory()` (monitoring `/api/ps` resident model status, pre-load `>= 5.00 GB` available RAM when not loaded, runtime `>= 1.25 GB`, swap `<= 10.00 GB`, Ollama RSS `<= 7.00 GB`, free memory `>= 15%`, VM pressure `< 4`, disk `>= 10.00 GB`, and fail-closed telemetry checks).
- When memory safeguards reject or Ollama is unavailable, `RoutedLLMClient` returns a controlled failure without loading a large model.

---

## 6. AgentOrchestrator Integration & Authority Boundaries

- `AgentOrchestrator(..., routed_client=...)` injects `RoutedLLMClient` identically alongside `ollama_client` and `llm_client` while preserving all prompts, Draft 2020-12 schemas, deterministic payout calculations (`PayoutCalculatorExecutor`), and mandatory `PENDING_HUMAN_DECISION` human claims-officer final authority.
- Claim results include `routing_audit_events` filtered cleanly by `claim_id`, excluding API keys, headers, prompts, and patient/claim details.

---

## 7. Non-Secret Configuration & Limitations

- Example routing profiles: [llm_routing.example.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/llm_routing.example.json). Provider quota thresholds and rate limits depend on your actual Google Cloud / Groq account plan and cannot be inferred statically.
- Limitation: Actual end-to-end cloud throughput, latency, and billing behavior require live credentials in an authorized environment; Milestone 4 verifies all routing logic offline with deterministic mocks and clocks.
