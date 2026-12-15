# AI Assistant Technical Context — Suraksha Claim Processor

> [!IMPORTANT]
> Single authoritative metrics source: [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md). Never mix metrics across the `2,500`-claim pipeline benchmark, `299`-claim Groq validation eval, `189`-page OCR benchmark, `56`-case Phase 3 stress test, or `1,000`-record US CMS dataset.

---

## 1. Repository & Runtime Environment

- **Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor` (`main`) | Python `>=3.13`, Tesseract `5.5.4`, PyMuPDF, `uv` (`always use --all-extras` or `--no-sync`).
- **Core Package:** `src/suraksha_claim_processor/` (`models.py`, `planner.py`, `financials.py`, `history.py`, `runner.py`, `orchestrator.py`, `groq_service.py`, `dashboard_data.py`, `human_review.py`, `llm/*`, `executors/*`).
- **Credentials & Exclusions:**
  - Native credential management (`suraksha.llm.gemini`, `suraksha.llm.groq`) stored in macOS Keychain via `APIKeyManager` + `MacOSKeychainSecretStore`.
  - **KEYPOOL IS STRICTLY EXCLUDED** (`0` imports/references). Never log raw keys, aliases, `cred-*` IDs, or `org_*` IDs. `groq-key-003` remains disabled (`HTTP 401`). All `10` Gemini keys hit `429 RESOURCE_EXHAUSTED` on Dec 2026 live tests.

---

## 2. Validated Datasets & Current Verified Benchmarks

1. **Expanded Synthetic Benchmark (`2,500` claims / `15,985` PDFs / `41` scenarios):**
   - Splits (`0` cross-split leaks): `development = 1,750`, `validation = 375`, `held_out_test = 375` (`250` legacy claims preserved in `existing_250`).
   - Post-fix deterministic (`executor_evaluation.json`): `99.68%` policy, `99.68%` medical, **`0.8682` Fraud Macro-F1**, **`0.9669` Fraud Binary F1**, **`96.24%` payout exact (`±₹1`)**, **`₹3,110.10` MAE**, **`94.72%` E2E outcome match** (`97.60%` on `existing_250`), plus **`9/9` replanning** & **`6/6` negative DAG** tests passing.
2. **Groq `openai/gpt-oss-120b` `299`-Claim Validation Benchmark (`summary_metrics.json`):**
   - Strictly drawn from `validation` (`375` total -> `299` scanned/multi-page); **`held_out_test = 0` untouched**.
   - `100%` schema valid, `100%` doc classification & missing/dup list match, `71.57%` inconsistency detection (vs `91.97%` det.), `99.27%` readable `14`-field accuracy (vs `99.70%` det.), `89.83%` whole-claim exact match (vs `95.76%` det.), **`91.53%` (`54/59`) null preservation** (vs `20.34%` det.), `0` ungrounded hallucinations, `3,691.29 ms` mean latency, `$0.579246` est. developer cost.
3. **Interactive Streamlit Stage-1 Live Groq (`groq_service.py` + `streamlit_app.py`):**
   - Supports `deterministic`, `groq` (strict Stage-1 `TASK-001` via Keychain, zero silent fallback), `hybrid` (deterministic field verification + explicit recorded fallback), and `orchestrated_local` (`qwen3:8b`).
   - Selectable models: `openai/gpt-oss-120b`, `openai/gpt-oss-20b`.
   - Downstream `TASK-002..005` remain deterministic everywhere; blanket offline extraction replacement remains disabled.
4. **OCR (`189` pages) & Phase 3 (`56` cases):**
   - Tesseract `445.51 ms/pg` (`0.9706` key recall, `0.9907` field acc) vs GLM-OCR `19,614.61 ms/pg` (`0.2242` CER, `0.9294` field acc).
   - Phase 3 (`56` cases): Track A `38/56` (`67.86%`), Track B `38/56`, Track B-full `36/56`, Counterfactual Track C `54/56` (`96.43%`, `100%` payout, **same-oracle replay disclosure**).
5. **Auxiliary Reference Datasets (`0` synthetic overlap):**
   - `data/real/`: `1,000` US CMS 2008 BSA Inpatient PUF records (`0` PDFs, `NOT EVALUABLE`).
   - `data/real_indian/`: `17` statutory/FHIR/Ombudsman files (`449` Ombudsman narratives, `0` itemized cashless PDF packets).

---

## 3. Architectural Non-Negotiables

- **DAG:** `ExecutionPlan` (`planner.py`, `qwen_agents.py`) checks acyclicity via Kahn BFS (`models.py`); `TASK-005.depends_on = ("TASK-002", "TASK-003")` (`TASK-004` still completes prior to `TASK-005` in FIFO sequential runner & Stage 5 `ThreadPoolExecutor` await in `orchestrator.py`).
- **Privacy & Human Authority:** Fail-closed `sensitive_local_only()` default (`contextvars.copy_context()` in Stage 5 workers); `workflow_status="PENDING_HUMAN_DECISION"`, `final_decision=None`, `approved_payout=None`, `task_outputs["TASK-005"]["expected_payout"]==0.0`.
- **Replanning & History:** `max_replans=2` executes Stage-1 (`TASK-001`) re-extraction in `qwen_full_agent_pipeline`; `ClaimHistoryStore` is in-memory `RLock` (`ClaimPipelineRunner` reads/writes; orchestrated LLM/`groq` stages query read-only).
