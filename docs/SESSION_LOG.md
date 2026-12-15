# Suraksha Claim Processor — Chronological Development & Recovery Log

*(Secrets, raw API keys, and bearer tokens are strictly omitted everywhere. Timestamps reflect Git history and session telemetry.)*

---

## Historical Foundation & Milestones (Commits `60abc75` – `e987cbc` — **VERIFIED in Git Log**)
1. **Core Pipeline & Dataset Foundation (`60abc75`, `9126d62`, `7a24b82`, `22b9ae5`):** Built `ExecutionPlan` DAG planner, 5 executors, `Decimal` payout calculator, `250` synthetic claims / `1,250` PDFs, OCR benchmark (`Tesseract` vs `GLM-OCR`), and Mac vs Colab Phase 2 reliability & parity benchmarks (`76/76` claims structural validity).
2. **Phase 3 Semantic Evaluation (`ded714c` .. `3059a78`):** Executed Track A (`38/56`), live local Track B (`38/56`), sequential bounded `--max-cases` Track B-full (`36/56`), and counterfactual Track C (`54/56`, `100%` payout exact match on same oracle) on 16 GB Mac M5; added `capture_mac_memory_snapshot` RSS deduplication & `--counterfactual-c-from-track-b`.
3. **Phase 4 Native Multi-Provider Architecture (`54b831c` .. `2ce6348`):**
   - Defined `StructuredJsonClient` protocol + `OllamaJsonAdapter` (`22a94bc`).
   - Built native `APIKeyManager`, `MacOSKeychainSecretStore`, `EnvironmentSecretStore`, `KeyHealthTracker`, `QuotaDomainTracker`, and thread-safe `CredentialReservationManager` without Keypool (`fcdeb4c`).
   - Built `GeminiJsonAdapter` (`google-genai>=3.8.0`) and `GroqJsonAdapter` (`groq>=1.7.0`) with Draft 2020-12 post-parse validation (`f877ad6`).
   - Built `CloudPrivacyPolicy`, `PrivacyRequestContext`, `ProviderRegistry`, `RoutedLLMClient`, bounded failover, restored `6.50 GB` Mac memory ceiling (`141d004`), and `AMBIGUOUS_OUTCOME` stop on `HTTP 500/502/503` & ambiguous timeouts (`2ce6348`, `e65c340`).
4. **MCA Completion, Streamlit Workbench, Two-Claim Study & Onboarding (`2492436` .. `e987cbc`):**
   - Added `cost_analysis.py`, shared-policy exhaustion helpers, `cli.py`, `web_demo.py`, Scenarios A–L (`140/140` offline tests in `FINAL_PROJECT_DELIVERY.md`).
   - Added optional Streamlit workbench (`dashboard_data.py`, `streamlit_app.py`; `146/146` offline tests).
   - Ran deterministic two-claim audit on `CLM-0073` (`₹49,300.00`) & `CLM-0007` (`₹0.00` dup hold) (`0696038`).
   - Built simplified auto-alias Keychain onboarding CLI (`scripts/register_provider_keys.py`), defaulted `max_key_attempts=None` (`a6902b4`, `7f9f046`, `150/150` offline tests).
5. **Credential Registration & Controlled Multi-Key Provider Validation (`faea28c`, 2026-12-09):**
   - User registered `10` Gemini keys (`gemini-key-001`..`010`) and `6` Groq keys (`groq-key-001`..`006`) into macOS Keychain (`~/.config/suraksha-claim-processor/llm_credentials.json`).
   - `42 / 42` validation matrix ran (`21` passed, `3` failed, `18` blocked):
     - Gemini (`gemini-3.8-flash`): `gemini-key-001` hit `503 UNAVAILABLE` (`7284.20 ms`); `gemini-key-002` hit `429 RESOURCE_EXHAUSTED` (`quota_limit_value='0'`, `projects/667209723911`, `asia-southeast1`); `003–010` blocked on shared `gemini:default`.
     - Groq (`openai/gpt-oss-120b`): `5/6` keys passed (`763–1035 ms`), `6/6` Draft 2020-12 schemas passed, `4/4` functional tests passed; `groq-key-003` returned `401 invalid_api_key` (`disabled` in metadata).

---

## Current Day Session Actions (2026-12-09 — **VERIFIED**)

### Checkpoint 1 — `2026-12-09T13:23Z` (`18:53 IST`): First Live `CLM-0073` Groq Run (`eb6a426`)
- **Command:** `uv run --extra cloud python .../scratch/run_groq_single_claim.py --execute` on commit `faea28c`.
- **Outcome:** Halted fail-closed at Stage 4b (`RECOMMEND_ESCALATION`, `provisional_payout=0.0`, `PENDING_HUMAN_DECISION`, `8,715.44 ms`, `3` Groq calls via `groq-key-001`).
- **Root Error:** `qwen_planner` used `921 / 1024` tokens (`finish=stop`); Stage 4 `qwen_document_extraction` hit Groq `HTTP 400 json_validate_failed` (`max completion tokens reached before generating a valid document... missing properties: 'inconsistencies', 'uncertainties'`). `qwen_planner_replan` self-diagnosed `"Document extraction failed due to token limit"`.
- **Offline Tests:** `150 / 150` passed (`45.785s`). Pushed commit `eb6a426`.

### Checkpoint 2 — `2026-12-09T13:35Z`–`13:40Z` (`19:05–19:10 IST`): Fixes, Regression Tests, Rerun & Ground-Truth Pass (`6093041`..`843860e`)
- **Files Changed:**
  - `src/suraksha_claim_processor/llm/providers/groq.py`: Added `DEFAULT_GROQ_AGENT_MAX_COMPLETION_TOKENS` (`4096` doc extraction, `2048` planner/policy, `1536` medical/fraud, `1024` replan) & `resolve_max_completion_tokens(...)`.
  - `src/suraksha_claim_processor/llm/registry.py`: Preserved `agent_max_completion_tokens` when cloning `GroqConfig`.
  - `src/suraksha_claim_processor/llm/providers/_base.py` & `telemetry.py`: Added `_is_truncated_finish_reason` pre-parse rejection (`INVALID_JSON`, `DEFINITIVE_FAILURE`), `_is_truncation_exception_message`, `completion_token_budget`, `truncated`.
  - `src/suraksha_claim_processor/orchestrator.py`: Updated Stage 5 `ThreadPoolExecutor` (`Policy`, `Medical`, `Fraud`) to submit via `contextvars.copy_context().run(...)`.
  - `tests/test_provider_adapters.py` & `tests/test_milestone4a_safety.py`: Added `4` regression tests covering budgets, large doc extraction, `finish_reason="length"` & HTTP 400 truncation rejection, strict schema rejection, parallel privacy propagation (no unrestricted fallback), and fail-closed extraction safety. First run hit expected strict-schema test fixture error (`inconsistencies` string vs object); fixed fixture and ran all `16` offline test suites: **`154 / 154` passed (`48.354s`)**.
- **Live Rerun (`CLM-0073` on Groq `openai/gpt-oss-120b`):**
  - Executed once (`9,750.28 ms` total wall time) with `RoutedLLMClient.default_privacy_context=PrivacyRequestContext.sensitive_local_only()` and `fallback_providers=()`.
  - `5 / 5` live Groq calls passed across `3` keys (`groq-key-001`, `groq-key-002`, `groq-key-004`; `groq-key-003` excluded):
    - `qwen_planner` (`groq-key-001`, budget `2048`): `3095.89 ms`, `551/1195` (`1,746` tok), `finish=stop`
    - `qwen_document_extraction` (`groq-key-001`, budget `4096`): `2588.69 ms`, `2402/1090` (`3,492` tok), `finish=stop`
    - `qwen_fraud_assessment` (`groq-key-002`, budget `1536`, parallel): `1976.93 ms`, `501/313` (`814` tok), `finish=stop`
    - `qwen_medical_code_check` (`groq-key-004`, budget `1536`, parallel): `2029.88 ms`, `616/395` (`1,011` tok), `finish=stop`
    - `qwen_policy_check` (`groq-key-001`, budget `2048`, parallel): `2042.33 ms`, `752/673` (`1,425` tok), `finish=stop`
  - **Result:** `RECOMMEND_APPROVAL_WITH_DEDUCTIONS`, `provisional_payout = ₹49,300.00` (exact deductions `-₹10,500` excess `-₹16,200` prop = `-₹26,700`), `18 / 18` checks passed, `PENDING_HUMAN_DECISION`, `final_decision = None`, `0` secret leaks.
  - Committed logically in `6093041`, `c8ec0fd`, `18e4684`, `843860e` and pushed to `origin/main`.

### Checkpoint 3 — `2026-12-09T13:46Z`–`13:47Z` (`19:16–19:17 IST`): Live Gemini API Diagnostic
- **Probed `gemini-3.8-flash` (`10 / 10` keys):** `models.get` reachable; live `chat_json` `0 / 10` passed (`503 UNAVAILABLE` on `001/004/006/007/010`, `504 DEADLINE_EXCEEDED` on `003/005/008/009`, `429 QUOTA_EXHAUSTED` on `002`).
- **Probed fallback models on `001`/`002` + `3.5-flash-lite` on `003`–`010`:**
  - `gemini-2.5-flash` -> `404 NOT_FOUND` (retired to new users, API error recommends `models/gemini-3.5-flash-lite`).
  - `gemini-3.5-flash` -> responsive on `001` (`2,566.70 ms`, hit `budget=256` `finish_reason=MAX_TOKENS` caught by truncation guard); `429` on `002`.
  - **`gemini-3.5-flash-lite` -> `9 / 10` keys OK (`1,246.72–2,289.21 ms` across `001`, `003`–`010`)**; `gemini-key-002` returned `429 QUOTA_EXHAUSTED` (`183.65 ms`).
- **Zero code, config, or Keychain changes made.**

### Checkpoint 4 — `2026-12-09T13:54Z`–`13:56:59Z` (`19:24–19:27 IST`): Full Context Recovery Mission (**VERIFIED**)
- **Audited:** Full 62-commit `git log`, env vars, zero Keypool imports, host specs (`macOS 27.2.1` `arm64`, `16 GiB`, `223 GiB` free), `llm_credentials.json` (`16` keys), existing `docs/*`, `reports/*`, and Phase 3 checkpoints.
- **Re-verified Offline Tests:** `uv run --all-extras python -m unittest ... -v` across all `16` offline modules -> **`154 / 154` passed in `48.251s` (`OK`, `0` failed, `0` skipped)**.
- **Created Persisted Context Files (Atomically, `0` Secret Leaks):** `docs/AI_CONTEXT.md`, `docs/SESSION_LOG.md`, `docs/DECISIONS.md`, `docs/HANDOFF.md`, `docs/CHATGPT_CONTEXT.md`.

---

## Continuous Maintenance Protocol (For Future Work Sessions)
1. Update `docs/SESSION_LOG.md` atomically after every meaningful action, failed experiment, live API test, or test suite run.
2. Update `docs/AI_CONTEXT.md` whenever modules, provider configs, model IDs, or known limitations change.
3. Update `docs/DECISIONS.md` when making/revising architecture or routing choices.
4. Update `docs/HANDOFF.md` & `docs/CHATGPT_CONTEXT.md` at task boundaries with exact Git hash, test count, and next step.
5. Maintain timestamped checkpoints every ~60 seconds during active execution, write via temp + `fsync` + `os.replace`, and never log raw secrets/keys/tokens.

---

## Pre-Demonstration Verification & Groq-Only Validation Mission (2026-12-09 — **VERIFIED**)

### Stage A & Stage B (`2026-12-09T13:59Z`–`14:02Z`)
- **Stage A:** Verified `main` @ `843860ecd6849d5f587a5424463c70cde1718b10` (`0` ahead/behind `origin/main`), Python `3.13.18`, `groq==1.7.0`, `google-genai==3.8.0`, `pymupdf==2.2`, `pdfplumber==0.11.11`, `pillow==13.0.0`, `pytesseract==0.3.13`, `reportlab==5.1.3`, `streamlit==1.68.0`, `ollama ps` idle (`0` models), `16` credentials (`10` Gemini enabled, `5` Groq enabled + `groq-key-003` disabled).
- **Stage B:** Executed `uv run python scripts/validate_dataset.py` (`validation_passed=True`, `250` claims, `1,250` docs, `C-7781` valid, `0` errors) plus independent `pymupdf` + SHA-256 + `Decimal` + `build_claim_spec` (`DEFAULT_SEED=20261206`) check: `train=175`/`validation=37`/`test=38`, `585` digital / `665` scanned PDFs, `1,250` unique valid PDFs, `0` schema/association/financial/reproducibility mismatches, `0` leakage, `C-7781 = ₹63,000.00`.

### Stage C, Stage D & Stage G (`2026-12-09T14:02Z`–`14:08Z`)
- **Stage C (Training vs Inference & Leakage):** Confirmed `0` training/fine-tuning loops (`src/`, `scripts/`), audited split usage (`evaluate_pipeline.py` runs `validation+test` `75` claims; `Phase 3` uses `C-7781` + `15` `val/test` + `40` `EVAL-P3-*` structured cases with `0` train claims), and independently reproduced `75`-claim deterministic metrics (`100%` cls, `0.9979` field, `100%` payout, `₹0.00` MAE, `0` diffs vs `evaluation_report.json`).
- **Stage D (Offline Tests):** Ran all `16` offline unittest modules (`uv run --all-extras python -m unittest ... -v`) -> **`154 / 154` passed in `48.539s` (`OK`, `0` skipped, `0` failed)**.
- **Stage G (Financial & Safety):** Verified `250 / 250` `calculate_payout` parity (`0` mismatches), `C-7781` intermediates (`₹1,03,000 -> -₹12,000 -> -₹15,000 -> -₹6,000 -> ₹70,000 -> -₹7,000 -> ₹63,000.00`), `CLM-0073` (`₹49,300.00` provisional vs intentional `TASK-005["expected_payout"] = 0.0` hold in `executors.py:617-618`), edge holds (`CLM-0007`, `CLM-0031`, `CLM-0008`, `CLM-0070`, `CLM-0014`), shared-policy exhaustion (`₹1,00,000 -> ₹60,000 / ₹40,000 / ₹0`), and `100%` co-payment (`₹0.00`).

### Stage E & Stage F Stratified Groq Pilot (`2026-12-09T14:09Z`–`14:11Z`)
- **Stage E (Groq `openai/gpt-oss-120b`, `fallback_providers=()`, `ollama ps` empty):**
  - **`6 / 6` Production Schemas Passed** (`PLANNER_PLAN`, `PLANNER_REPLAN`, `DOCUMENT_INTERPRETATION`, `POLICY_AGENT`, `MEDICAL_AGENT`, `FRAUD_AGENT`) with exact Draft 2020-12 compliance, per-agent completion budgets (`2048/1024/4096/2048/1536/1536`), `finish_reason="stop"`, `truncated=False`, `0` Gemini/Ollama calls, `groq-key-003` unused.
  - Controlled guard checks all passed: distinct concurrent key reservation & release (`groq-key-001`, `groq-key-002`), shared `groq:default` domain isolation, fail-closed `sensitive_local_only` block (`CLOUD_PRIVACY_BLOCKED`), `finish_reason="length"` truncation rejection, `QwenDocumentExtractionAgent` grounding checks (`-500.0`, `99999.0`), `HTTP 503` ambiguous `STOP`, and `0` Keychain secret leaks.
- **Stage F Pilot (Stratified `9`-claim Groq pilot, halted cleanly at `3 / 9`):**
  - **`CLM-0005`** (`train/co_payment_applicable`): Halted Stage 3 (`1` call, `1,407` tok, `3.30s`) -> `Planner failed (invalid_execution_plan): Unknown dependency: document_extraction` -> `RECOMMEND_ESCALATION`, `₹0.00` (`PENDING_HUMAN_DECISION`).
  - **`CLM-0008`** (`train/suspicious_claim_patterns`): Passed all stages (`6` calls across `groq-key-001/002/004`, `10,283` tok = `5,568 in + 4,715 out`, `11.02s`, `mean_ocr_conf=0.9634`) -> `RECOMMEND_ESCALATION`, `confirmed_fraud=False`, `₹0.00` (`gt` exact match!).
  - **`CLM-0014`** (`train/missing_or_unreadable_amounts`): Stage 3 Planner OK (`1,828` tok, `2.93s`), Stage 4 `qwen_document_extraction` hit provider **`QUOTA_EXHAUSTED`** (`55.76 ms`), blocking remaining `4` keys on shared `groq:default` -> fail-closed `RECOMMEND_ESCALATION`, `₹0.00` (`gt` exact match!).
  - **Pilot Totals (`3` claims, `10` calls):** `6,670` in + `6,848` out = `13,518` tokens, `19.69s` wall, `$0.007063` USD, `0` truncations, `0` secret leaks, `3/3` `PENDING_HUMAN_DECISION`.
  - **STOPPED at Gate:** Projected `250`-claim full Groq run (`~1,337` calls, `~2.25M` tokens, `~$1.13 USD` uncached under `$0.33/$0.71` per 1M pricing, `~41.6 min`) exceeds Free Plan `8,000 TPM` / `200,000 TPD` / `100-1,000 RPD` limits unless backed by Developer Plan (`1,000 RPM` / `250,000 TPM`). Awaiting explicit user approval before any full-250 run, planner-prompt fix, or Git changes.

### Security Audit, Bug Fixes & Paced 3-Claim Groq Re-Run (`2026-12-09T14:12Z`–`14:22Z` — **VERIFIED**)
- **GitHub Secret Scanning Investigation (Commit `7f9f0462` lines `71, 73, 74`):**
  - Identified exact file: `tests/test_register_provider_keys.py` (`gem_1`, `gem_2`, `gem_3`, each `len=39`, `prefix=AIzaSy`, `sha256[:12]=8cfd70793f98, 0aa6c66dc6d5, 8c4b4cb94cf1`); `scripts/register_provider_keys.py` had `0` hits.
  - Proved `3/3` are synthetic CamelCase English dummy strings (`non_dict_parts=[]`), `0 / 16` Keychain secrets leaked across all `66` Git commits (`213` unique blobs) and working tree, `37` total dummy test strings across test files; repo visibility is `public`; `gh` CLI unauthenticated (`exit 1`) & `gcloud` missing locally.
- **Authorized Fixes Implemented (`git diff --stat`: `4` files, `+145/-7` lines):**
  - `src/suraksha_claim_processor/qwen_agents.py`: Updated `QwenPlannerAgent.create_plan` system prompt to specify exact `TASK-001`..`TASK-005` IDs and require `depends_on` to reference exact `task_id` strings (`["TASK-001"]`, `["TASK-002", "TASK-003"]`), never executor names.
  - `src/suraksha_claim_processor/llm/routed_client.py`: Added separate `provider_error_type` / `provider_error_message` and `reservation_error_type` / `reservation_error_message` fields in `final_telem` and `call_logs`, preserving original provider error messages in `error_message` unless `provider_error_msg is None`.
  - `tests/test_qwen_pipeline_mocked.py`: Added `test_planner_prompt_requires_task_id_dependencies_and_rejects_executor_names`.
  - `tests/test_provider_routing.py`: Added `test_provider_error_preserved_alongside_subsequent_reservation_error`.
- **Full 16-Module Offline Suite:** **`156 / 156` passed in `48.695s` (`OK`, `0` failed, `0` skipped)**.
- **Paced Groq-Only Re-Run (`65s` interval, `openai/gpt-oss-120b`, `fallback_providers=()`, `ollama ps` idle):**
  - `CLM-0005` (`train/co_payment_applicable`): `planner_valid=True` (`TASK-001`..`TASK-005`), `5` calls (`groq-key-001/002/004`), `9,124` tokens (`5,265 in + 3,859 out`), `9.48s`, `RECOMMEND_APPROVAL_WITH_DEDUCTIONS`, **`₹80,400.00` (exact GT `₹80,400.00`)**, `PENDING_HUMAN_DECISION`.
  - `CLM-0008` (`train/suspicious_claim_patterns`): `planner_valid=True`, `6` calls (`groq-key-001/002/004`), `10,003` tokens (`5,638 in + 4,365 out`), `10.71s`, `RECOMMEND_ESCALATION` (exact GT, `confirmed_fraud=False`, `₹0.00`), `PENDING_HUMAN_DECISION`.
  - `CLM-0014` (`train/missing_or_unreadable_amounts`): `planner_valid=True`, `3` calls (`groq-key-001`), `5,900` tokens (`3,669 in + 2,231 out`), `8.73s`, grounding guard caught `Model guessed room_rent_per_day=3500 despite obscured scan` -> replan `1` -> safe `RECOMMEND_ESCALATION` (`₹0.00`, exact GT), `PENDING_HUMAN_DECISION`.
  - **Combined Totals:** `14 / 14` calls OK (`0` quota errors with `65s` pacing, `0` truncations, `0` secret leaks), `25,027` tokens (`14,572 in + 10,455 out`), `$0.012232 USD`, `3 / 3` exact GT outcome & payout match.

### Final Pre-Demo Cleanup, 156/156 Regression & Live `CLM-0073` Rehearsal (`2026-12-09T14:24Z`–`14:29Z` — **VERIFIED**)
- **Stage 1 — Fixture Cleanup (`tests/test_register_provider_keys.py`):** Replaced `11` API-key-shaped dummy strings (`AIzaSy...` len=39/32, `gsk_...` len=38/40) with explicit synthetic strings (`synthetic-gemini-fixture-001..003`, `synthetic-groq-fixture-001`, `synthetic-preexisting-gemini-001..002`, `synthetic-new-gemini-003`, `synthetic-failing-groq-fixture-999`, `synthetic-rejected-cli-secret`), confirmed `0` production-length API-key patterns across `src/`, `scripts/`, and `tests/`, kept Keychain entries untouched, and passed `tests/test_register_provider_keys.py` (`3 / 3` in `0.006s`).
- **Stage 2 — Complete Offline Regression Suite (`16` modules):** **`156 / 156` passed in `48.569s`** (`OK`, `0` failed, `0` skipped).
- **Stage 3 — Final Live Groq `CLM-0073` Rehearsal (`openai/gpt-oss-120b`, `fallback_providers=()`, Tesseract OCR, fail-closed privacy):**
  - Executed cleanly to scratch (`stage3_clm0073_rehearsal_results.json`, preserving tracked `reports/`).
  - **`5 / 5` live Groq calls OK** across `groq-key-001`, `groq-key-002`, `groq-key-004` (`groq-key-003` excluded, `0` replans, `0` truncations, `0` Gemini/Ollama calls, `ollama ps` idle).
  - **Metrics vs Historical Baseline:** Wall time **`10,357.89 ms` (`10.36s`)** (vs `9.75s`), tokens **`8,740`** (`4,892` in + `3,848` out, `$0.004346` USD, vs `8,488` — `+70` prompt tokens on planner prompt clarification + `+182` normal completion variance), **`18 / 18` checks PASS**, gross **`₹76,000.00`**, **`₹49,300.00`** provisional payout (`-₹10,500` excess `-₹16,200` prop), `workflow_status="PENDING_HUMAN_DECISION"`, `final_decision=None`.
- **Stage 4 — Demonstration Readiness Audit:** Verified Planner DAG cycle rejection, all 5 executors (`C-7781 = ₹63,000.00`), 6 Draft 2020-12 schemas, `tesseract 5.5.4`, `Decimal` shared-policy exhaustion (`₹80k -> ₹60k/₹20k`), `HumanDecisionAuditLog` (`AUTO` blocked, `OFFICER_PRIYA` written `0o600`), fail-closed `CloudPrivacyPolicy` + `HTTP 503` stop, CLI (`scenarios` & `process C-7781` rc `0`), `web_demo` (`10` claims), `scripts/streamlit_app.py` (`py_compile` + `dashboard_data` `250` claims & `C-7781 = ₹63,000.00`), and dataset manifests (`250` / `1,250`, `validation_passed=True`, `75`-claim `100%` outcome acc / `₹0.00` MAE).


### Auxiliary Reference Datasets, `2,500`-Claim Expansion & Remediation (`2026-12-14` — **VERIFIED**)
- **Genuine Auxiliary Datasets Audited (Zero Synthetic Mixing):**
  - `data/real/` (`real_dataset_manifest.json`): `1,000` de-identified US CMS 2008 BSA Inpatient Claims PUF records (`700/150/150` splits, `0` PDFs, `NOT EVALUABLE` for Indian PDF adjudication).
  - `data/real_indian/` (`real_indian_dataset_manifest.json`): `17` official IRDAI/NHCX/FHIR/CIO statutory/audit files (`38,085,637` bytes, `449` Ombudsman award narratives, `0` public itemized hospital PDF packets).
- **Expanded `2,500`-Claim Synthetic Benchmark (`expanded_dataset_summary.json` & `executor_evaluation.json`):**
  - Expanded corpus to **`2,500` unique synthetic claims** (`250` legacy preserved + `2,250` new, `15,985` total PDFs, `41` scenarios, leakage-free `1,750/375/375` splits).
  - Remediated `100%` co-payment parsing, deductible/waiting-period/exclusion rules, `ClaimHistoryStore`, and fraud OCR guards -> post-fix **`2,500/2,500` completed**: `99.68%` policy, `99.68%` medical, `0.8682` Fraud Macro-F1, `0.9669` Fraud Binary F1, `96.24%` payout exact (`₹3,110.10` MAE), `94.72%` E2E outcome (`97.60%` `existing_250`, `94.80%/94.67%/94.40%` across `dev/val/held_out`), plus `9/9` replanning & `6/6` negative DAG tests passing.

### Groq `299`-Claim Extraction Eval, Streamlit Stage-1 Live Integration & Full Metrics Audit (`2026-12-15` — **VERIFIED**)
- **Groq `openai/gpt-oss-120b` `299`-Claim Validation Benchmark (`summary_metrics.json`):**
  - Evaluated strictly across `299` scanned/multi-page `validation` claims (`held_out_test` `375` claims = `0` untouched): `100%` schema valid, `100%` classification/missing/dup match, `71.57%` inconsistency (vs `91.97%` det.), `99.27%` 14-field acc (vs `99.70%`), `89.83%` whole-claim exact (vs `95.76%`), **`91.53%` (`54/59`) null preservation** (vs `20.34%`), `0` ungrounded hallucinations, `$0.579246` est. cost (`3,691.29 ms` mean latency). Kept non-integrated as blanket batch extractor.
- **Interactive Streamlit Live Groq Stage-1 Integration (`groq_service.py`, `dashboard_data.py`, `streamlit_app.py`):**
  - Added interactive `groq` (strict Keychain Stage-1 live LLM, zero silent fallback, `openai/gpt-oss-120b` & `openai/gpt-oss-20b`) and `hybrid` (deterministic field checks + explicit fallback) workbench modes alongside `deterministic` and `orchestrated_local`, with deterministic `TASK-002..005` and secret/alias/`org_*` redaction.
- **Full Repository Metrics Audit & Synchronization:**
  - Created `reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md` and `reports/groq_extraction_eval_299/summary_metrics.json`.
  - Synchronized `dashboard_data.py`, `scripts/streamlit_app.py`, `README.md`, `docs/*`, `reports/*` Snapshot Notices, `reports/viva-preparation/*` deliverables, and `tests/test_metrics_consistency.py`.
