# Suraksha Health Insurance — Intelligent Cashless Claim Processing Using the Planner–Executor Pattern

**MCA Major Project** — Deterministic financial adjudication paired with DAG-validated **Planner–Executor** AI orchestration, multi-provider privacy-gated LLM routing (`Gemini`, `Groq`, local `Ollama Qwen3-8B`), dual-engine OCR (`Tesseract` + selective `GLM-OCR`), and mandatory human claims-officer final decision authority.

> **Safety & Compliance Notice:** This system processes **synthetic claim data only**. It **never autonomously approves or rejects** a health insurance claim (`workflow_status = "PENDING_HUMAN_DECISION"`, `final_decision = None`), never confirms fraud from statistical risk scores, and blocks unauthorized cloud transmission of sensitive claim records by default.

---

## 1. Problem Statement & Project Objectives

Traditional ReAct-style AI claim pipelines invoke a large LLM repeatedly across multi-step reasoning (`~14` large calls/claim), creating high token costs, high tail latency, and non-deterministic payout math errors (`3.5%` incorrect payout rate at `86%` autonomous completion under project assumptions).

**Project Objectives:**
1. **Plan explicitly via validated DAGs:** Decompose claim adjudication into `1` structured planning call (`+12%` bounded replanning rate) plus `5` specialized task steps covering document extraction, policy checking, medical-code validation, fraud risk scoring, and deterministic payout calculation.
2. **Eliminate LLM financial hallucinations:** Execute all INR deductions (room-rent limits, proportionate doctor/nursing deductions, excluded consumables, sum-insured caps, co-payment) using `decimal.Decimal` arithmetic rather than LLM predictions.
3. **Preserve Human-in-the-Loop authority:** Restrict final claim approval/rejection/hold exclusively to authorized human claims officers recorded in an append-only `0o600` audit trail.
4. **Enforce privacy and reliability across LLM providers:** Route authorized cloud/local structured JSON calls through `RoutedLLMClient` with health-aware multi-key selection, `6.50 GB` Mac memory protection, fail-closed privacy defaults, and ambiguous-outcome stops (`HTTP 500/502/503` and mid-flight timeouts).
5. **Quantify efficiency & accuracy honestly:** Benchmark OCR (`189` scanned pages), deterministic synthetic splits (`250` claims / `1,250` PDFs), adversarial Phase 3 evaluation (`56` cases), and ReAct vs Planner–Executor cost savings (`86.86%` under assignment assumptions).

---

## 2. System Architecture & Planner–Executor Workflow

```mermaid
flowchart LR
    DOCS["Claim PDFs / Upload"] --> P["Planner (DAG + Cycle Check)"]
    P --> E1["TASK-001 Document Extraction (PyMuPDF + pdfplumber + Tesseract/GLM-OCR)"]
    E1 --> E2["TASK-002 Policy Check"]
    E1 --> E3["TASK-003 Medical Code Check"]
    E1 --> E4["TASK-004 Fraud Risk Score"]
    E2 --> E5["TASK-005 Deterministic Payout Calculator (Decimal)"]
    E3 --> E5
    E5 --> HITL["PENDING_HUMAN_DECISION"]
    HITL --> OFF["Authorized Human Claims Officer (HumanDecisionAuditLog)"]
```

### Five Specialized Executors

1. **Document Extraction (`DocumentExtractionExecutor`):** Combines `PyMuPDF` digital text extraction, `pdfplumber` tables, and `Tesseract 5.5.4` OCR (with selective `glm-ocr:latest` recovery) to extract INR/date fields, classify document types, flag missing mandatory documents, catch duplicate bills, and detect unreadable amounts without fabricating values.
2. **Policy Check (`PolicyCheckExecutor`):** Validates policy identifier format, active coverage window vs admission date, sum insured, room-rent limits, co-payment percentage, consumables coverage, and PED waiting-period escalation flags.
3. **Medical Code Check (`MedicalCodeCheckExecutor`):** Checks ICD-10 diagnosis codes, procedure codes, and cross-document diagnosis mismatches.
4. **Fraud Risk Assessment (`FraudScoreExecutor`):** Computes risk scores from concrete indicators (duplicate bills, duplicate procedures, bill arithmetic mismatches, billing outliers, high consumables ratio) with `confirmed_fraud = False` enforced unconditionally.
5. **Payout Calculation (`PayoutCalculatorExecutor` + `financials.py`):** Computes exact `Decimal` deductions, holds provisional payout at `₹0.00` on missing/contradictory/invalid data, explains every deduction, and emits `PENDING_HUMAN_DECISION`.

---

## 3. Technology Stack & Repository Structure

- **Language & Environment:** Python `>= 3.13`, `uv` dependency lockfile ([pyproject.toml](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/pyproject.toml), [uv.lock](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/uv.lock)).
- **Document & OCR Pipeline:** `PyMuPDF`, `pdfplumber`, `Pillow`, `pytesseract` (`Tesseract 5.5.4`), `reportlab`, optional local `glm-ocr:latest`.
- **Structured LLM Routing:** `jsonschema` Draft 2020-12, `google-genai >= 3.8.0`, `groq >= 1.7.0`, local `Ollama` (`qwen3:8b`). **Keypool is explicitly excluded.**
- **Web Workbench & CLI:** Python stdlib `ThreadingHTTPServer` + vanilla HTML/JS + `argparse` (`0` heavy frontend frameworks).

| Path | Purpose |
|---|---|
| `src/suraksha_claim_processor/` | Core Planner DAG, 5 executors, `financials.py`, `ingestion.py`, `human_review.py`, `orchestrator.py`, `cost_analysis.py`, `cli.py`, `web_demo.py`, `dashboard_data.py`, `llm/` multi-provider subsystem |
| `scripts/` | Dataset builder & validator, OCR/Qwen/Phase 3 benchmarks, CLI claim runner, stdlib web demo (`demo_ui.py`), optional Streamlit workbench (`streamlit_app.py`) |
| `data/` | `250` claims / `1,250` PDFs, Draft 2020-12 schemas, source licenses ([SOURCES_AND_LICENSES.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/sources/SOURCES_AND_LICENSES.md)), preserved case study `C-7781`, manifests |
| `tests/` | `15` deterministic offline test modules + guarded live Ollama tests |
| `docs/` | Architecture, Data Flow, Planner–Executor, LLM Routing (+ `docs/phase4/`), Privacy & Security, Financials, Evaluation, Testing, Demo Guide, Limitations |
| `reports/` | Audit matrix, test/evaluation/security reports, OCR benchmark, Phase 3 checkpoints, `FINAL_PROJECT_DELIVERY.md` |

---

## 4. Quickstart — Installation, Demo, CLI & Verification

### Installation

```bash
uv sync
```

*(Requires Python `>= 3.13`, `uv`, and local `tesseract` OCR with `eng` language data; optional extras: `--extra cloud`, `--extra dashboard`, or `--all-extras`.)*

### Run the Interactive Local Web Workbench (Use Brave Browser)

```bash
uv run python scripts/demo_ui.py --port 8765
# Open http://127.0.0.1:8765 in Brave Browser
```

### Run the Optional Streamlit Demonstration Dashboard (Use Brave Browser)

```bash
# Install optional Streamlit presentation dependency (core works without it)
uv sync --extra dashboard

# Launch Suraksha | Intelligent Claims Workbench locally
uv run --extra dashboard streamlit run scripts/streamlit_app.py
# Open the printed 127.0.0.1 / localhost URL in Brave Browser
```

Sections: **Overview Dashboard**, **Run a Synthetic Claim** (`PENDING_HUMAN_DECISION` enforced, synthetic IDs only, local-only execution), **Execution Trace** (DAG steps, dependencies, replans/escalations), and **Financial Analysis** (`C-7781 = ₹63,000` breakdown + ReAct vs Planner–Executor `12%` replanning cost model). Full details & limitations: [STREAMLIT_DASHBOARD.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/STREAMLIT_DASHBOARD.md).

### Run CLI Workflows

```bash
# List featured synthetic scenarios
uv run suraksha-claim-processor scenarios

# Process C-7781 reference case (INR 63,000 provisional payout, PENDING_HUMAN_DECISION)
uv run suraksha-claim-processor process --claim-id C-7781

# Process missing-document claim CLM-0218 (escalates cleanly with INR 0.00)
uv run python scripts/process_claim.py --claim-id CLM-0218

# Finalize claim as authorized human officer (non-human IDs rejected cleanly)
uv run suraksha-claim-processor process --claim-id C-7781 \
  --officer-id OFFICER-101 --decision APPROVED_WITH_DEDUCTIONS --reason "Verified deductions"

# Reproducible ReAct vs Planner-Executor cost report
uv run suraksha-claim-processor cost --days 30
```

### Run Tests & Dataset Validation

```bash
# Deterministic offline test suite (all 15 offline test files; install --all-extras for AppTest + cloud adapters)
uv run python -m unittest \
  tests/test_models.py tests/test_planner.py tests/test_pipeline_and_dataset.py \
  tests/test_financials_cost_and_security.py tests/test_acceptance_scenarios.py \
  tests/test_web_demo_and_cli.py tests/test_qwen_pipeline_mocked.py \
  tests/test_glm_ocr_mocked.py tests/test_phase3_semantic_eval.py \
  tests/test_provider_protocol.py tests/test_credential_manager.py \
  tests/test_provider_adapters.py tests/test_provider_routing.py \
  tests/test_milestone4a_safety.py tests/test_streamlit_dashboard.py -v

# Verify dataset manifests, schemas, split leakage, and financial math (250 claims / 1,250 PDFs)
uv run python scripts/validate_dataset.py
```

---

## 5. Sample Claim `C-7781` Verification

- **Policy Terms:** Sum Insured `₹5,00,000`, Room Limit `1%/day = ₹5,000/day`, Stay `4 days`, Co-Pay `10%`, Consumables Excluded.
- **Hospital Bill (`₹1,03,000`):** Room `₹8,000/day × 4 = ₹32,000` (Excess `-₹12,000`), Doctor/Nursing `₹40,000` (Proportionate deduction `5,000/8,000 = 0.625` -> `-₹15,000`), Medicines `₹25,000`, Consumables `₹6,000` (Excluded `-₹6,000`).
- **Result:** Eligible Amount = **`₹70,000`**, Co-pay `10%` = **`-₹7,000`**, **Provisional Payable = `₹63,000`**, Status = **`PENDING_HUMAN_DECISION`**.

Detailed analysis: [ARCHITECTURE.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/ARCHITECTURE.md), [FINANCIAL_CALCULATIONS.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/FINANCIAL_CALCULATIONS.md), [EVALUATION.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/EVALUATION.md), [LIMITATIONS.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/LIMITATIONS.md).

---

## 6. MCA Viva Preparation Guide

1. **Why Planner–Executor instead of ReAct?** ReAct runs `~14` large LLM calls per claim (`₹17.15/claim`) with higher token waste and calculation risk. Planner–Executor uses `1` large planning call (`+12%` replanning) and targeted specialized steps (`₹2.254/claim`, saving `86.86%`), isolating deterministic arithmetic from LLM reasoning.
2. **What is a planner?** The planner (`Planner` / `QwenPlannerAgent`) inspects available claim files and outputs a structured 5-task JSON workflow defining executor order and failure handling without executing tools directly.
3. **What is an executor?** A single-purpose worker (`DocumentExtraction`, `PolicyCheck`, `MedicalCodeCheck`, `FraudScore`, `PayoutCalculator`) performing one bounded validation or extraction step.
4. **What is a DAG?** A **Directed Acyclic Graph** (`ExecutionPlan`) verified with Kahn's topological sort so cycles and invalid dependencies fail before execution and independent branches (`Policy`, `Medical`, `Fraud`) depend cleanly on `TASK-001` before `TASK-005`.
5. **Why deterministic payout calculations?** Insurance deductions (proportionate room limits, sum-insured exhaustion, decimal rounding) cannot tolerate stochastic LLM math. `financials.py` uses `decimal.Decimal` so identical inputs always yield exact audit-reproducible INR outputs.
6. **What is human-in-the-loop (HITL)?** Automated components may recommend approval/deductions/rejection/escalation, but claims stay `PENDING_HUMAN_DECISION` with `final_decision=None` until an allowlisted human claims officer records a decision (`HumanDecisionAuditLog`).
7. **Why use OCR?** Hospital bills and lab sheets arrive as scanned PDFs (`665 / 1,250` documents in our benchmark). Local `Tesseract 5.5.4` extracts text fast (`~445.51 ms/page`, `0.9706` key-token recall) without paid APIs, leaving unreadable fields `None` instead of guessing.
8. **Why multiple LLM providers?** Supporting Gemini, Groq, and local Ollama (`qwen3:8b`) avoids single-vendor lock-in and keeps sensitive claims local-only while enabling authorized cloud routing on synthetic workloads via one `StructuredJsonClient` protocol.
9. **How does failover work?** `RoutedLLMClient` filters eligible credentials by `KeyHealthTracker` (auth quarantine, rate-limit cooldown) and `QuotaDomainTracker`, atomically reserves a key outside locks, and fails over across providers only when safe (`DEFINITIVE_FAILURE`) within bounded attempt caps.
10. **What is an ambiguous API outcome?** When an API returns `HTTP 500`, `502`, `503`, `504`, or a mid-flight `ReadTimeout`/`APITimeoutError` without pre-dispatch proof, Gemini/Groq lack server `Idempotency-Key` deduplication. Retrying or rotating could duplicate execution and double-bill tokens, so the router stops immediately (`AMBIGUOUS_OUTCOME`).
11. **How is privacy protected?** Sensitive health claims default to `local_only=True` at both `AgentOrchestrator` and `RoutedLLMClient` (`scoped_privacy_context`), blocking direct cloud adapters (`CLOUD_PRIVACY_BLOCKED`), scrubbing secrets from logs, restricting audit logs to `0o600`, and documenting that production requires IdP/RBAC/consent.
12. **What are the limitations of synthetic evaluation?** Generated PDFs and Counterfactual Track C (`96.43%` using the same reference oracle) demonstrate internal consistency and schema/authority safety, not clinical generalization on real hospital billing formats; live cloud APIs remain unverified without user-supplied credentials.
