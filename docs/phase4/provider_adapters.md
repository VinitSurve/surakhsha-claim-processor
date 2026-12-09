# Phase 4 — Cloud Provider Adapters (`GeminiJsonAdapter` & `GroqJsonAdapter`)

## Documentation & SDK Verification (Checked: `2026-12-09`)

- **Google Gen AI Python SDK (`google-genai >=3.8.0,<4.0.0`, tested `3.8.0` on Python `3.13.18`):**
  - Docs: `https://ai.google.dev/gemini-api/docs/structured-output`, `https://ai.google.dev/gemini-api/docs/models`
  - Default model: `gemini-3.8-flash` (configurable via `GeminiConfig`)
  - Timeout semantics: `types.HttpOptions.timeout` expects **integer milliseconds** (`int(round(timeout_seconds * 1000.0))`); automatic SDK HTTP retries are disabled cleanly (`types.HttpRetryOptions(attempts=1)`) so retry/failover policy remains external in Milestone 4.
- **Groq Python SDK (`groq >=1.7.0,<2.0.0`, tested `1.7.0` on Python `3.13.18`):**
  - Docs: `https://console.groq.com/docs/structured-outputs`, `https://github.com/groq/groq-python`
  - Default model: `openai/gpt-oss-120b` (`openai/gpt-oss-20b` also supports `strict: true` constrained JSON Schema decoding; configurable via `GroqConfig`)
  - Timeout semantics: `groq.Groq(timeout=timeout_seconds, max_retries=0)` uses **float seconds**, with SDK auto-retries disabled (`max_retries=0`).

Both cloud dependencies are declared cleanly as optional extras (`gemini`, `groq`, `cloud`) in `pyproject.toml` so base local/Ollama installs stay lightweight.

---

## Architecture & Security Guarantees

- **Protocol Parity:** Both [gemini.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/gemini.py) (`GeminiJsonAdapter`) and [groq.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/groq.py) (`GroqJsonAdapter`) implement `StructuredJsonClient` with identical `chat_json`, `check_availability`, and `get_call_logs` contracts. Neither adapter imports the other or calls Ollama.
- **Credential Manager Integration:** When configured with `credential_id` and `APIKeyManager`, secrets resolve through `APIKeyManager.resolve_secret(...)` (`SecretValue`) and pass `.get_secret_value()` solely to the SDK constructor/factory boundary. Adapters never read `os.environ` directly, never cache resolved secrets on `self`, and never rotate keys or fail over between providers.
- **No Unauthenticated SDK Fallback:** `GeminiJsonAdapter` and `GroqJsonAdapter` require either `(credential_id, key_manager)` or an injected test `client`/`client_factory`, preventing silent fallback to ambient `GEMINI_API_KEY` / `GROQ_API_KEY` env variables.

---

## Schema Preparation & Draft 2020-12 Validation

See [schema_adapter.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/schema_adapter.py):

- The original Draft 2020-12 schema is **never mutated** and **always enforced locally** via `jsonschema.Draft202012Validator(schema)` after parsing `json.loads`. Malformed JSON is never repaired silently.
- **Gemini (`response_mime_type="application/json"`, `response_json_schema`):** Strips `minLength`, `maxLength`, `pattern`, `minProperties`, `maxProperties`, `uniqueItems`, and `$schema` from the wire copy (unenforced or rejected by Gemini grammar constraints), preserving `type`, nullable arrays (`["string", "null"]`), `enum`, `items`, `minItems`, `maxItems`, `minimum`, `maximum`, `properties`, `required`, and `additionalProperties`.
- **Groq (`response_format={"type": "json_schema", "json_schema": {"name": ..., "strict": True, ...}}`):** Validates `additionalProperties=False` and full `required` lists across all objects, then strips `strict: true`-unsupported validator keywords (`minLength`, `maxLength`, `minItems`, `maxItems`, `minimum`, `maximum`, `pattern`, `minProperties`, `maxProperties`, `uniqueItems`, `format`, `$schema`) on the wire while keeping nullable array types and structural rules intact. Stripped keywords are recorded in `telemetry["stripped_schema_keywords"]` and still enforced locally after response parsing.

---

## Normalized Errors & Telemetry

- **Categories (`ProviderErrorCategory`):** `AUTH_ERROR`, `RATE_LIMIT`, `QUOTA_EXHAUSTED`, `TRANSIENT_SERVER_ERROR`, `NETWORK_TIMEOUT`, `INVALID_MODEL`, `INVALID_REQUEST`, `INVALID_JSON`, `SCHEMA_VALIDATION_ERROR`, `UNKNOWN_PROVIDER_ERROR`.
- **Secret Scrubbing:** All exceptions and call logs run through `redact_text(...)` with explicit scrubbing of the active secret.
- **Telemetry:** Captures `provider`, `model`, `credential_id`, `claim_id`, `agent_name`, `success`, `duration_ms`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `finish_reason`, `error_category`, and `stripped_schema_keywords` without fabricating missing token metrics (`None` when absent) or storing prompts/claim contents.

---

## Offline Usage & Mocked Testing

Example configuration (without secrets) lives in [llm_credentials.example.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/llm_credentials.example.json). Reference a credential by symbolic `credential_id` paired with `APIKeyManager` (`env://...` in CI or `keychain://...` locally) rather than hardcoded keys.

Run mocked adapter tests offline:
```bash
uv run python -m unittest tests/test_provider_adapters.py -v
```
