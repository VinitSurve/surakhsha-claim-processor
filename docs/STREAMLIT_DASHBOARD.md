# Suraksha | Intelligent Claims Workbench (Streamlit Demonstration UI)

A lightweight, optional **Streamlit** presentation interface layered cleanly on top of the existing Suraksha Health Insurance Planner–Executor backend ([scripts/streamlit_app.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/streamlit_app.py) + [dashboard_data.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/dashboard_data.py)).

> **Privacy, Safety & Governance Notice**
> - **Synthetic Data Only:** Only local curated synthetic claim packages (`C-7781` and generated splits) can be executed; arbitrary file uploads and host filesystem path exposure are disallowed.
> - **Local-Only Execution:** Claim runs invoke `AgentOrchestrator(mode="deterministic_baseline", privacy_context=PrivacyRequestContext.sensitive_local_only())` with zero cloud calls to Gemini or Groq.
> - **Human Decision Authority Preserved:** Every run preserves `workflow_status = "PENDING_HUMAN_DECISION"`, `final_decision = None`, and `approved_payout = None`. The dashboard never autonomously approves or rejects a claim.
> - **Optional Dependency:** Streamlit and Pandas live strictly in `[project.optional-dependencies] dashboard`; core Suraksha modules, CLI (`suraksha-claim-processor`), stdlib workbench (`scripts/demo_ui.py`), and `dashboard_data.py` run with zero Streamlit dependency.

---

## 1. Installation & Launch

Install core + optional dashboard packages using `uv`:

```bash
# Install Streamlit dashboard extra alongside core dependencies (or --all-extras for cloud + dashboard)
uv sync --extra dashboard
```

Launch the local workbench (open in **Brave Browser**):

```bash
uv run --extra dashboard streamlit run scripts/streamlit_app.py
```

The existing stdlib local web workbench ([scripts/demo_ui.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/demo_ui.py)) and CLI (`uv run suraksha-claim-processor ...`) remain unchanged and independently runnable.

---

## 2. Dashboard Sections

Navigation is organized via a 4-page sidebar radio control:

1. **Overview Dashboard**
   - Reads static repository artifacts (`data/manifests/dataset_summary.json`, `data/manifests/validation_report.json`, `reports/evaluation_report.json`, `reports/ocr_benchmark.json`, `reports/phase3_semantic_evaluation/comparison_metrics.json`, and `reports/phase3_semantic_evaluation/track_c_counterfactual_metrics.json`) using read-only `@st.cache_data` loaders.
   - Displays real dataset totals (`250` primary synthetic claims, `1,250` PDFs across `175/37/38` train/val/test, `585` digital vs `665` scanned PDFs, `21` scenarios, validation status), split evaluation metrics, Tesseract vs GLM-OCR metrics, and Phase 3 Tracks A/B/B-full/C comparison with explicit synthetic & same-oracle replay disclosures.
   - Surfaces missing or malformed report files cleanly via warning banners instead of fabricating values.

2. **Run a Synthetic Claim**
   - Exposes a validated synthetic claim selector (`C-7781` followed by `test`, `validation`, and `train` claim IDs) with `tesseract` or `auto` local OCR selection.
   - Clicking **Run Claim** executes a fresh (uncached) run via `AgentOrchestrator`, presenting workflow status (`PENDING_HUMAN_DECISION`), recommended action, provisional payout (`₹63,000.00` for `C-7781`), synthetic ground-truth comparison, planner DAG tasks, document/missing/duplicate/consistency findings, policy check, medical code check, non-conclusive fraud risk (`confirmed_fraud = False`), deduction explanations, and human escalation reasons.

3. **Execution Trace**
   - Documents all five specialized Suraksha executors (`document_extraction`, `policy_check`, `medical_code_check`, `fraud_score`, `payout_calculator`).
   - Displays the active claim's ordered DAG steps, task dependencies (`depends_on`), task statuses, replanning events, escalation events, sanitized audit events (with host paths scrubbed), and recorded `total_pipeline_ms` without fabricating missing per-task timers.

4. **Financial Analysis**
   - Walks through the deterministic `C-7781` payout calculation strictly via [financials.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py) (`calculate_payout`), including interactive simulation of `previously_utilized_sum_insured` (`₹5,00,000` sum insured, `₹32,000` actual vs `₹20,000` allowed room rent, `₹15,000` proportionate deduction, `₹6,000` excluded consumables, `₹70,000` eligible, `10%` co-pay `₹7,000`, **`₹63,000.00`** final provisional payable).
   - Displays the financial breakdown for whichever claim was run on Page 2.
   - Renders the exact [cost_analysis.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/cost_analysis.py) ReAct vs Planner–Executor model accounting explicitly for the **12% extra planner call** (`1.12` large + `6` small calls -> `₹2.2540/claim` vs `₹17.1500/claim`, `86.86%` savings under hypothetical assignment pricing), separately from measured zero-charge local Ollama (`qwen3:8b`) token telemetry.

---

## 3. Limitations & Boundaries

- Claim executions inside the Streamlit workbench use `deterministic_baseline` (`AgentOrchestrator`) so demonstrations run reproducibly on the local host without waiting on `qwen3:8b` memory headroom or paid cloud credentials; historical Phase 2 / Phase 3 LLM benchmarks (`Track B`, `Track B-full`, `Track C`) are shown on the Overview page from verified saved reports.
- Dataset metrics and synthetic claims are generated for research and MCA demonstration purposes and do not represent real patient records or hospital billing accuracy in clinical production.
- Claim officer sign-off actions remain handled via CLI (`suraksha-claim-processor process --officer-id ... --decision ...`) or the stdlib workbench (`scripts/demo_ui.py`) rather than adding write/mutation endpoints inside the Streamlit presentation layer.
