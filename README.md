# Suraksha Health Insurance — Intelligent Cashless Claim Processing Using the Planner–Executor Pattern

**MCA Major Project** — Deterministic financial adjudication paired with DAG-validated **Planner–Executor** AI orchestration, multi-provider privacy-gated LLM routing (`Gemini`, `Groq`, local `Ollama Qwen3-8B`), dual-engine OCR (`Tesseract` + selective `GLM-OCR`), interactive `groq`/`hybrid` Streamlit & HTTP demonstration workbenches, and mandatory human claims-officer final decision authority.

> [!IMPORTANT]
> **Governance, Scope & Academic Prototype Notice:**
> - **100% Synthetic Claim Adjudication:** All full 5-PDF cashless claim packages (`2,500` expanded claims / `15,985` PDFs, `250` preserved primary claims / `1,250` PDFs, `C-7781`, and `56` Phase 3 cases) use synthetic Indian-style scenarios — the repository does **not** hold public real-world Indian itemized claim packets.
> - **Strict Dataset Separation:** Legacy de-identified **US CMS Medicare** rows (`data/real/`, `1,000` structured rows, `0` PDFs) and **Indian regulatory/FHIR/Ombudsman reference files** (`data/real_indian/`, `17` files, `449` Ombudsman narratives) are strictly separated auxiliary reference suites — neither mixed into synthetic claims nor used as Indian 5-PDF training/evaluation packets.
> - **Mandatory Human Authority (`PENDING_HUMAN_DECISION`):** The system **never autonomously approves or rejects** a claim (`workflow_status = "PENDING_HUMAN_DECISION"`, `final_decision = None`, `approved_payout = None`). Automated fraud scores are deterministic heuristics (`confirmed_fraud = False` always), not calibrated ML probabilities, and a `provisional_payout` is **not** an approved payout.
> - **Research Prototype Only:** This project is an academic MCA prototype (not clinical production-ready); controls rely on caller-asserted metadata strings rather than enterprise OIDC/IdP, RBAC, KMS, or hospital tariff feeds, and synthetic benchmarks do **not** prove real-world generalization or universal hallucination prevention.

Authoritative machine-verified metrics reference: [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md).

---

## 1. Problem Statement & Project Objectives

Traditional ReAct-style AI claim pipelines invoke a large LLM repeatedly across multi-step reasoning (`~14` large calls/claim), creating high token costs, high tail latency, and non-deterministic payout math errors (`3.5%` incorrect payout target at `86%` autonomous completion under hypothetical assignment assumptions).

**Project Objectives:**
1. **Plan explicitly via validated DAGs:** Generate a structured 5-task DAG (`1` upfront planning call + `12%` modeled replanning overhead in cost comparisons), validate acyclicity via Kahn's topological sort (`ExecutionPlan`), and coordinate 5 specialized tasks (`document_extraction`, `policy_check`, `medical_code_check`, `fraud_score`, `payout_calculator`).
2. **Eliminate LLM financial hallucinations:** Execute all INR deductions (room-rent excess, proportionate doctor/nursing cuts, excluded consumables, ICU daily caps, annual deductible, disease sublimit, remaining sum-insured caps, co-payment) strictly via `decimal.Decimal` (`ROUND_HALF_EVEN`) inside [financials.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py).
3. **Preserve Human-in-the-Loop authority:** Restrict final adjudication exclusively to allowlisted human officers recorded in an append-only `0o600` [HumanDecisionAuditLog](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/human_review.py), keeping `TASK-005.expected_payout = 0.0` while surfacing `provisional_payout`.
4. **Enforce privacy and reliability across LLM providers:** Route authorized synthetic/local JSON calls through `RoutedLLMClient` (`Gemini`, `Groq`, local `Ollama` with `6.50 GB` production Mac RSS guard), excluding external `Keypool`, defaulting to `sensitive_local_only()`, and stopping retries on `AMBIGUOUS_OUTCOME` (`HTTP 500/502/503/504`, mid-flight timeouts).
5. **Quantify efficiency & accuracy honestly:** Publish reproducible synthetic benchmarks across `2,500` expanded claims (`15,985` PDFs, `41` scenarios), `250` preserved primary claims (`1,250` PDFs, `C-7781`), `299` `validation` claims on frozen Groq `openai/gpt-oss-120b` (`held_out_test` untouched), `189` scanned pages (`Tesseract` vs `GLM-OCR`), and `56` Phase 3 adversarial cases.

---

## 2. Verified Key Benchmarks & Metrics

All figures below map directly to validated repository JSONs documented in [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md).

### A. Expanded Synthetic Pipeline Benchmark (`2,500` Claims, `15,985` PDFs, `41` Scenarios — Post-Fix)
Evaluated deterministically across `development=1,750` / `validation=375` / `held_out_test=375` (`ClaimPipelineRunner` + Tesseract OCR, `0` cloud LLM calls) against independent `Decimal` `expanded_oracle.py` ([executor_evaluation.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/executor_evaluation.json), [before_after_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/before_after_evaluation_report.md)):

| Metric | Result (`n=2,500` unless noted) | Honest Scope & Definition |
|---|---:|---|
| Policy Validation Accuracy | **`99.68%`** | Policy rule verification vs `Decimal` oracle |
| Fraud 3-Class Macro-F1 (`low`/`medium`/`high`) | **`0.8682`** | Deterministic heuristic score (`confirmed_fraud = False` always) |
| Fraud Binary F1 (`medium+high`) | **`0.9669`** | `Precision = 0.9419`, `Recall = 0.9932` (`tp=584, fp=36, fn=4`) |
| Exact Payout Match (`±₹1.00`) | **`96.24%`** | Provisional INR match vs independent oracle (`2,406 / 2,500`) |
| Payout Mean Absolute Error (`MAE`) | **`₹3,110.10`** | Mean absolute INR difference across `2,500` claims |
| End-to-End Outcome Accuracy | **`94.72%`** | `2,368 / 2,500` (`132` honest mismatches noted below) |
| Original Primary Cohort (`existing_250`, `n=250`) | **`97.60%`** | Post-fix outcome & exact payout match across all `250` preserved claims |

- **Remaining `132 / 2,500` (`5.28%`) Mismatches:** `36/40` `disease_sublimit_capped` outcome-label differences (`100%` exact payout, bill `< sublimit` -> `APPROVED` vs GT `APPROVED_WITH_DEDUCTIONS`); `29/45` uninjected `operational_failure_simulation` (`9/9` fault-injection tests pass separately in `planner_replanning_evaluation.json`); `24/45` `duplicate_claim_attempt` (`21` first-arriving primaries + `3` unpaired repeats); `~43` multi-page / degraded scan OCR variance claims.
- **Preserved Historical `val+test` Snapshot (`75` primary claims, [evaluation_report.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/evaluation_report.json)):** `100.0%` classification/payout, `99.79%` 9-field accuracy, `₹0.00` MAE (reflects the `75`-claim `validation+test` primary partition only).

### B. Separate Groq `openai/gpt-oss-120b` Extraction Benchmark (`299` `validation` Claims)
Frozen inference comparison (`0` training/fine-tuning) strictly on **`299` scanned/multi-page `validation` claims** (**`held_out_test` `375` claims untouched**) ([summary_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_eval_299/summary_metrics.json), [groq_extraction_299_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_299_report.md)):
- **Schema Valid (`299`):** `100.0%` vs `100.0%` | **Doc Class / Missing / Dup:** `100.0%` vs `100.0%`
- **Readable `14`-Field Accuracy (`236` claims):** Deterministic Tesseract **`0.9970`** vs Groq `120B` `0.9927` (`0.9576` vs `0.8983` whole-claim exact)
- **Obscured/Missing-Bill Null Preservation (`59` slots):** Deterministic `12/59` (`20.34%`) vs Groq `120B` **`54/59` (`91.53%`)** (`5` fill violations for `120B`)
- **Cross-Doc Inconsistency:** Deterministic **`91.97%`** vs Groq `120B` `71.57%` | **Groq Telemetry:** `3,691.29 ms` mean (`6,482.52 ms` p95), `1,314,713` tokens, `$0.579246` est. list cost.
- *Scope note:* Evaluated separately and **not** enabled as a blanket automatic replacement in `ClaimPipelineRunner`; interactive Stage-1 `groq` / `hybrid` live inference is available cleanly in `AgentOrchestrator` + Streamlit.

### C. Separate OCR (`189` Pages) & Phase 3 (`56` Cases) Benchmarks
- **OCR (`189` scanned pages/engine, [ocr_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/glm_ocr/ocr_metrics.json)):** Default `Tesseract 5.5.4` (`445.51 ms/page`, `0.9706` key recall, `0.2646` CER) vs selective `GLM-OCR` (`19,614.61 ms/page`, `0.9037` key recall, `0.2242` CER).
- **Phase 3 (`56` adversarial cases, [track_b_full_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/phase3_semantic_evaluation/track_b_full_evaluation_report.md)):** Track A `67.86%`, Track B `67.86%`, Track B-full `64.29%` (still uses deterministic payout), Counterfactual Track C `96.43%` E2E / `100.0%` payout exact (**replays Track B checkpoints offline against the same `phase3_oracle.py` — does NOT prove real-world generalization**).

---

## 3. System Architecture & Planner–Executor Workflow

```mermaid
flowchart LR
    DOCS["Claim PDFs / Package"] --> P["Planner (Kahn DAG Check)"]
    P --> E1["TASK-001 Document Extraction (PyMuPDF + pdfplumber + Tesseract/GLM-OCR [+ Optional Groq Stage 1])"]
    E1 --> E2["TASK-002 Policy Check (+ ClaimHistoryStore read)"]
    E1 --> E3["TASK-003 Medical Code Check"]
    E1 --> E4["TASK-004 Fraud Risk Score (+ ClaimHistoryStore read; confirmed_fraud=False)"]
    E2 --> E5["TASK-005 Deterministic Payout Calculator (Decimal)"]
    E3 --> E5
    E4 -. Awaited in Stage 5 / FIFO .-> E5
    E5 --> HITL["PENDING_HUMAN_DECISION (TASK-005.expected_payout=0.0; provisional_payout surfaced)"]
    HITL --> OFF["Authorized Human Claims Officer (HumanDecisionAuditLog 0o600)"]
```

*(Note: `Planner.create_plan()` and `QwenPlannerAgent.create_plan()` set `TASK-005.depends_on = ("TASK-002", "TASK-003")`; both `ClaimPipelineRunner` FIFO `deque` traversal and `AgentOrchestrator` Stage-5 `ThreadPoolExecutor(3)` `.result()` barrier ensure `TASK-004` finishes before `TASK-005`.)*

### Five Specialized Executors
1. **Document Extraction (`DocumentExtractionExecutor`):** Routes born-digital PDFs (`alnum >= 80`) via `PyMuPDF` + `pdfplumber` and scanned PDFs through `220 DPI Tesseract 5.5.4` (or selective `glm-ocr:latest`), with optional Stage-1 Groq structured interpretation (`groq` / `hybrid` modes) reconciled deterministically.
2. **Policy Check (`PolicyCheckExecutor`):** Validates policy ID format (`SUR-HLT-YYYY-NNN`), active dates, sum insured, `ClaimHistoryStore` prior utilization, room-rent & ICU daily caps, deductible, disease sublimit, co-payment `parse_percentage`, consumables exclusion, 30-day waiting period, PED escalation, and explicit exclusions.
3. **Medical Code Check (`MedicalCodeCheckExecutor`):** Validates `15` canonical ICD-10 diagnosis codes, `10` procedure codes, and cross-document diagnosis mismatches.
4. **Fraud Risk Assessment (`FraudScoreExecutor`):** Deterministic additive risk heuristic (`duplicate_bill`, duplicate procedures, arithmetic mismatches, `>=2.1x` clinical outliers, high consumables ratio, round-5000, `ClaimHistoryStore` overlapping stays) guarded on unreadable scans and locked to `confirmed_fraud = False`.
5. **Payout Calculation (`PayoutCalculatorExecutor` + `financials.py`):** Verifies bill arithmetic (`±₹1.00`), executes exact `Decimal` deductions, holds provisional payout at `₹0.00` on holds, sets `TASK-005.expected_payout = 0.0`, and emits `PENDING_HUMAN_DECISION`.

---

## 4. Repository Structure & Technology Stack

- **Runtime & Deps:** Python `>= 3.13`, `uv` lockfile ([pyproject.toml](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/pyproject.toml), [uv.lock](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/uv.lock)). *(Use `--all-extras` or `--no-sync` with `uv run` when using optional `[dashboard]`, `[cloud]`, or `[ml]` extras.)*
- **PDF & OCR:** `PyMuPDF`, `pdfplumber`, `Pillow`, `pytesseract` (`Tesseract 5.5.4`), `reportlab`, optional `glm-ocr:latest`.
- **LLM & Credentials:** `jsonschema` Draft 2020-12, `google-genai >= 3.8.0`, `groq >= 1.7.0`, local `Ollama` (`qwen3:8b`). **Keypool is strictly excluded (`0` imports).**
- **Storage:** Zero SQL/NoSQL/vector DB — file manifests/logs (`0o600`), macOS Keychain via stdin, and in-memory `ClaimHistoryStore`.

| Path | Contents |
|---|---|
| `src/suraksha_claim_processor/` | Core DAG models, Planner, 5 executors, `financials.py`, `ingestion.py`, `history.py`, `human_review.py`, `orchestrator.py`, `runner.py`, `groq_service.py`, `groq_extraction_eval.py`, `cost_analysis.py`, `cli.py`, `web_demo.py`, `dashboard_data.py`, `llm/` |
| `scripts/` | Primary & expanded dataset builders/validators, US CMS & Indian reference validators, OCR/Phase 3/Groq runners, `demo_ui.py`, optional `streamlit_app.py`, `register_provider_keys.py` |
| `data/` | `2,500` expanded synthetic (`15,985` PDFs, `41` scenarios), `250` primary synthetic (`1,250` PDFs, `21` scenarios), `C-7781` (`5` PDFs), `data/real/` (`1,000` US CMS), `data/real_indian/` (`17` Indian ref files) |
| `tests/` | `22` deterministic offline test modules (`196+` tests) + `3` live local Ollama modules |
| `docs/` | Architecture, Data Flow, Planner–Executor, LLM Routing (+ `docs/phase4/`), Privacy, Financials, Evaluation, Testing, Demo/Streamlit Guides, Limitations, Decisions, Context/Session Logs |
| `reports/` | [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md), before/after & Groq 299 reports, OCR & Phase 3 logs, and `reports/viva-preparation/` PDFs/PPTX/diagrams |

---

## 5. Quickstart — Installation, Demo, CLI & Verification

### Installation & Local Workbenches (Open in Brave Browser)

```bash
uv sync --all-extras          # Or `uv sync` for core CLI + stdlib web demo only

# Stdlib local HTTP Workbench (Brave Browser: http://127.0.0.1:8765)
uv run suraksha-claim-processor serve --port 8765

# Optional Streamlit Workbench (supports deterministic, groq, hybrid, orchestrated_local)
uv run --no-sync streamlit run scripts/streamlit_app.py
```

Details & safety rules: [DEMO_GUIDE.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/DEMO_GUIDE.md) and [STREAMLIT_DASHBOARD.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/STREAMLIT_DASHBOARD.md).

### CLI & Verification Commands

```bash
# Process C-7781 (INR 63,000.00 provisional payout, PENDING_HUMAN_DECISION)
uv run --no-sync suraksha-claim-processor process --claim-id C-7781

# Finalize claim as authorized human officer (automated actor IDs blocked)
uv run --no-sync suraksha-claim-processor process --claim-id C-7781 \
  --officer-id OFFICER-101 --decision APPROVED_WITH_DEDUCTIONS --reason "Verified deductions"

# Reproducible ReAct vs Planner-Executor cost comparison (hypothetical assignment pricing)
uv run --no-sync suraksha-claim-processor cost --days 30

# Run all 4 dataset & reference validators
uv run --no-sync python scripts/validate_dataset.py
uv run --no-sync python scripts/validate_expanded_dataset.py
uv run --no-sync python scripts/validate_real_dataset.py
uv run --no-sync python scripts/validate_real_indian_audit.py
```

Full offline test suite (`22+` offline unittest modules): see [TESTING.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/TESTING.md).

---

## 6. Sample Claim `C-7781` Verification

- **Policy Terms (`SUR-HLT-2025-7781`):** Sum Insured `₹5,00,000`, Room Limit `1%/day = ₹5,000/day`, Stay `4` days, Co-Pay `10%`, Consumables Excluded.
- **Hospital Bill (`₹1,03,000`):** Room `₹8,000/day × 4 = ₹32,000` (`-₹12,000` excess), Doctor/Nursing `₹40,000` (`5,000/8,000 = 0.625` -> `-₹15,000` proportionate cut), Medicines `₹25,000`, Consumables `₹6,000` (`-₹6,000` excluded).
- **Result:** Eligible Amount = **`₹70,000`**, `10%` Co-pay = **`-₹7,000`**, **Provisional Payout = `₹63,000.00`**, `TASK-005.expected_payout = 0.0`, Status = **`PENDING_HUMAN_DECISION`**.

---

## 7. Core Engineering Summary (Viva Quick Highlights)

1. **Why Planner–Executor over ReAct?** Cuts assumed `14` large turns/claim (`₹17.15`) to `1` planning call (+`12%` modeled replanning = `1.12` large + `6` small -> `₹2.254/claim`, `86.86%` assumed cost reduction) while isolating INR math in deterministic `Decimal`.
2. **DAG Cycle Rejection & Concurrency:** `ExecutionPlan` runs Kahn BFS upfront; `ClaimPipelineRunner` traverses FIFO `deque` sequentially (and writes `ClaimHistoryStore`), whereas `AgentOrchestrator` runs Stage 5 via `ThreadPoolExecutor(3)` + `contextvars.copy_context().run(...)` and reads `ClaimHistoryStore`.
3. **Why Keep Deterministic Adjudication?** `financials.py` guarantees bit-reproducible `Decimal` rounding (`99.68%` policy accuracy, `96.24%` exact payout across `2,500` claims). Frozen Groq `openai/gpt-oss-120b` inference excels at obscured null preservation (`91.53%` vs `20.34%` regex) yet trails readable exact match (`0.8983` vs `0.9576`) and committed `5` obscured-fill violations, so Stage-1 Groq (`groq`/`hybrid`) pairs with deterministic validation and `PENDING_HUMAN_DECISION` authority.
