# Privacy Controls & Security Architecture

## 1. Fail-Closed Cloud Privacy Boundary

1. **Local-Only Sensitive Claim Default:** `CloudPrivacyPolicy()` defaults to `cloud_routing_enabled=False`, `local_only=True`, and `allow_sensitive_claim_cloud=False`.
2. **Orchestration Boundary Enforcement:** `AgentOrchestrator` defaults `self.privacy_context` to `PrivacyRequestContext.sensitive_local_only()` and binds it cleanly around LLM stages via `RoutedLLMClient.scoped_privacy_context(...)`. Even if `GeminiJsonAdapter` or `GroqJsonAdapter` is injected directly via `llm_client=...`, `AgentOrchestrator.process_claim` blocks unauthorized cloud calls before ingestion (`CLOUD_PRIVACY_BLOCKED`, `PENDING_HUMAN_DECISION`, `provisional_payout = 0.0`).
3. **Human-Only Actor Filtering:** Both `PrivacyRequestContext.authorized_sensitive_cloud(...)` and `HumanDecision` ([human_review.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/human_review.py)) reject automated prefixes (`AUTO`, `SYSTEM`, `BOT`, `LLM`, `AI`, `EXECUTOR`, `PIPELINE`, `AGENT`) across exact, `-`, and `_` patterns.

> **Important Limitation:** `PrivacyRequestContext.authorized_by` and `reason` are caller-asserted metadata strings, **not** cryptographic user identities or patient consent records. Production deployments must authenticate officers via IdP/OIDC, enforce RBAC, and verify documented consent before allowing any cloud transfer.

## 2. Credential, Log & Upload Hygiene

- **No plaintext secrets in Git/configs:** Credentials use provider-scoped aliases (`credential_id`), macOS Keychain (`security` CLI via stdin — never argv), or environment-variable references; telemetry/error messages run through `redact_text(...)` to strip Bearer tokens and key prefixes.
- **Restrictive file permissions (`0o600`):** `HumanDecisionAuditLog`, `OllamaClient` call logs, credential stores, and `RoutingTelemetryRecorder` create append-only files with `0o600` POSIX permissions.
- **Web Upload & Path Traversal Protection ([web_demo.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/web_demo.py)):** Enforces strict alphanumeric/hyphen/underscore `claim_id` validation, rejects directory separators/traversal tokens (`/`/`\`/`..`) and null bytes in uploaded filenames, restricts extensions to `{.pdf, .png, .jpg, .jpeg, .tif, .tiff, .txt}`, caps payload size (`10 files` / `10 MB`), verifies resolved paths remain inside sandboxed temporary directories, and cleans up temp files immediately.
