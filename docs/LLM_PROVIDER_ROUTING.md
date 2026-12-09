# Native Multi-Provider LLM Routing, Key Health & Ambiguous-Outcome Safety

Suraksha implements a provider-neutral LLM subsystem under `src/suraksha_claim_processor/llm/` **without external key-pool dependencies** (Keypool is explicitly excluded).

## 1. Supported Providers & Protocol

All LLM adapters implement `StructuredJsonClient` ([protocol.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/protocol.py)):
- **Google Gemini:** `GeminiJsonAdapter` (`google-genai >= 3.8.0`, `HttpRetryOptions(attempts=1)`).
- **Groq Cloud:** `GroqJsonAdapter` (`groq >= 1.7.0`, `max_retries=0`, `strict` JSON schema).
- **Local Ollama Backup:** `OllamaJsonAdapter` wrapping `OllamaClient` (`qwen3:8b`, Draft 2020-12 validation).

For deep implementation specifications, see:
- [native_provider_architecture.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/native_provider_architecture.md)
- [credential_management_architecture.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/credential_management_architecture.md)
- [provider_adapters.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/provider_adapters.md)
- [provider_routing_and_failover.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/provider_routing_and_failover.md)
- [milestone4a_safety_verification.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/milestone4a_safety_verification.md)

## 2. Failure Classification & HTTP 500/502/503 Ambiguous-Outcome Protection

Neither Gemini `generateContent` nor Groq `/v1/chat/completions` offers server-side `Idempotency-Key` request deduplication. `classify_outcome_certainty` in [errors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/errors.py) enforces a conservative policy:

| Failure / Status | Outcome Certainty | Default Router Behavior (`allow_ambiguous_failover=False`) |
|---|---|---|
| `ConnectTimeout`, `ConnectError`, `ConnectionRefusedError`, explicit `rejected_before_processing` / `x-rejected-before-processing: true` | `DEFINITIVE_FAILURE` | Safe bounded key rotation or cross-provider failover |
| `HTTP 401` / `403` (auth/permission) | `DEFINITIVE_FAILURE` | Quarantine key, rotate to next healthy credential or failover |
| `HTTP 429` / `RESOURCE_EXHAUSTED` | `DEFINITIVE_FAILURE` | Cooldown key (or shared `quota_domain`), rotate or failover |
| `HTTP 400` / `404` / `422` / `INVALID_JSON` / `SCHEMA_VALIDATION_ERROR` | `DEFINITIVE_FAILURE` | `INVALID_MODEL` fails over once per route; malformed request/JSON stops immediately |
| **`HTTP 500`**, **`HTTP 502`**, **`HTTP 503`** (without pre-dispatch proof), `HTTP 408` / `504`, `ReadTimeout`, `APITimeoutError`, `TimeoutError`, `RemoteProtocolError` | **`AMBIGUOUS_OUTCOME`** | **`STOP` immediately:** blocks retries, blocks credential rotation, avoids false key quarantine, and logs `outcome_certainty` in `RoutingAuditEvent` |

## 3. Mac M5 Memory Ceiling for Local Ollama Fallback

Before loading or invoking `qwen3:8b`, `evaluate_local_ollama_memory` ([fallback.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/fallback.py)) enforces fail-closed thresholds including **`MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50`**, `>= 5.00 GB` pre-load available RAM, `>= 1.25 GB` runtime RAM, `<= 10.00 GB` swap, `>= 15%` free memory, VM pressure `< 4`, and `>= 10.00 GB` free disk space.
