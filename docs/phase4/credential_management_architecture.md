# Phase 4 — Native Credential, Health, Quota & Reservation Architecture (Milestone 2)

## Overview

Milestone 2 introduces a standalone, provider-independent credential management subsystem under `src/suraksha_claim_processor/llm/credentials/` supporting `gemini` and `groq` credentials natively inside Suraksha without external credential dependencies (`keypool` is explicitly excluded). Local `ollama` requires no API key and remains outside this manager.

This subsystem is **not yet connected** to `StructuredJsonClient` or `RoutedLLMClient` (deferred to Milestones 3–4).

---

## Modules

- **`errors.py`:** Typed exceptions (`CredentialError`, `InvalidProviderError`, `InvalidAliasError`, `DuplicateAliasError`, `CredentialNotFoundError`, `CredentialDisabledError`, `SecretResolutionError`, `SecretStoreError`, `CredentialReservationError`) plus `redact_text` and `looks_like_raw_secret` scrubbing helpers.
- **`models.py`:** Non-secret `CredentialMetadata` (strictly rejecting forbidden keys like `secret`/`api_key`/`password`/`token`) and redacted runtime `SecretValue` (whose `__repr__`, `__str__`, and `__format__` always return `[REDACTED]`, exposing raw text only via `.get_secret_value()`).
- **`secret_store.py`:** `SecretStore` protocol, `parse_secret_reference`, `InMemorySecretStore` (for offline tests), and `CompositeSecretStore` URI-scheme dispatcher (`keychain://`, `env://`, `memory://`).
- **`keychain_store.py`:** `MacOSKeychainSecretStore` backed by `/usr/bin/security` with `shell=False` and an injectable subprocess `runner`. Inserts generic passwords using interactive `security -q -i` stdin with `-X <hex>` so secret values never appear in process `argv` or shell strings; retrieves (`find-generic-password -w`) and deletes (`delete-generic-password`) without exposing command `stdout`/`stderr` in errors or logs.
- **`environment_store.py`:** `EnvironmentSecretStore` resolving `env://<VAR_NAME>` at runtime (read-only by default, with injectable `environ` mapping for isolated tests).
- **`manager.py`:** `APIKeyManager` implementing thread-safe credential CRUD (`register_credential`, `get_credential_metadata`, `list_credentials`, `enable_credential`, `disable_credential`, `delete_credential`), runtime `resolve_secret`, safe non-secret audit events (`get_audit_events`), and atomic `0o600` non-secret persistence.
- **`health.py`:** `KeyHealthTracker` maintaining `healthy`, `cooldown`, `quarantined`, and `disabled` states:
  - `AUTH_ERROR` quarantines the credential until explicit `clear_quarantine`.
  - `RATE_LIMIT` applies bounded cooldown (`retry_after_seconds` or policy default).
  - `TRANSIENT_SERVER_ERROR` and `NETWORK_TIMEOUT` apply bounded cooldown with exponential backoff, never permanent quarantine.
  - `REQUEST_ERROR` and `INVALID_MODEL` do not blame or degrade key health.
  - `record_success` clears transient cooldowns and consecutive failure counters.
- **`quotas.py`:** `QuotaDomainTracker` sharing exhaustion cooldowns across every credential carrying the same explicit `quota_domain` (e.g. `gcp-project:<id>` for Gemini or `groq-org:<id>` for Groq), while keeping separate domains independently eligible. When omitted at registration, `quota_domain` defaults conservatively to `<provider>:default` rather than assuming independent quotas per alias.
- **`reservation.py`:** `CredentialReservationManager` providing an atomic `reserve(provider)` context manager that selects deterministically by `(priority, in_flight_count, consecutive_failures, alias, credential_id)`, increments in-flight count under a short critical section, releases all internal locks before yielding, and guarantees idempotent release in `finally` across normal exits, exceptions, and `BaseException` cancellations.

---

## Configuration Separation

See [llm_credentials.example.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/phase4/llm_credentials.example.json). Static configuration holds only non-secret identity, symbolic `secret_reference`, `enabled`, `quota_domain`, and `priority`; runtime health, cooldown timestamps, and in-flight counters remain isolated in `KeyHealthTracker`, `QuotaDomainTracker`, and `CredentialReservationManager`.
