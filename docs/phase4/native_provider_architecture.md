# Phase 4 — Native Provider Architecture (Milestone 1)

## Architectural Principle

Suraksha manages LLM providers, structured outputs, credentials, and failover **natively inside this repository**. External credential tools (`keypool`) are explicitly excluded.

This document describes **Milestone 1**, which introduces the provider-neutral protocol and local Ollama adapter without modifying existing inference behavior, prompts, JSON schemas, executors, or Phase 3 evaluation artifacts.

---

## 1. Current Components (Milestone 1)

### `StructuredJsonClient` (`src/suraksha_claim_processor/llm/protocol.py`)
A `@runtime_checkable` Python `Protocol` decoupling all LLM agents from any concrete backend implementation. Required methods:

- `check_availability() -> dict[str, Any]`: Report backend connectivity and model presence.
- `get_call_logs() -> list[dict[str, Any]]`: Return deep-copied per-attempt telemetry records.
- `chat_json(*, claim_id, agent_name, system_prompt, user_prompt, schema) -> dict[str, Any]`: Execute structured JSON generation returning either:
  - Success: `{"ok": True, "data": <dict>, "telemetry": {...}}`
  - Failure: `{"ok": False, "error_type": <str>, "error_message": <str>, "telemetry": {...}}`

### `OllamaJsonAdapter` (`src/suraksha_claim_processor/llm/providers/ollama.py`)
Wraps the existing `OllamaClient` (`src/suraksha_claim_processor/llm_client.py`) under `StructuredJsonClient` without duplicating HTTP transport or inference logic:

- Preserves `OllamaConfig` defaults (`model="qwen3:8b"`, `temperature=0.0`, `top_p=0.9`, `num_ctx=6144`, `num_predict=1024`, `think=False`, `timeout_seconds=45.0`, `max_technical_retries=1`, `keep_alive="15m"`).
- Preserves injected `transport` callbacks, bounded retry limits, local Draft 2020-12 JSON Schema validation, error classifications, `check_availability()`, and append-only telemetry logs.
- Keeps legacy imports from `suraksha_claim_processor.llm_client` 100% backward compatible.

---

## 2. Dependency Injection & Compatibility Guarantees

- **Agents (`src/suraksha_claim_processor/qwen_agents.py`):** `QwenPlannerAgent`, `QwenDocumentExtractionAgent`, `QwenPolicyCheckAgent`, `QwenMedicalCodeCheckAgent`, and `QwenFraudAssessmentAgent` accept any `StructuredJsonClient` instead of concrete `OllamaClient`. Prompts, agent names, Draft 2020-12 schemas, grounding checks, and safety gates remain unchanged.
- **Orchestrator (`src/suraksha_claim_processor/orchestrator.py`):** `AgentOrchestrator` accepts either `llm_client` or legacy `ollama_client` (`StructuredJsonClient`), defaults cleanly to `OllamaClient(config=ollama_config or OllamaConfig(), ...)`, and guards local Ollama model unloading (`unload_ollama_model`) to execute only when `client.config` is an `OllamaConfig`.
- **Business Logic & Authority:** `Planner`, `ExecutionPlan`, the five deterministic executors, `ClaimPipelineRunner`, and `PENDING_HUMAN_DECISION` / human-officer enforcement remain untouched.

---

## 3. Milestone Status & Remaining Scope

1. **Native Credential, Health & Quota Tracking (`Milestone 2 — Implemented`):** `APIKeyManager`, `MacOSKeychainSecretStore`, `EnvironmentSecretStore`, `KeyHealthTracker`, `QuotaDomainTracker`, and `CredentialReservationManager` implemented under `src/suraksha_claim_processor/llm/credentials/` (see [credential_management_architecture.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/credential_management_architecture.md)).
2. **Cloud Provider Adapters & Wire Schema Normalization (`Milestone 3 — Implemented`):** `GeminiJsonAdapter` and `GroqJsonAdapter` implemented under `src/suraksha_claim_processor/llm/providers/` with Draft 2020-12 post-parse validation, error normalization, and `APIKeyManager` integration (see [provider_adapters.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/provider_adapters.md)).
3. **Deterministic Router & Failover Policy (`Milestone 4 — Implemented`):** `ProviderRegistry`, `RouterConfig`, `CloudPrivacyPolicy`/`PrivacyRequestContext`, `RoutedLLMClient`, deterministic fallback policy (`fallback.py`), Mac Ollama memory safeguards, non-sensitive `RoutingAuditEvent` telemetry, and `AgentOrchestrator` integration implemented under `src/suraksha_claim_processor/llm/` (see [provider_routing_and_failover.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/provider_routing_and_failover.md)).
