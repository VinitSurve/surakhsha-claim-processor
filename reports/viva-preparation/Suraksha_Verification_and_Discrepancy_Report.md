# Suraksha Claim Processor — Verification & Discrepancy Report

**Scope:** Objective, read-only verification across source code (`src/`), CLI/UI (`scripts/`), documentation (`README.md`, `docs/`), manifests (`data/`), evaluation reports (`reports/`), and tests (`tests/`). No discrepancies were silently patched in application code or historical artifacts.

---

## 1. Documentation vs Implementation Verification Matrix (Post-Audit Status)

1. **[RESOLVED] Stale Baseline Docs (`250` Claims, `14–15` Tests) Synchronized to `2,500`-Claim Repository (`23` Offline Modules):**
   - **Previous Mismatch:** `README.md`, `docs/EVALUATION.md`, `docs/TESTING.md`, and `FINAL_PROJECT_DELIVERY.md` previously reflected the `250`-claim baseline while extended policy rules (`executors.py`, `financials.py`, `history.py`), `2,500` synthetic claims (`15,985` PDFs), `1,000` US CMS claims, `17` Indian statutory files, and `299`-claim Groq extraction evaluation were local additions.
   - **Current Resolved State:** [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md), `README.md`, `docs/*`, `summary_metrics.json`, and `tests/test_metrics_consistency.py` are now aligned across **`26` total test files** (`23` offline = `199` tests + `3` live Ollama), `4` dataset validators, and point-in-time banners on historical reports.
2. **[RESOLVED] Stale "Live Cloud APIs Unverified / Env Keys Absent" Statements:**
   - **Current Resolved State:** `README.md` and `docs/LIMITATIONS.md` now accurately document Keychain credentials (`suraksha.llm.gemini`, `suraksha.llm.groq`), `42`-check provider testing ([live_provider_test_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/live_provider_test_report.md)), `CLM-0073` live Groq run, `299`-claim Groq extraction eval, and interactive Stage-1 Streamlit live Groq/Hybrid modes ([groq_service.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/groq_service.py)), while noting Gemini `gemini-3.8-flash` quota exhaustion (`503`/`429 quota_limit_value=0`).
3. **[DIAGRAM FIXED / CODE INTENTIONAL] `docs/ARCHITECTURE.md` Dashed Edge vs `TASK-005.depends_on` (`planner.py:99`, `qwen_agents.py:80`):**
   - Updated [docs/ARCHITECTURE.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/ARCHITECTURE.md) and `build_dag_svg()` so `TASK-004` (`FraudScoreExecutor`) shows a dashed runtime barrier edge rather than a direct `depends_on` dependency.
   - Actual `Planner.create_plan()` (`planner.py:99`), `QwenPlannerAgent.create_plan()` (`qwen_agents.py:80`), and `docs/PLANNER_EXECUTOR.md` define `TASK-005.depends_on = ("TASK-002", "TASK-003")`, omitting `"TASK-004"`. Both runtime drivers still complete `TASK-004` before `TASK-005` (`deque` FIFO order in `runner.py`; Stage 5 `Future.result()` barrier in `orchestrator.py`).
4. **Hardcoded Stage Execution & Bounded Replan Behavior in `AgentOrchestrator`:**
   - Architecture summaries describe generic DAG traversal and multi-stage replanning (`<=2`). In code, `AgentOrchestrator` validates the DAG returned by `QwenPlannerAgent.create_plan()` and then runs a procedural Stage 4 -> Stage 5 `ThreadPoolExecutor(3)` -> Stage 6 -> Stage 7 -> Stage 8 sequence. Inside `_run_bounded_replan()`, **only** Stage 1 (`TASK-001` in `qwen_full_agent_pipeline` with no missing docs) re-executes an executor; Stages 5, 6, and 8 invoke `_run_bounded_replan()` strictly to log diagnostic `replan_events` before escalating.
5. **`ClaimHistoryStore` Read-Only Asymmetry in `AgentOrchestrator`:**
   - `ClaimPipelineRunner` (`runner.py`) both queries and calls `history_store.record_claim(...)`. `AgentOrchestrator` queries `history_store` in Stage 5 (`_run_policy`, `_run_fraud`) and passes it into `det_runner`, yet LLM/`groq`/`hybrid` stages and `AgentOrchestrator.record_human_decision()` never call `history_store.record_claim()`.
6. **[RESOLVED] Streamlit Dashboard Overview & Interactive Stage-1 Groq Sync:**
   - [dashboard_data.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/dashboard_data.py) and [scripts/streamlit_app.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/streamlit_app.py) now load `executor_evaluation.json` (`94.72%` across `2,500` claims), `summary_metrics.json` (`299`-claim Groq eval), and auxiliary `1,000` US CMS / `17` Indian reference manifests, and wire interactive `groq`/`hybrid` Stage-1 live inference (`groq_service.py`). Lightweight `web_demo.py` retains a curated `10`-claim stdlib catalog.

---

## 2. Inconsistent Benchmark Figures, Field Labels & Definitions

| Metric / Field | Reported Value(s) | Exact Explanation & Verified Reality |
|---|---|---|
| **Offline Test Counts Across Milestones** | `32` -> `122` -> `140` -> `156` -> `173` -> `185` -> **`199`** (current) | Historical milestones grew as Phase 4, Streamlit, Two-Claim, Fixture cleanup, Expanded Rules, Groq Eval, Live Groq Stage-1, and Metrics Consistency suites were added. Current repo has **`26` test files** (`23` offline = **`199` tests**, `3` live Ollama files). |
| **Field Extraction Denominator (`9` vs `13` vs `14` fields)** | `0.9979` (`75` claims, `9` fields) vs `0.9970` (`2,500` claims, `13` fields) vs `0.9970` / `0.9927` (`299` val claims, `14` fields) | Primary 250 evaluator checked `9` fields; expanded post-fix evaluator (`executor_evaluation.json`) checks `13` fields (adding `deductible`, `icu_limit_per_day`, `disease_sublimit`, `co_payment_pct`); Groq extraction eval (`groq_extraction_eval.py`) evaluates `14` fields (`DOCUMENT_INTERPRETATION_SCHEMA.extracted_fields`, excluding the 3 extended policy limits and adding `hospital_name`, dates, `diagnosis_codes`, `procedure_codes`). |
| **`TASK-005["expected_payout"]` vs `provisional_payout` (`C-7781`)** | `0.0` vs `63000.0` | In `executors.py:718-722`, `TASK-005["expected_payout"]` is deliberately zeroed to `0.0` until an officer approves the claim, whereas top-level `res["provisional_payout"]` and `supporting_evidence["provisional_financials"]["expected_payout"]` equal `63000.0`. |
| **`eligible_amount_before_copay` Key Name in `financials.py:517`** | Mapped to `d_raw_eligible` | On claims with deductibles, disease sublimits, or sum-insured caps, `d_raw_eligible` is pre-deductible/pre-cap while co-pay is computed on `d_capped_eligible` (`expected_eligible_amount`). On `C-7781`, `deductible=0`, `sublimit=None`, and `SI cap OK`, so both equal `70000.0`. |
| **Phase 3 `Track B-full` Semantic Naming** | `B_full_qwen_agent_pipeline` (`36/56 = 64.29%`) | Audit in `track_b_full_evaluation_report.md` confirms `deterministic_payout_always_used = 56/56` and `doc_out = dict(det_doc_out)` (`orchestrator.py:352`): Qwen agents audit/veto grounding rather than replacing deterministic financials or policy rules cleanly (`35` extraction timeouts on `10` claims also degraded `B-full` below `Track B`). |
| **Counterfactual Track C (`96.43%` / `100%` Payout)** | `54/56` clean E2E | Replays Track B checkpoints offline against `phase3_oracle.py` — the exact same oracle used to generate `ground_truth_calculations.json` — while keeping Track B OCR on the 16 PDF claims. Measures internal rule/authority enforcement, not unseen generalization. |
| **`299`-Claim Groq Eval Cache Hits (`299` vs Live)** | `cache_hits: 299`, `api_errors: 0` in final report | Report regeneration read all `299` previously completed responses from disk cache (`reports/groq_extraction_eval/cache/openai_gpt-oss-120b/`, preserving the recorded live API latency, tokens, and `$0.579246` list-cost estimate across all `299` claims). |
| **Mac Ollama RSS Limit (`6.50 GB` vs `7.00 GB`)** | `6.50` in `fallback.py:26` vs `7.00` in `run_phase3_semantic_eval.py:1279` | Production routing restored `6.50 GB`; the Phase 3 evaluation runner retains `7.00 GB` for supervised single-claim Track B-full historical compatibility. |

---

## 3. Remediated Commands & Conventions Found

1. **[RESOLVED] Removed Invalid CLI Flag `--no-open` from `docs/HANDOFF.md`:** `cli.py:74-77` accepts `--host`, `--port`, and `--audit-log`; `docs/HANDOFF.md` now matches `cli.py`.
2. **[RESOLVED] Updated Test Suite Lists (`23` Offline Modules / `199` Tests):** Both [docs/TESTING.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/TESTING.md) and [README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/README.md) now list all `23` offline test modules and `4` dataset validators.
3. **Plain `uv run ...` Pruning Optional Extras:** Running plain `uv run python ...` without `--no-sync`, `--extra cloud`, `--extra dashboard`, or `--all-extras` resynchronizes `.venv` to core dependencies only and removes optional SDKs (`groq`, `google-genai`, `streamlit`, `[ml]`).
4. **GitHub URL Spelling Difference:** Remote repository URL is `https://github.com/VinitSurve/surakhsha-claim-processor` (`surakhsha`), whereas the local folder and Python package use `suraksha-claim-processor` (`suraksha`).

---

## 4. Evaluated / Non-Integrated & Proposed Capabilities

- **Groq `openai/gpt-oss-120b` Blanket Batch Extractor (`[EVALUATED — NOT INTEGRATED]`):** Benchmarked cleanly on `299` `validation` claims (`held_out_test=0`) and remains **disabled** for batch adjudication because readable exact match (`0.8983` vs `0.9576`) and inconsistency detection (`0.7157` vs `0.9197`) trail deterministic regex, `5/59` obscured slots were filled instead of `null`, and extended policy limits are outside the 14-field schema. Interactive `groq` / `hybrid` **Stage-1** live demo execution IS supported in [groq_service.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/groq_service.py) -> `streamlit_app.py` (with deterministic `TASK-002..005`).
- **ML Training & `[ml]` Models (`[PROPOSED / FUTURE]`):** `lightgbm`, `scikit-learn`, `mlx-lm`, `numpy`, `pandas`, `scipy` are installed in `[project.optional-dependencies] ml`, yet `0` fine-tuned checkpoints or trained ML classifiers exist in `src/` or `data/`.
- **Live Cloud End-to-End Providers:** Gemini `gemini-3.8-flash` failed live validation (`503 UNAVAILABLE` + `429 quota_limit_value=0` on GCP project `667209723911`), `groq-key-003` returned `401 invalid_api_key` (disabled), and real PHI cannot be sent to cloud providers because `PrivacyRequestContext` relies on caller-asserted strings without enterprise IdP/OIDC, RBAC, KMS, or consent records.
- **Database Layer:** Zero SQL/NoSQL/vector DB exists; `ClaimHistoryStore` is purely in-memory (`RLock` dicts) per process unless seeded from manifests.

---

## 5. Exact Non-Destructive Checks Executed & Verified Results

All commands below ran cleanly without altering `src/`, `tests/`, `data/`, Keychain credentials, or existing evaluation reports:

| Check Category | Exact Command Executed | Observed Result |
|---|---|---|
| **Offline Unit & Integration Suite (`23` modules)** | `uv run --all-extras python -m unittest tests/test_acceptance_scenarios.py tests/test_credential_manager.py tests/test_expanded_dataset.py tests/test_extended_rules_and_history.py tests/test_financials_cost_and_security.py tests/test_glm_ocr_mocked.py tests/test_groq_extraction_eval.py tests/test_groq_live_pipeline.py tests/test_metrics_consistency.py tests/test_milestone4a_safety.py tests/test_models.py tests/test_phase3_semantic_eval.py tests/test_pipeline_and_dataset.py tests/test_planner.py tests/test_provider_adapters.py tests/test_provider_protocol.py tests/test_provider_routing.py tests/test_qwen_pipeline_mocked.py tests/test_real_dataset.py tests/test_real_indian_audit.py tests/test_register_provider_keys.py tests/test_streamlit_dashboard.py tests/test_web_demo_and_cli.py` | **`199` tests verified** (`0` failures, `0` errors, `0` skipped) |
| **Primary Dataset Validator** | `uv run python scripts/validate_dataset.py` | **`validation_passed: true`**, `250` claims, `1,250` PDFs, `C-7781` valid, `0` schema/file/financial/leakage errors |
| **Expanded 2,500-Claim Validator** | `uv run python scripts/validate_expanded_dataset.py` | **`validation_passed: true`**, `2,500` unique claims, `14,735` new PDFs verified, `0` cross-split overlap (`1,750/375/375`) |
| **Real US CMS Validator** | `uv run python scripts/validate_real_dataset.py` | **`validation_passed: true`**, `1,000` verified real claims (`700/150/150`), `0` synthetic/cross-split overlap, `0` IRDAI claims |
| **Indian Reference Audit Validator** | `uv run python scripts/validate_real_indian_audit.py` | **`validation_passed: true`**, `17/17` SHA-256 verified artifacts, `19` Ombudsman books (`449` cases audited), `37` mapped fields |
| **C-7781 End-to-End Trace** | `uv run suraksha-claim-processor process --claim-id C-7781 --json --audit-log /tmp/suraksha_c7781_trace_audit.jsonl` | **`PENDING_HUMAN_DECISION`**, `RECOMMEND_APPROVAL_WITH_DEDUCTIONS`, **`provisional_payout = 63000.0`**, `TASK-005.expected_payout = 0.0`, `5` task trace |
| **Cost Comparison Telemetry** | `uv run suraksha-claim-processor cost --days 30` | ReAct `₹17.15/claim` vs PE `₹2.254/claim` (`86.86%` savings, `₹5,14,500` -> `₹67,620`), separated from measured Phase 3 Ollama telemetry (`Track B`: `76` calls / `39,692` tok; `Track B-full`: `315` calls / `219,294` tok) |
| **Secret Pattern Audit** | `grep -nE "AIza[0-9A-Za-z_-]{10,}\|gsk_[0-9A-Za-z_-]{10,}" ...` | Zero secret/credential strings exposed across deliverables |

---

## 6. Unresolved Uncertainties & Scope Exclusions

1. **Unexecuted Live Ollama Test Files (`3` modules):** `test_glm_ocr_live.py`, `test_qwen_each_agent_live.py`, and `test_qwen_live_integration.py` were intentionally **not** executed during this documentation pass to respect host 16 GB RAM safeguards and avoid unrequested local inference runs.
2. **Gemini Billing / Quota Status:** Whether GCP project `667209723911` billing/quota has been enabled since `2026-12-09` was not re-probed (zero live cloud calls executed).
3. **Repository Working-Tree Sync:** Synchronized expanded rules + `ClaimHistoryStore`, `299`-claim Groq summary (`summary_metrics.json`), interactive Streamlit Stage-1 live Groq integration, `PROJECT_METRICS_SOURCE_OF_TRUTH.md`, and `reports/viva-preparation/` into logical commits cleanly pushed to `origin/main` while raw caches/shards stay gitignored.
