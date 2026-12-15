# Final Security & Privacy Review — Suraksha Health Insurance

> [!NOTE]
> **Point-in-Time Snapshot Notice:** This report captures the Dec 9, 2026 baseline security audit prior to the Dec 14–15 dataset expansion (`2,500` synthetic claims), interactive Streamlit live Stage-1 Groq integration ([groq_service.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/groq_service.py)), and `299`-claim Groq validation evaluation (`openai/gpt-oss-120b`). Note that local Ollama `MAC_MAX_OLLAMA_TOTAL_RSS_GB` was temporarily raised to `7.00` during bounded Track B-full batches and restored to `6.50 GB` in commit `141d004`. Refer to [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md) for current authoritative figures.

**Date:** 2026-12-09

---

## 1. Security Controls Implemented & Verified

| Security Domain | Mechanism Verified | Code / Test Evidence |
|---|---|---|
| **Credential & Secret Handling** | Zero hardcoded keys; Keychain via stdin (no CLI secret args) & env refs; `redact_text` scrubs Bearer/key prefixes; **Keypool excluded** (`0` matches in `src/`/`tests/`) | `llm/credentials/`, [test_credential_manager.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_credential_manager.py) |
| **Cloud Privacy Boundary** | Fail-closed `sensitive_local_only()` default on both `RoutedLLMClient` & `AgentOrchestrator` (`scoped_privacy_context`); blocks direct `GeminiJsonAdapter`/`GroqJsonAdapter` injection before ingestion; rejects `AUTO`/`SYSTEM`/`BOT`/`LLM`/`AI` actors | [privacy.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/privacy.py), [orchestrator.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py), [test_milestone4a_safety.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_milestone4a_safety.py) |
| **Human Decision Authority** | Automated pipelines always stop at `PENDING_HUMAN_DECISION` (`final_decision=None`); only allowlisted human officer IDs can finalize; automated prefixes (`AUTO-1`, `AUTO_1`, `SYSTEM-1`) raise `PermissionError` (`HTTP 403`) | [human_review.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/human_review.py), [test_financials_cost_and_security.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_financials_cost_and_security.py) |
| **Web Upload & Path Traversal** | Regex `claim_id` check; rejects `/`, `\`, `..`, null bytes in filenames; restricts uploads to `{.pdf,.png,.jpg,.jpeg,.tif,.tiff,.txt}`; caps at `10 files` / `10 MB`; isolated temp sandbox with `is_relative_to()` check & cleanup; binds loopback `127.0.0.1` only | [web_demo.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/web_demo.py), [test_web_demo_and_cli.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_web_demo_and_cli.py) |
| **Log & Audit Permissions** | `0o600` file permissions enforced across `HumanDecisionAuditLog`, `OllamaClient`, `RoutingTelemetryRecorder`, and credential store; prompts/PHI/bill payloads excluded from `RoutingAuditEvent` | [human_review.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/human_review.py), [llm_client.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm_client.py), [routing_telemetry.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/routing_telemetry.py) |
| **Ambiguous Outcome & Duplicate Billing Guard** | HTTP `500`/`502`/`503` (without pre-dispatch proof), `408`/`504`, `ReadTimeout`, `APITimeoutError`, and `RemoteProtocolError` classify as `AMBIGUOUS_OUTCOME` -> stops key rotation, retries, failover, and false quarantine | [errors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/errors.py), [test_milestone4a_safety.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_milestone4a_safety.py) |
| **Memory & Resource Safety** | `MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50`, pre-load RAM `>= 5.00 GB`, fail-closed on missing `psutil`/`sysctl`/`memory_pressure`/unidentified runner | [fallback.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/fallback.py) |

---

## 2. Explicit Scope Boundaries & Mandatory Production Prerequisites

This academic MCA prototype **does not** claim HIPAA, IRDAI, SOC 2, or clinical production readiness. Before production deployment on real policyholder records, the following external controls are mandatory:

1. **Authenticated Identity & RBAC (IdP/OIDC):** Replace caller-supplied `officer_id` and `PrivacyRequestContext.authorized_by` strings with cryptographically verified OIDC/JWT claims and role-based authorization checks.
2. **Consent & Data Governance:** Bind verifiable patient consent records and retention/erasure workflows before any external cloud inference.
3. **Encryption at Rest & Key Management:** Encrypt persisted audit logs, extracted PDF artifacts, and databases with KMS-managed keys, TLS termination, and tamper-evident hash chaining.
4. **Independent Security Testing & Credential Validation:** Perform external penetration testing, dependency SCA scanning, and authorized live-credential testing (`Gemini`/`Groq`) on synthetic staging tenants before enabling cloud routes.
