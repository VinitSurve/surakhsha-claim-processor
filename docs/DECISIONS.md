# Suraksha Claim Processor — Architectural & Engineering Decisions

**Last Verified Sync (UTC):** `2026-12-09T13:56:59Z`  

---

## DEC-001: Planner–Executor Architecture with Explicit Acyclic DAG (`60abc75`, `9126d62`)
- **Decision:** Separate one structured DAG planning call (+ bounded `<= 2` replans) from five specialized task executors (`document_extraction`, `policy_check`, `medical_code_check`, `fraud_score`, `payout_calculator`) validated by Kahn's cycle check.
- **Reason:** Multi-step ReAct loops cost `~14` large calls (`₹17.15/claim` under project assumptions) vs `1.12` large + `6` small calls (`₹2.254/claim`, `86.86%` savings) and mix orchestration with payout arithmetic.
- **Alternatives Considered:** Unconstrained ReAct loop; hard-coded imperative script with no inspectable execution plan.
- **Rejected Because:** ReAct is expensive and opaque; hard-coded scripts without DAG traces/replanning lack planner flexibility across missing/contradictory claims.

## DEC-002: Deterministic `Decimal` Financial Engine Separated from LLM Reasoning (`9126d62`, `2492436`)
- **Decision:** All INR billing reconciliation, room-rent excess, proportionate deduction, excluded consumables, shared-policy sum-insured caps, and co-payment math execute deterministically via `decimal.Decimal` (`ROUND_HALF_EVEN`) inside `financials.py` / `PayoutCalculatorExecutor`.
- **Reason:** LLMs cannot be trusted for auditable regulated currency math; verified `C-7781 = ₹63,000.00` and `CLM-0073 = ₹49,300.00` down to exact `Fraction` parity.
- **Rejected Approach:** Allowing LLM payout agents to compute or adjust payout amounts directly.

## DEC-003: Mandatory Human Claims-Officer Authority (`PENDING_HUMAN_DECISION`)
- **Decision:** Agents/executors may output `recommended_action` and `provisional_payout`, but `workflow_status` remains `PENDING_HUMAN_DECISION` (`final_decision = None`, `approved_payout = None`) until recorded by an allowlisted human officer in `0o600` `HumanDecisionAuditLog` (rejecting automated tokens like `AUTO`, `SYSTEM`, `BOT`, `LLM`, `AI`). Fraud scores never confirm fraud (`confirmed_fraud = False`).
- **Alternatives Considered:** Autonomous auto-approval/auto-rejection rules when fraud/confidence passes thresholds.
- **Rejected Because:** Regulatory, clinical, and adversarial Phase 3 safety requirements forbid autonomous rejection/approval.

## DEC-004: Default OCR Engine (`Tesseract 5.5.4`) + Selective `GLM-OCR` Recovery
- **Decision:** Use local `PyMuPDF` + `pdfplumber` + `Tesseract 5.5.4` by default (`~445.51 ms/page`, `0.9706` key-token recall across `189` scanned pages) and retain `glm-ocr:latest` (`~19,614.61 ms/page`, `0.2242` CER) selectively, unloading `glm-ocr` before loading `qwen3:8b`.
- **Reason:** `~44x` latency advantage and higher key-token recall on Tesseract; concurrent `glm-ocr` + `qwen3:8b` overflows 16 GB MacBook Air M5 unified RAM.
- **Rejected Approach:** Running `GLM-OCR` across all pages or concurrently with Qwen on 16 GB RAM.

## DEC-005: Strictly Exclude External `Keypool` & Build Native Credential/Routing Stack (`54b831c`..`e65c340`)
- **Decision:** Zero imports or dependencies on external `Keypool` (`0` hits verified in `src/`, `tests/`, `pyproject.toml`). Implement native `APIKeyManager`, `MacOSKeychainSecretStore`, `KeyHealthTracker`, `QuotaDomainTracker`, `CredentialReservationManager`, `ProviderRegistry`, and `RoutedLLMClient`.
- **Reason:** Earlier `keypool` audit showed CLI/DB version skew, missing concurrency lease safety, and coupling hazards. Native Keychain + atomic reservations eliminate external DB dependencies and keep secrets out of Git/logs (`0o600` metadata, `security -q -i` stdin).
- **Alternatives Considered:** Migrating/patching external Keypool or storing API keys in `.env` / JSON files.
- **Rejected Because:** Plaintext `.env`/config secrets risk accidental commits; argv key passing exposes secrets in `ps`.

## DEC-006: Fail-Closed Cloud Privacy Boundary & Non-Fallback Ambiguous Outcome Stop (`0ebcaf8`, `f52e434`, `e21d446`, `2ce6348`)
- **Decision:** Default both `CloudPrivacyPolicy` and `AgentOrchestrator` to `sensitive_local_only()`; block unauthorized cloud calls pre-ingestion (`CLOUD_PRIVACY_BLOCKED`); stop key rotation and provider failover immediately on `AMBIGUOUS_OUTCOME` (`HTTP 500/502/503`, `HTTP 408/504`, mid-flight timeouts, `RemoteProtocolError`).
- **Reason:** Gemini and Groq lack server `Idempotency-Key` request deduplication; blind retries or failover after server accept / timeout risk duplicate execution and double billing.
- **Rejected Approach:** Catch-all `try/except` fallback chains retrying every HTTP 5xx/timeout across backup keys and providers.

## DEC-007: Allow All Enabled Registered Keys via `max_key_attempts = None` & Simplified Auto-Alias CLI (`a6902b4`, `7f9f046`)
- **Decision:** Changed `ProviderRouteConfig.max_key_attempts` from `2` to `None` so routing can use all registered enabled keys while keeping `QuotaDomainTracker` separate; simplified `scripts/register_provider_keys.py` to prompt only provider + `getpass` secret with auto-incremented `<provider>-key-NNN` aliases.
- **Reason:** Supports N keys cleanly without artificial 2-key caps or questionnaire UX friction while still preventing futile rotation on shared exhausted project quotas (`gemini:default`).

## DEC-008: Per-Agent Groq Completion Token Budgets + Pre-Parse Truncation Guard (`6093041`)
- **Decision:** Added `DEFAULT_GROQ_AGENT_MAX_COMPLETION_TOKENS` (`4096` doc extraction, `2048` planner/policy, `1536` medical/fraud, `1024` replan/default) while preserving `1024` scalar overrides; rejected any response with truncated `finish_reason` (`length`/`MAX_TOKENS`) in `_base.py` before parsing JSON.
- **Reason:** Initial `CLM-0073` live Groq run (`faea28c` baseline) failed on Stage 4 (`HTTP 400 json_validate_failed`) at flat `1024` tokens because `openai/gpt-oss-120b` consumes internal reasoning tokens within `max_completion_tokens`. Blindly raising every agent to `4096` was rejected to maintain tight agent bounds (and rerun metrics proved both planner `1,195` and doc extraction `1,090` needed `>1024`, whereas medical `395` and fraud `313` stayed compact).

## DEC-009: Independent Per-Worker `contextvars.copy_context().run` Propagation (`c8ec0fd`)
- **Decision:** Copy active `contextvars` independently for each `ThreadPoolExecutor` submission in `orchestrator.py` Stage 5 (`Policy`, `Medical`, `Fraud`).
- **Reason:** Python's `ThreadPoolExecutor` drops main-thread `ContextVar` bindings (`_scoped_privacy_var`), causing worker threads either to fall back silently to permissive `default_privacy_context` on sensitive claims or fail under fail-closed `default_privacy_context=sensitive_local_only()`.
- **Rejected Approach:** Workarounds relying on setting permissive `RoutedLLMClient.default_privacy_context`, which masks privacy-isolation bugs.

## DEC-010: Host Memory Guard Restored to `6.50 GB` for Local Ollama (`ded714c`, `60274a0`, `141d004`)
- **Decision:** Temporarily raised `MAC_MAX_OLLAMA_TOTAL_RSS_GB` to `7.00` during bounded Phase 3 Track B-full batches (`--max-cases 1..2`), then restored production constant to `6.50 GB` in `141d004`.
- **Reason:** Protects 16 GB MacBook Air M5 from severe swap pressure when Qwen3-8B runs locally.


## DEC-011: Expanded `2,500`-Claim Remediation, Extended Rules & `ClaimHistoryStore` (`executor_evaluation.json`)
- **Decision:** Remediated `100%` co-payment parsing, implemented deductible + initial waiting period + explicit procedure exclusions + in-memory `RLock` `ClaimHistoryStore`, calibrated scan-noise fraud guards, and re-rendered expanded ICU/disease-sublimit PDFs (`15,985` total PDFs across `2,500` claims).
- **Result:** Expanded `2,500`-claim E2E outcome accuracy rose to **`94.72%`** (`96.24%` payout exact match, `0.9669` Fraud Binary F1, `0.8682` Macro-F1; `97.60%` on `existing_250`) without touching `held_out_test` (`375` claims) for development.

## DEC-012: Separating Groq `299`-Claim Benchmark from Interactive Stage-1 Streamlit Modes & Centralizing Metrics
- **Decision:** Keep `openai/gpt-oss-120b` **disabled as a blanket deterministic extractor replacement** after the `299`-claim `validation` eval (`89.83%` exact vs `95.76%` deterministic; `91.53%` null preservation vs `20.34%`), while wiring interactive Stage-1 `groq` (zero silent fallback) and `hybrid` (verified explicit fallback) modes into `groq_service.py`, `AgentOrchestrator`, and `scripts/streamlit_app.py`.
- **Canonical Ledger:** Created [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md) and compact [summary_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_eval_299/summary_metrics.json) so documentation, Streamlit UI, and automated consistency tests stay synchronized cleanly without committing raw cache/shard dumps.
