# Suraksha Health Insurance — Technical Walkthrough & MCA Viva Preparation Report

**Project Title:** Suraksha Health Insurance — Intelligent Cashless Claim Processing Using the Planner–Executor Pattern  
**Course / Context:** Agentic AI Foundations — MCA Major Project / Case Study 51 (`CO4`)  
**Remote Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor` *(note GitHub slug spelling `surakhsha` vs local package/directory `suraksha-claim-processor`)*  
**Local Workspace:** `/Users/vinit/Vinit/ITM/Agent AI Foundations/Major Project/suraksha-claim-processor`  
**Repository Metrics Ledger:** [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md)  

> [!IMPORTANT]
> **Classification Legend Used Throughout This Report:**
> - **[IMPLEMENTED — PRODUCTION / CORE]:** Active code paths in `src/suraksha_claim_processor/` and `scripts/` wired into the runtime pipeline, CLI, or web UI.
> - **[EVALUATED — NOT INTEGRATED]:** Completed experimental harnesses/benchmarks (e.g., `groq_extraction_eval.py` 299-claim `openai/gpt-oss-120b` extraction, Phase 3 counterfactual Track C oracle replay, `GLM-OCR` benchmark) whose results are recorded in `reports/` without altering production execution.
> - **[PROPOSED / FUTURE]:** Design recommendations and production-readiness prerequisites identified in audits/docs (e.g., `Qwen3-4B` QLoRA via `mlx-lm`, LightGBM fraud scoring, OIDC/RBAC/KMS enterprise controls) that are **not** yet trained or deployed.

---

## 1. Executive Project Summary & Implementation Status

**Suraksha Claim Processor** is an inference-only cashless health insurance claim adjudication prototype designed around the **Planner–Executor pattern**. Rather than letting a monolithic ReAct agent loop call tools repeatedly and compute rupee deductions stochastically, Suraksha decouples:
1. **Explicit Workflow Planning** (`1` DAG plan call + bounded `max_replans = 2`, validated via Kahn's topological sort).
2. **Five Specialized Executors** (`document_extraction`, `policy_check`, `medical_code_check`, `fraud_score`, `payout_calculator`) with parallel Stage 5 orchestration (`ThreadPoolExecutor(max_workers=3)` in `AgentOrchestrator`) and sequential topological traversal (`ClaimPipelineRunner`).
3. **Deterministic INR Financial Arithmetic** (`decimal.Decimal` with `ROUND_HALF_EVEN` inside [financials.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py)).
4. **Mandatory Human-in-the-Loop Governance** (`PENDING_HUMAN_DECISION`, `final_decision = None`, `confirmed_fraud = False`, append-only `0o600` [HumanDecisionAuditLog](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/human_review.py#L123-L252)).
5. **Fail-Closed Cloud Privacy & Multi-Key Provider Routing** (`RoutedLLMClient` unifying Gemini, Groq, and local Ollama `qwen3:8b` under `StructuredJsonClient`, excluding external `Keypool`).

| Capability Area | Status | Primary Evidence |
|---|---|---|
| Core Planner–Executor DAG, 5 Executors, `Decimal` INR Engine, HITL Audit Log | **[IMPLEMENTED — PRODUCTION]** | [models.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/models.py), [planner.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/planner.py), [executors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py), [financials.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py), [human_review.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/human_review.py) |
| Dual-Engine PDF Ingestion (`PyMuPDF` + `pdfplumber` + `Tesseract 5.5.4`; selective `GLM-OCR`) | **[IMPLEMENTED — PRODUCTION]** | [ingestion.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py), [glm_ocr_adapter.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/glm_ocr_adapter.py) |
| Extended Policy Rules (`deductible`, `icu_limit_per_day`, `disease_sublimit`, `30d waiting period`, `explicit exclusions`) + `ClaimHistoryStore` | **[IMPLEMENTED — PRODUCTION / CORE]** | [history.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/history.py), [executors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py), [before_after_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/before_after_evaluation_report.md) |
| Multi-Provider Routing, macOS Keychain Credentials, Privacy Gate, `AMBIGUOUS_OUTCOME` Stop | **[IMPLEMENTED — PRODUCTION]** | [routed_client.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/routed_client.py), [privacy.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/privacy.py), [fallback.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/fallback.py) |
| CLI, Stdlib HTTP Workbench (`127.0.0.1`), Optional Streamlit Dashboard (`deterministic` / `groq` / `hybrid` / `orchestrated_local` Stage-1 live inference) | **[IMPLEMENTED — PRODUCTION]** | [cli.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/cli.py), [web_demo.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/web_demo.py), [groq_service.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/groq_service.py), [streamlit_app.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/streamlit_app.py) |
| Groq `openai/gpt-oss-120b` 299-Claim Validation Extraction Benchmark (Blanket Replacement Disabled) | **[EVALUATED — NOT INTEGRATED]** | [groq_extraction_eval.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/groq_extraction_eval.py), [groq_extraction_299_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_299_report.md), [summary_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_eval_299/summary_metrics.json) |
| Phase 3 56-Case Semantic Eval (Tracks A, B, B-full, Counterfactual Track C) | **[EVALUATED — NOT INTEGRATED]** | [phase3_oracle.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/phase3_oracle.py), [phase3_validator.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/phase3_validator.py), [track_b_full_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/phase3_semantic_evaluation/track_b_full_evaluation_report.md) |
| ML Model Fine-Tuning (`Qwen3-4B` QLoRA via `mlx-lm`, LightGBM Fraud Scorer) & Enterprise IdP/KMS/RBAC | **[PROPOSED / FUTURE]** | [training_readiness_audit_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/training_readiness_audit_report.md), [final_security_review.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/final_security_review.md) |

---

## 2. Complete System Architecture

### 2.1 High-Level Orchestration & Execution Graph

```mermaid
flowchart TD
    DOCS["Claim Package PDFs / Structured Inputs"] --> GATE{"Orchestrator Privacy Gate<br/>(AgentOrchestrator default: sensitive_local_only)"}
    GATE -- "Cloud Blocked on Sensitive" --> ESC_PRIV["CLOUD_PRIVACY_BLOCKED -> PENDING_HUMAN_DECISION (INR 0.00)"]
    GATE -- "Local-Only or Authorized Synthetic" --> PLAN["Planner (Deterministic Planner or QwenPlannerAgent -> PLANNER_PLAN_SCHEMA)"]
    PLAN --> DAG["ExecutionPlan DAG Validator (Kahn's Topological Sort + Acyclicity Check)"]
    DAG -- "Cycle / Unknown Dep / Invalid Executor" --> ESC_DAG["Safe Escalation (PENDING_HUMAN_DECISION, INR 0.00)"]
    DAG -- "Valid 5-Task DAG" --> T1["TASK-001: DocumentExtractionExecutor<br/>(PyMuPDF + pdfplumber + Tesseract/GLM-OCR [+ QwenDoc audit])"]
    T1 -- "Missing Mandatory Doc / Unreadable" --> REPLAN1{"Bounded Replan (<=2)?<br/>(Re-runs TASK-001 only if non-missing & qwen_full)"}
    REPLAN1 -- "Unresolved / Missing Doc" --> ESC_DOC["RECOMMEND_REQUEST_DOCUMENTS or RECOMMEND_ESCALATION (INR 0.00)"]
    REPLAN1 -- "Recovered" --> STAGE5
    T1 -- "Success" --> STAGE5["Stage 5: Independent Branches<br/>(AgentOrchestrator: ThreadPoolExecutor(3) + copy_context().run;<br/>ClaimPipelineRunner: Sequential Kahn BFS deque)"]
    STAGE5 --> T2["TASK-002: PolicyCheckExecutor<br/>(+ QwenPolicyCheckAgent)"]
    STAGE5 --> T3["TASK-003: MedicalCodeCheckExecutor<br/>(+ QwenMedicalCodeCheckAgent)"]
    STAGE5 --> T4["TASK-004: FraudScoreExecutor<br/>(+ QwenFraudAssessmentAgent; confirmed_fraud=False)"]
    T2 --> PRE_PAY{"Pre-Payout Validation Gate<br/>(consistency_issues / policy conflicts / missing policy / hallucinations)"}
    T3 --> PRE_PAY
    T4 -. "Audited before Stage 6/7 in Orchestrator<br/>(Note: omitted from TASK-005.depends_on)" .-> PRE_PAY
    PRE_PAY -- "Blocked" --> ESC_GATE["Log Replan + RECOMMEND_ESCALATION (INR 0.00)"]
    PRE_PAY -- "Clear" --> T5["TASK-005: PayoutCalculatorExecutor<br/>(financials.calculate_payout -> Decimal ROUND_HALF_EVEN)"]
    T5 --> HITL["workflow_status = PENDING_HUMAN_DECISION<br/>(final_decision = None, approved_payout = None)"]
    HITL --> OFFICER["HumanDecisionAuditLog.apply_decision()<br/>(Allowlisted Officer IDs, Blocks AUTO/BOT, 0o600 JSONL)"]
```

> [!NOTE]
> **Critical Architectural Nuance (DAG Definition vs Runtime Execution):** Look carefully at `TASK-004` (`fraud_score`) and `TASK-005` (`payout_calculator`). Both [Planner.create_plan](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/planner.py#L90-L99) and [QwenPlannerAgent.create_plan](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/qwen_agents.py#L79-L80) specify `TASK-005` `depends_on=("TASK-002", "TASK-003")`, omitting `"TASK-004"`. In `ClaimPipelineRunner` ([runner.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/runner.py#L64-L82)), FIFO `deque` ordering still runs `TASK-004` before `TASK-005` because `TASK-002..004` are enqueued together after `TASK-001` finishes (`outputs.get("TASK-004")` is passed to `PayoutCalculatorExecutor.execute` at [runner.py:195](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/runner.py#L195)), whereas `AgentOrchestrator` enforces Stage 5 completion explicitly via `Future.result()` before Stage 6/7.

---

### 2.2 Planner Subsystems & DAG Validation

| Planner Component | Source Location | Inputs | Output & Constraints |
|---|---|---|---|
| **Deterministic `Planner`** | [planner.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/planner.py#L9-L117) | `claim_id: str` | Emits fixed 5-task `ExecutionPlan` (`TASK-001`..`TASK-005`) matching `ExecutorName` enum |
| **LLM `QwenPlannerAgent`** | [qwen_agents.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/qwen_agents.py#L59-L212) | `claim_id`, `available_files`, `missing_info_hint` | Calls `StructuredJsonClient.chat_json` against Draft 2020-12 `PLANNER_PLAN_SCHEMA`; requires `depends_on` to use exact `task_id` strings (`"TASK-001"`, `["TASK-002", "TASK-003"]`), verified against all 5 `ExecutorName` members and dependency subset invariants |
| **DAG Validator (`ExecutionPlan`)** | [models.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/models.py#L42-L103) | `claim_id`, `tasks: list[PlanTask]` | Enforces: non-empty `claim_id` & `tasks`, unique `task_id`s, no self-dependencies (`self.task_id in self.depends_on`), all `depends_on` IDs exist in `known_task_ids`, and acyclicity via Kahn's BFS algorithm (`_validate_acyclic_dependencies`: raises `ValueError("Circular task dependencies detected")` if `processed_count != len(tasks)`) |

---

### 2.3 The Five Specialized Executors (+ LLM Agent Overlays)

All five allowlisted executor identifiers live in `ExecutorName` ([models.py:7-12](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/models.py#L7-L12)). When `AgentOrchestrator` runs in `qwen_full_agent_pipeline` mode, the LLM agents act **alongside** (not unconditionally replacing) deterministic ingestion/financial code:

1. **`TASK-001` — `document_extraction`**
   - **Deterministic Core:** [DocumentExtractionExecutor](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/document_executor.py#L11-L187) delegates PDF packages to [ingest_claim_package](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py#L740-L1016). Validates 8 `REQUIRED_FIELDS` (`hospital_name`, `stay_days`, `room_rent_per_day`, `doctor_nursing`, `medicines`, `consumables`, `diagnosis_codes`, `procedure_codes`) and positive/non-negative numeric constraints. Missing mandatory documents (`claim_form`, `hospital_bill`, `discharge_summary`, `policy_schedule`) immediately fail `TASK-001` (`failure_reason="missing_documents"`) so dependent tasks skip cleanly.
   - **LLM Overlay (`qwen_full_agent_pipeline`):** [QwenDocumentExtractionAgent](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/qwen_agents.py#L214-L301) fences OCR text inside `<UNTRUSTED_DOCUMENT_TEXT>` tags (`MAX_CHARS_PER_DOCUMENT=3200`), validates `DOCUMENT_INTERPRETATION_SCHEMA`, and enforces numeric grounding (`int_str not in combined_text_nocomma` or guessing obscured scan values triggers `hallucinations_detected`). Importantly, [orchestrator.py:352](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py#L352) keeps `doc_out = dict(det_doc_out)` for downstream financial numbers while attaching `qwen_document_interpretation`.

2. **`TASK-002` — `policy_check`**
   - **Deterministic Core:** [PolicyCheckExecutor](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py#L37-L263) validates `POLICY_ID_RE = ^SUR-HLT-\d{4}-\d{3,6}$`, `policy_status` (`active`), coverage dates vs admission date, 30-day initial waiting period (kept distinct from 24-month PED waiting-period escalation), explicit non-payable/elective exclusions, room-rent limit, ICU daily limit/excess, deductible, disease sublimit, prior utilized sum insured (from `ClaimHistoryStore`), co-payment %, and consumables coverage.
   - **LLM Overlay (`qwen_full_agent_pipeline`):** [QwenPolicyCheckAgent](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/qwen_agents.py#L304-L410) parses raw policy schedule text against `POLICY_AGENT_SCHEMA`, runs deterministic `PolicyCheckExecutor`, flags contradictions (`conflicts_detected`), or detects numeric/co-pay hallucinations relative to deterministic policy output.

3. **`TASK-003` — `medical_code_check`**
   - **Deterministic Core:** [MedicalCodeCheckExecutor](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py#L265-L300) checks ICD-10 diagnoses against `VALID_ICD10_CODES` (`15` canonical codes in [financials.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py)) and procedures against `VALID_PROCEDURE_CODES` (`10` canonical codes), plus `diagnosis_mismatch` consistency issues.
   - **LLM Overlay:** [QwenMedicalCodeCheckAgent](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/qwen_agents.py#L412-L490) evaluates clinical codes + policy exclusions (`MEDICAL_AGENT_SCHEMA`) and runs deterministic validation alongside an `inconsistent_diagnosis` hallucination guard.

4. **`TASK-004` — `fraud_score`**
   - **Deterministic Core:** [FraudScoreExecutor](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py#L302-L398) assigns additive risk points capped at `1.0` (`duplicate_bill` `+0.35`, `duplicate_procedure_line_item` `+0.30`, `bill_total_mismatch` `+0.25`, `>=2.1x` clinical template benchmark `+0.45`, consumables `>30%` `+0.25`, round-5000 >= ₹1,00,000 `+0.20`, `overlapping_admission_duplicate_claim_attempt` `+0.65`) with a partial-OCR guard when `unreadable_amounts` is set. Risk buckets: `>= 0.55` `high`, `>= 0.25` `medium`, else `low`. **`confirmed_fraud` is ALWAYS `False`**.
   - **LLM Overlay:** [QwenFraudAssessmentAgent](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/qwen_agents.py#L492-L582) runs `FRAUD_AGENT_SCHEMA` and clamps `confirmed_fraud = False`. Notably, in [orchestrator.py:529-535](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py#L529-L535), if `ClaimHistoryStore.find_overlapping_claims(...)` returns overlaps, `det_fraud` overwrites `qwen_fraud`'s output.

5. **`TASK-005` — `payout_calculator`**
   - **Deterministic Only (All Modes — Never LLM):** [PayoutCalculatorExecutor](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py#L443-L723) cross-checks bill component arithmetic (`stay_days * room_rent + doctor + meds + cons`) against `printed_bill_total` (`±₹1.00`) and full itemized table sums (`>=8` items), invokes [calculate_payout](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py#L373-L525) using exact `Decimal` (`ROUND_HALF_EVEN`), holds `provisional_payout = 0.0` on any validation failure or escalation flag, keeps `workflow_status = "PENDING_HUMAN_DECISION"` and top-level `TASK-005["expected_payout"] = 0.0` (while publishing computed payable inside `provisional_payout` and `supporting_evidence.provisional_financials`).

---

### 2.4 Parallel Execution, Context Propagation & Replanning Semantics

- **Runner Concurrency vs Sequential Traversal:**
  - `ClaimPipelineRunner` ([runner.py:80-214](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/runner.py#L80-L214)) executes tasks **sequentially** in Kahn's BFS order (`deque`).
  - `AgentOrchestrator` ([orchestrator.py:538-550](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py#L538-L550)) runs Stage 5 (`TASK-002`, `TASK-003`, `TASK-004`) **concurrently** using `ThreadPoolExecutor(max_workers=3)`. Crucially, commit `c8ec0fd` wrapped each submission in `contextvars.copy_context().run(...)` so `RoutedLLMClient._scoped_privacy_var` propagates cleanly into worker threads instead of dropping to `default_privacy_context`.
- **Bounded Replanning (`max_replans = 2`):**
  - Triggered cleanly via [AgentOrchestrator._run_bounded_replan](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py#L768-L825) (`PLANNER_REPLAN_SCHEMA`).
  - **Implemented Reality:** Only Stage 1 (`TASK-001`) actually re-executes an executor when `action == "replan"`, `"document_extraction" in tasks_to_rerun`, `not missing_documents`, `mode == "qwen_full_agent_pipeline"`, and Ollama is reachable (`TASK-001-REPLAN-N`). Replanning calls at Stage 5 failure ([orchestrator.py:585](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py#L585)), Stage 6 pre-payout gate (`616`), and Stage 8 post-execution review (`709`) record auditable `replan_events` and escalate/halt without re-running downstream executors.

---

### 2.5 Mandatory Human-in-the-Loop Decision Authority

Implemented in [human_review.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/human_review.py):
- Every automated result returns `workflow_status = "PENDING_HUMAN_DECISION"`, `final_decision = None`, `approved_payout = None`, and one of five non-binding `RecommendedAction` strings (`RECOMMEND_APPROVAL`, `RECOMMEND_APPROVAL_WITH_DEDUCTIONS`, `RECOMMEND_REQUEST_DOCUMENTS`, `RECOMMEND_REJECTION`, `RECOMMEND_ESCALATION`).
- `HumanDecision.__post_init__` rejects any `officer_id` matching exact or prefix `-`/`_` forms of `("AUTO", "SYSTEM", "BOT", "LLM", "AI", "EXECUTOR", "PIPELINE", "AGENT")` with `PermissionError` (HTTP `403` in `web_demo.py`), and forbids positive payout on `REJECTED` or `ADDITIONAL_DOCUMENTS_REQUESTED`.
- `HumanDecisionAuditLog` verifies membership in `DEFAULT_AUTHORIZED_OFFICERS` (`OFFICER-101`, `OFFICER-102`, `OFFICER-SENIOR-01`, `CLAIMS-HEAD-01`, or caller-configured allowlist) and appends monotonic `sequence`-numbered records with `os.open(..., 0o600)` + `fsync` + `os.chmod(..., 0o600)`.

---

## 3. End-to-End Trace of Case Study `C-7781`

### 3.1 Input Claim Package & Case Specifications

- **Claim ID:** `C-7781` (`scenario = "room_rent_limit_exceeded"`, `split = "case_study"`) — [case_study_spec.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/case_studies/C-7781/case_study_spec.json), [C-7781_ground_truth.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/case_studies/C-7781/C-7781_ground_truth.json).
- **Patient / Hospital / Policy:** `PAT-7781` (`Rajeshwar Kulkarni`, 48/M), `Sahyadri Specialty Care Hospital` (Pune), Policy `SUR-HLT-2025-7781` (`Suraksha Arogya Kavach Gold`, `active` `2025-04-01`..`2026-03-31`), Sum Insured `₹5,00,000.00`, Room Limit `₹5,000.00/day`, Stay `4` days (`2026-01-12`..`2026-01-16`), Co-pay `10%`, Consumables Excluded, Diagnosis `J18.9` (`Community-Acquired Pneumonia`), Procedure `PROC-PULM-118`.

| File (`data/case_studies/C-7781/documents/`) | Bytes | Mode / Scan Profile | Observed Ingestion Result |
|---|---:|---|---|
| [C-7781_claim_form.pdf](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/case_studies/C-7781/documents/C-7781_claim_form.pdf) | `2,919` | `digital_pdf` / `digital_clean` (`pymupdf_digital_pdfplumber`) | `claim_form` (`conf=0.875`, `ocr_conf=1.0`) |
| [C-7781_discharge_summary.pdf](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/case_studies/C-7781/documents/C-7781_discharge_summary.pdf) | `3,018` | `digital_pdf` / `digital_clean` (`pymupdf_digital_pdfplumber`) | `discharge_summary` (`conf=1.0`, `ocr_conf=1.0`) |
| [C-7781_hospital_bill.pdf](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/case_studies/C-7781/documents/C-7781_hospital_bill.pdf) | `299,731` | `scanned_pdf` / `clean_scan` (220 DPI raster -> Tesseract `--psm 6`) | `hospital_bill` (`conf=1.0`, `ocr_conf=0.9271`) |
| [C-7781_policy_schedule.pdf](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/case_studies/C-7781/documents/C-7781_policy_schedule.pdf) | `2,618` | `digital_pdf` / `digital_clean` (`pymupdf_digital_pdfplumber`) | `policy_schedule` (`conf=1.0`, `ocr_conf=1.0`) |
| [C-7781_prescription_or_lab.pdf](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/case_studies/C-7781/documents/C-7781_prescription_or_lab.pdf) | `202,170` | `scanned_pdf` / `skewed_scan` (220 DPI raster -> Tesseract `--psm 6`) | `prescription_or_lab` (`conf=1.0`, `ocr_conf=0.9238`) |

---

### 3.2 Exact Code Execution Path & Live Observed Output (`C-7781`)

Verified directly by executing `uv run suraksha-claim-processor process --claim-id C-7781 --json`:

1. **CLI Entry & Claim Path Resolution:**
   - [cli.py:main](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/cli.py#L81-L106) parses `--claim-id C-7781`, resolves `data/case_studies/C-7781/documents` via [resolve_synthetic_claim_paths](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/web_demo.py#L90-L105), instantiates `ClaimPipelineRunner(audit_log_path=...)`, and invokes [process_claim_directory](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/runner.py#L56-L290). *(Note: Streamlit/Orchestrator flows call [AgentOrchestrator.process_claim](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py#L151-L243), which enforces `sensitive_local_only()` privacy first and delegates `deterministic_baseline` to `self.det_runner`.)*
2. **DAG Planning (`Planner.create_plan`):**
   - [planner.py:17-117](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/planner.py#L17-L117) builds an `ExecutionPlan` with 5 tasks (`TASK-001->[]`, `TASK-002->['TASK-001']`, `TASK-003->['TASK-001']`, `TASK-004->['TASK-001']`, `TASK-005->['TASK-002', 'TASK-003']`), validated by `ExecutionPlan._validate_acyclic_dependencies()` ([models.py:70-100](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/models.py#L70-L100)).
3. **Stage 1 — `TASK-001` (`DocumentExtractionExecutor.execute` -> `ingest_claim_package`):**
   - [extract_pdf_content](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py#L153-L299) checks `alnum_count >= 80`: the 3 digital PDFs (`claim_form`, `discharge_summary`, `policy_schedule`) extract via `pymupdf` + `pdfplumber` (`ocr_confidence=1.0`), while the 2 image PDFs (`hospital_bill`, `prescription_or_lab`) render at 220 DPI and run local Tesseract OCR (`_run_tesseract_on_open_pdf` -> `0.9271` & `0.9238`).
   - [classify_document](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py#L303-L343) assigns all 5 document types (`missing_documents=[]`, `duplicate_documents=[]`).
   - [extract_document_fields](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py#L488-L737) & [ingest_claim_package](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py#L740-L1016) parse `room_rent_per_day=8000.0`, `doctor_nursing=40000.0`, `medicines=25000.0`, `consumables=6000.0`, `printed_bill_total=103000.0`, `stay_days=4`, `consistency_issues=[]`.
4. **Independent Executors (`TASK-002`, `TASK-003`, `TASK-004`):**
   - **Policy (`TASK-002`, [PolicyCheckExecutor.execute](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py#L42-L263)):** `valid=True`, `policy_status="active"`, `sum_insured=500000.0`, `room_rent_limit=5000.0`, `co_payment_pct=10.0`, `consumables_covered=False`; notes room limit breach, 10% co-pay, and excluded consumables.
   - **Medical (`TASK-003`, [MedicalCodeCheckExecutor.execute](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py#L268-L300)):** `valid=True`, `J18.9` & `PROC-PULM-118` recognized (`unrecognized_codes=[]`).
   - **Fraud (`TASK-004`, [FraudScoreExecutor.execute](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py#L305-L398)):** `risk_score=0.0`, `fraud_risk_level="low"`, `indicators=[]`, `confirmed_fraud=False`.
5. **Payout Calculation (`TASK-005` — [PayoutCalculatorExecutor.execute](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py#L459-L723) -> [calculate_payout](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py#L373-L525)):**

| Financial Step (`Decimal`, `ROUND_HALF_EVEN`) | Formula / Code Expression | Result (INR) |
|---|---|---:|
| Room Rent Total (`d_days * d_room`) | `4 × ₹8,000.00` | `₹32,000.00` |
| Gross / Reconciled Bill (`d_reconciled`) | `₹32,000 + ₹40,000 + ₹25,000 + ₹6,000` | `₹1,03,000.00` |
| Room Rent Excess (`(d_room - d_limit) * d_days`) | `(₹8,000 - ₹5,000) × 4` | `-₹12,000.00` |
| Proportionate Deduction (`d_doc * ((d_room - d_limit) / d_room)`) | `₹40,000 × (3,000 / 8,000) = ₹40,000 × 0.375` | `-₹15,000.00` |
| Excluded Consumables (`consumables_covered=False`) | `d_cons` | `-₹6,000.00` |
| Deductible / ICU Excess / Sublimit / SI Cap | `0.00 / 0.00 / None / ₹5,00,000 cap OK` | `₹0.00` |
| **Eligible Amount (`eligible_amount_before_copay`)** | `₹1,03,000 - ₹12,000 - ₹15,000 - ₹6,000` | **`₹70,000.00`** |
| Co-Payment (`10%`) | `₹70,000 × 0.10` | `-₹7,000.00` |
| **Provisional Payable Amount (`provisional_payout`)** | `₹70,000 - ₹7,000` | **`₹63,000.00`** |

6. **HITL Boundary & Officer Sign-Off:**
   - Pipeline returns `workflow_status = "PENDING_HUMAN_DECISION"`, `final_decision = None`, `recommended_action = "RECOMMEND_APPROVAL_WITH_DEDUCTIONS"`, `provisional_payout = 63000.0`, `TASK-005["expected_payout"] = 0.0` (intentional pre-approval hold).
   - Passing `--officer-id OFFICER-101 --decision APPROVED_WITH_DEDUCTIONS` triggers [ClaimPipelineRunner.record_human_decision](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/runner.py#L291-L325) -> `HumanDecisionAuditLog.apply_decision()`, writing an immutable `0o600` JSONL audit entry and flipping `workflow_status = "APPROVED_WITH_DEDUCTIONS"` & `approved_payout = 63000.0`.

---

## 4. Groq `openai/gpt-oss-120b` 299-Claim Extraction Evaluation (`[EVALUATED — NOT INTEGRATED]`)

### 4.1 Evaluation Methodology

Implemented cleanly outside production executors in [groq_extraction_eval.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/groq_extraction_eval.py) and driven by [scripts/run_groq_extraction_eval.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/run_groq_extraction_eval.py):
- **Cohort Selection (`299 / 375` `validation` claims):** `select_validation_scanned_multipage_claims()` filters `validation` split rows in `claims_2500.csv` where any PDF is scanned (`scan_profile != "digital_clean"`) or `is_multipage_bill=True`. `held_out_test` (`375` claims) is strictly validated out (`FORBIDDEN_HOLDOUT_SPLIT = "held_out_test"`, raising `ValueError` if accessed).
- **Credentials, Quotas & Privacy:** Resolved keys from macOS Keychain (`suraksha.llm.groq`: `groq-key-001`, `002`, `004`, `005`, `006`, `007`, `008`; `groq-key-003` kept `disabled`), sequential 1-worker calls (`max_key_attempts=1`, bounded retries + backoff, 38–42s pacing respected against `groq:default`), `fallback_providers=()`, fail-closed privacy verified before `PrivacyRequestContext.synthetic_test_request(...)`.
- **Identical Input & Strict Schema:** Fences raw PyMuPDF/Tesseract text inside `<UNTRUSTED_DOCUMENT_TEXT>` (`EXTRACTION_SYSTEM_PROMPT`), enforces Draft 2020-12 `DOCUMENT_INTERPRETATION_SCHEMA` (`response_format=json_schema`, `strict=True`, `max_completion_tokens=4096`), and caches responses by `(model, schema_sha256, prompt_sha256, claim_id)` under `reports/groq_extraction_eval/cache/openai_gpt-oss-120b/` (`299` JSON files).
- **Pilot Selection Justification:** Prior 15-claim pilot ([groq_extraction_pilot_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_pilot_report.md)) eliminated `openai/gpt-oss-20b` (`12/15 = 80.0%` schema valid due to `3` `json_validate_failed` errors + `1` ungrounded hallucination) in favor of `openai/gpt-oss-120b` (`15/15 = 100.0%`).

---

### 4.2 Quantitative Results (`299` Validation Claims vs Deterministic Tesseract)

From [groq_extraction_299_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_299_report.md) and [validation_299_results.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_eval_299/validation_299_results.json):

| Metric | Deterministic Tesseract (`299`) | `openai/gpt-oss-120b` (`strict=True`, `299`) | Delta / Observation |
|---|---:|---:|---|
| Claims Completed / Schema Valid | `299 / 299` | **`299 / 299` (`100.0%`)** | Zero API/schema/truncation failures in final set |
| Document Classification Accuracy | `1.0000` | `1.0000` | Parity (`100%`) |
| Missing Document Detection Exact | `1.0000` | `1.0000` | Parity (`100%`) |
| Duplicate Document Accuracy | `1.0000` | `1.0000` | Parity (`100%`) |
| **Overall 14-Field Accuracy (`236` readable)** | **`0.9970`** | `0.9927` | `-0.0043` behind deterministic regex |
| **14-Field Whole-Claim Exact Match** | **`0.9576`** | `0.8983` | `-5.93 pp` (`24` vs `10` imperfect claims) |
| Missing/Null Slots on Readable Claims | `2` | `7` | Regex missed fewer readable fields |
| Invalid Value Slots on Readable Claims | `8` | `17` | Primarily `hospital_name` (`0.9492`) & `diagnosis_codes` (`0.9661`) |
| **Obscured / Missing-Bill Null Preservation (`59` slots)** | `12 / 59` (`0.2034`) | **`54 / 59` (`0.9153`)** | Massive gain (`+71.19 pp`), though `5` obscured fills occurred |
| **Ungrounded Hallucination Field Events** | `0` | `0` | Zero fabricated numbers ungrounded in OCR text |
| **Inconsistency Detection Accuracy** | **`0.9197`** | `0.7157` | `-20.40 pp` (LLM over-flagged minor OCR typos) |
| Mean / Median / p95 Latency (`ms`) | `—` (`~445 ms/pg` OCR only) | `3,691.29` / `3,402.65` / `6,482.52` | Cloud round-trip + MoE 120B reasoning latency |
| Tokens (Prompt / Completion / Total) | `0` | `932,106` / `382,607` / **`1,314,713`** | Average `~4,397` tokens per claim |
| Estimated Developer List Cost (`USD`) | `$0.000000` | **`$0.579246`** | Non-invoice list estimate (`$0.33/$0.71` per 1M) |

---

### 4.3 Limitations & Why Groq GPT-OSS-120B Is NOT Integrated Into Production

1. **Readable Accuracy & Exact Match Still Trail Deterministic Extraction (`0.8983` vs `0.9576`):**
   - `gpt-oss-120b` shortened official hospital names (`0.9492` vs `0.9915` — e.g., `"Aravalli City Care"` omitting `"Hospital"`, `"Hooghly Heritage Nursing"` omitting `"Home"`) and confused alphanumeric lookalikes in `diagnosis_codes` (`0.9661` vs `0.9788` — e.g., `"121.4"` vs `"I21.4"`, `"299.98X"` vs `"Z99.98X"`), whereas deterministic Tesseract won only `multi_diagnosis_multi_procedure` worse (`0.9762` vs `0.9881`).
2. **Residual Safety Defect — `5 / 59` Obscured-Field Fills (`obscured_fill_violations = 5`):**
   - Although far better at missing-bill abstention (`0.9153` vs `0.2034`), `120B` filled `doctor_nursing` (`CLM-0176`) and `consumables` (`CLM-1992`, `CLM-2061`, `CLM-2095`, `CLM-2231`) when the hospital bill subtotals were intentionally smudged (`obscured_amounts_scan`), risking erroneous payouts instead of mandatory escalation.
3. **Noisy Cross-Document Inconsistency Signals (`0.7157` vs `0.9197`):**
   - The LLM flagged benign OCR character glitches (`$82.201A` vs `S82.201A`) and formatting differences inside `inconsistencies[]`, which would trigger unnecessary holds if wired directly into downstream halts without deterministic reconciliation.
4. **Missing Extended-Policy Schema Coverage:**
   - `DOCUMENT_INTERPRETATION_SCHEMA` (`14` fields) does **not** extract extended-policy fields (`deductible`, `icu_limit_per_day`, `icu_days`, `icu_charge_per_day`, `disease_sublimit`, `co_payment_pct`) required by the `2,500`-claim benchmark's `financials.py` & `executors.py`.
5. **Cloud Cost, Latency, Quotas & Privacy Governance:**
   - At `$0.5792` / `~3.69s` mean (`6.48s` p95) for 299 claims across multi-key quota coordination, it adds latency and rate-limit exposure vs sub-second local deterministic parsing, and production PHI egress remains fail-closed pending IdP/RBAC/patient consent/BAA controls. *(Note: even in `qwen_full_agent_pipeline`, [orchestrator.py:352](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py#L352) keeps deterministic numbers rather than trusting LLM extractions directly.)*

---

## 5. Actual Technology Stack, APIs & Storage Layer

Verified directly against [pyproject.toml](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/pyproject.toml) and active `.venv` runtime introspection:

| Layer | Technology / Package (Exact Installed Version) | Concrete Role in Suraksha | Status |
|---|---|---|---|
| **Language & Runtime** | Python `3.13.18` (`>=3.13`, `arm64` macOS `27.2.1`), `uv` (`uv_build`) | Project runtime, dependency locking (`uv.lock`), package entrypoint `suraksha-claim-processor` | **Production** |
| **Document & PDF Processing** | `pymupdf` `2.2`, `pdfplumber` `0.11.11`, `pillow` `13.0.0`, `reportlab` `5.1.3` | Digital PDF text detection (`alnum>=80`), PDF table parsing, 220 DPI rasterization, deskew/preprocess, synthetic PDF rendering | **Production / Dataset** |
| **Local OCR Engines** | `pytesseract` `0.3.13` + system `tesseract 5.5.4`; optional `glm-ocr:latest` (`Ollama`) | Default fast scan OCR (`~445.51 ms/pg`, `0.9706` key recall) + optional selective VLM OCR (`GlmOcrAdapter`, ~44x slower) | **Production / Selective** |
| **Schema & Math Validation** | `jsonschema` `4.26.0` (`Draft202012Validator`), stdlib `decimal.Decimal` (`ROUND_HALF_EVEN`), `fractions.Fraction` | Enforces all 6 agent JSON schemas; exact INR deductions (`financials.py`) and independent reference checks (`phase3_oracle.py`) | **Production / Eval** |
| **Cloud & Local LLM APIs** | `google-genai` `3.8.0` (`gemini-3.8-flash` default), `groq` `1.7.0` (`openai/gpt-oss-120b` default), Local `Ollama` `/api/chat` (`qwen3:8b`, stdlib `urllib.request`) | Unified via `StructuredJsonClient` protocol (`llm/protocol.py`) and routed via `RoutedLLMClient`; **external `Keypool` strictly excluded (`0` imports)** | **Production / Routed** |
| **Web & Dashboard UI** | Stdlib `http.server.ThreadingHTTPServer` + HTML/CSS/JS ([web_demo.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/web_demo.py)); optional `streamlit` `1.68.0` ([streamlit_app.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/streamlit_app.py)) | Localhost `127.0.0.1` demo workbench (with upload traversal/extension/10MB limits & officer review API) + read-only/synthetic Streamlit workbench (`[dashboard]`) | **Production / Demo** |
| **ML Extras (`[ml]`)** | `lightgbm` `4.7.0`, `scikit-learn` `1.10.0`, `numpy` `2.5.5`, `pandas` `3.1.2`, `scipy` `1.18.1`, `mlx-lm>=0.20.0` | Installed in `[ml]` extra for readiness baseline tests; **zero trained ML weights or fine-tuned models deployed** | **Evaluated / Proposed** |
| **Database & Persistence** | **Zero SQL / NoSQL / Vector DB.** File-backed JSON/JSONL/CSV + macOS Keychain (`/usr/bin/security -q -i`) + in-memory `ClaimHistoryStore` (`history.py`) | All datasets/manifests (`data/`), extraction cache (`reports/groq_extraction_eval/cache/`), `0o600` audit/call/routing logs, `0o600` credential metadata (`~/.config/suraksha-claim-processor/llm_credentials.json`), and Keychain secrets | **Production (File/Keychain)** |

---

## 6. Installation, Configuration & Safe Demo Workflow

### 6.1 Environment Setup

```bash
cd "/Users/vinit/Vinit/ITM/Agent AI Foundations/Major Project/suraksha-claim-processor"

# Verify prerequisites
python3 --version        # Python >= 3.13
tesseract --version      # Requires tesseract + eng traineddata

# Core install (CLI, deterministic pipeline, stdlib HTTP workbench)
uv sync

# Or install with Streamlit dashboard and/or Cloud LLM SDKs:
uv sync --extra dashboard --extra cloud
# Or full environment (including [ml]):
uv sync --all-extras
```

*(Note from [api_provider_onboarding_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/api_provider_onboarding_report.md): running plain `uv run ...` without `--extra` or `--no-sync` re-syncs `.venv` to core deps only, removing optional extras unless `--extra cloud` / `--extra dashboard` / `--all-extras` or `--no-sync` is passed.)*

### 6.2 Safe Credential & Model Configuration (Never Expose Secrets)

- **macOS Keychain Onboarding (`APIKeyManager` + `MacOSKeychainSecretStore`):**
  ```bash
  # Interactive secure registration (prompts provider + hidden getpass key only; auto-assigns gemini-key-NNN / groq-key-NNN)
  uv run --extra cloud python scripts/register_provider_keys.py

  # Inspect non-secret metadata & Keychain resolution status (safe — never prints raw keys)
  uv run --extra cloud python scripts/register_provider_keys.py --action list
  uv run --extra cloud python scripts/register_provider_keys.py --action verify

  # Disable a faulty key (e.g., groq-key-003 HTTP 401)
  uv run --extra cloud python scripts/register_provider_keys.py --action disable --provider groq --alias groq-key-003
  ```
  Secrets travel into Keychain strictly via `/usr/bin/security -q -i` stdin pipes (never shell args/argv), and metadata sits outside Git at `~/.config/suraksha-claim-processor/llm_credentials.json` (`0o600`).
- **Environment Variable Reference Fallback (`EnvironmentSecretStore`):** Supports `env://VAR_NAME` references in metadata without hardcoding plaintext secrets.
- **Local Ollama Guardrails:** Keep Ollama idle (`ollama ps` empty) during deterministic demos. Before loading `qwen3:8b`, `fallback.py` requires `>= 5.00 GB` available RAM and enforces `MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50`. Never run `glm-ocr:latest` concurrently with `qwen3:8b` on 16 GB RAM.

### 6.3 Safe End-to-End Demo & Verification Workflow

All commands below execute **locally on synthetic data** with zero cloud API spend:

```bash
# 1. List featured synthetic demo scenarios
uv run suraksha-claim-processor scenarios

# 2. Run C-7781 deterministic Planner-Executor walkthrough (writes audit log to /tmp if testing signoff)
uv run suraksha-claim-processor process --claim-id C-7781 --audit-log /tmp/demo_audit.jsonl

# 3. Demonstrate automated actor block + authorized human officer approval
uv run suraksha-claim-processor process --claim-id C-7781 --officer-id OFFICER-101 --decision APPROVED_WITH_DEDUCTIONS --reason "Verified deductions" --audit-log /tmp/demo_audit.jsonl

# 4. Run escalated missing-bill claim CLM-0218 (RECOMMEND_REQUEST_DOCUMENTS, INR 0.00)
uv run python scripts/process_claim.py --claim-id CLM-0218

# 5. Reproduce ReAct vs Planner-Executor cost comparison (assignment assumptions vs measured Phase 3)
uv run suraksha-claim-processor cost --days 30

# 6. Start interactive web UI (Open http://127.0.0.1:8765 in Brave Browser ONLY — never Chrome/Chromium)
uv run suraksha-claim-processor serve --port 8765
# Or launch optional Streamlit dashboard in Brave Browser:
uv run --extra dashboard streamlit run scripts/streamlit_app.py

# 7. Run all 4 dataset & reference validators
uv run --all-extras python scripts/validate_dataset.py
uv run --all-extras python scripts/validate_expanded_dataset.py
uv run --all-extras python scripts/validate_real_dataset.py
uv run --all-extras python scripts/validate_real_indian_audit.py

# 8. Run all 23 offline unit/integration test modules (excludes 3 live Ollama suites)
uv run --all-extras python -m unittest \
  tests/test_acceptance_scenarios.py tests/test_credential_manager.py \
  tests/test_expanded_dataset.py tests/test_extended_rules_and_history.py \
  tests/test_financials_cost_and_security.py tests/test_glm_ocr_mocked.py \
  tests/test_groq_extraction_eval.py tests/test_groq_live_pipeline.py \
  tests/test_metrics_consistency.py tests/test_milestone4a_safety.py \
  tests/test_models.py tests/test_phase3_semantic_eval.py \
  tests/test_pipeline_and_dataset.py tests/test_planner.py \
  tests/test_provider_adapters.py tests/test_provider_protocol.py \
  tests/test_provider_routing.py tests/test_qwen_pipeline_mocked.py \
  tests/test_real_dataset.py tests/test_real_indian_audit.py \
  tests/test_register_provider_keys.py tests/test_streamlit_dashboard.py \
  tests/test_web_demo_and_cli.py -v
```

---

## 7. Audited Discrepancies & Resolutions Between Source Code, Docs & Reports

Inspecting the actual codebase alongside `README.md`, `docs/*.md`, and `reports/*.md` identified **10 structural/statistical points** — items 1–4 and 9 were **remediated in code/docs/dashboard**, while items 5–8 and 10 remain intentional architectural design choices worth explaining cleanly in an examination:

1. **[RESOLVED] Stale `250`-Claim / `15`-Test Baseline vs Current `2,500`-Claim Repository (`23` Offline Suites):**
   - `README.md`, `docs/EVALUATION.md`, `docs/TESTING.md`, and [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md) now accurately document **`26` total test files** (`23` offline = `199` tests + `3` live Ollama), `2,500` synthetic claims (`15,985` PDFs), `1,000` US CMS claims (`data/real/`), `17` Indian regulatory files (`data/real_indian/`), `ClaimHistoryStore` (`history.py`), extended policy rules, and `299`-claim Groq eval (`summary_metrics.json`), while legacy `FINAL_PROJECT_DELIVERY.md` / `final_*_report.md` carry explicit Point-in-Time Snapshot Notices.

2. **[RESOLVED] Stale "Cloud APIs Unverified / Env Keys Absent" Claims:**
   - Updated `README.md` and `docs/LIMITATIONS.md` to document native Keychain onboarding (`suraksha.llm.gemini`, `suraksha.llm.groq`), `42`-check provider testing ([live_provider_test_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/live_provider_test_report.md)), `CLM-0073` live Groq run, `299`-claim Groq extraction eval, and interactive Stage-1 Streamlit live Groq integration ([groq_service.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/groq_service.py)), alongside verified live Gemini `gemini-3.8-flash` quota exhaustion (`503`/`429 limit=0`).

3. **[DIAGRAM FIXED / CODE INTENTIONAL] `EXEC4 -.-> EXEC5` vs `TASK-005.depends_on`:**
   - Updated [docs/ARCHITECTURE.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/ARCHITECTURE.md) and [build_dag_svg](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/dashboard_data.py) to draw a dashed synchronization edge from `TASK-004` (`FraudScoreExecutor`) to `TASK-005`.
   - In code, [planner.py:99](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/planner.py#L99), [qwen_agents.py:80](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/qwen_agents.py#L80), and [PLANNER_EXECUTOR.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/PLANNER_EXECUTOR.md) preserve `TASK-005.depends_on = ("TASK-002", "TASK-003")`; both runtime drivers still complete `TASK-004` first (`deque` FIFO order in `runner.py`; Stage 5 `.result()` barrier in `orchestrator.py`).

4. **[RESOLVED] Removed Invalid CLI `--no-open` Flag from `docs/HANDOFF.md`:**
   - Removed the obsolete `--no-open` flag from [HANDOFF.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/docs/HANDOFF.md) so CLI instructions match [cli.py:74-77](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/cli.py#L74-L77) (`--host`, `--port`, `--audit-log`).

5. **Dynamic DAG Execution vs Hardcoded Stage Flow & Replanning Scope in `AgentOrchestrator`:**
   - While `AgentOrchestrator` validates `QwenPlannerAgent.create_plan()` as a DAG, it executes Stages 4–8 procedurally (`TASK-001` -> `ThreadPoolExecutor(3)` for `002/003/004` -> Stage 6 gate -> `TASK-005`) rather than walking `plan.tasks` dynamically like `ClaimPipelineRunner`.
   - Furthermore, bounded replanning only re-runs `TASK-001` in `qwen_full_agent_pipeline`; Stages 5, 6, and 8 invoke `_run_bounded_replan()` strictly for diagnostic audit logging before returning/escalating.

6. **`AgentOrchestrator` Reads `ClaimHistoryStore` Without Recording Processed Claims:**
   - [runner.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/runner.py) reads **and writes** to `history_store` on claim execution and human sign-off.
   - **Reality:** `AgentOrchestrator` reads `history_store` in LLM Stage 5 (`_run_policy`, `_run_fraud`) and passes it into `self.det_runner`, yet LLM/`groq`/`hybrid` stages and `AgentOrchestrator.record_human_decision()` never call `history_store.record_claim(...)`.

7. **`qwen_full_agent_pipeline` & `groq`/`hybrid` Modes Keep Downstream Adjudication Deterministic:**
   - `qwen_full_agent_pipeline` assigns `doc_out = dict(det_doc_out)` for Stage 5 & Payout math, `det_payout` computes all rupees deterministically, and Stage-1 live Groq (`groq` / `hybrid` via `groq_service.py`) likewise feeds deterministic `TASK-002..005` while keeping `openai/gpt-oss-120b` disabled as a blanket offline batch replacement.

8. **Mac Memory Ceiling Dual Constants (`6.50 GB` Production vs `7.00 GB` Phase 3 Runner):**
   - Production router guard [fallback.py:26](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/fallback.py#L26) enforces `MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50`, whereas Phase 3 evaluation runner [run_phase3_semantic_eval.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/run_phase3_semantic_eval.py) preserves `MAC_MAX_OLLAMA_TOTAL_RSS_GB = 7.00` (used for supervised single-claim Track B-full batches).

9. **[RESOLVED] Dashboard Overview Synchronized (`2,500` Expanded + `299` Groq Eval + `1,000` US CMS / `17` Indian Ref):**
   - [dashboard_data.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/dashboard_data.py) and [streamlit_app.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/streamlit_app.py) now read `executor_evaluation.json` (`94.72%` E2E across `2,500` claims), `summary_metrics.json` (`299`-claim Groq `validation` benchmark), `real_dataset_manifest.json`, and `real_indian_dataset_manifest.json` directly alongside the `10`-claim lightweight stdlib `web_demo.py` workbench.

10. **`TASK-005["expected_payout"]` Scalar Legacy Alias (`0.0`) vs Top-Level `provisional_payout`:**
    - Inside `outputs["TASK-005"]` ([executors.py:718-722](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py#L718-L722)), `expected_payout` is explicitly overwritten to `0.0` pending human sign-off, while `provisional_payout` and `supporting_evidence["provisional_financials"]["expected_payout"]` equal `63000.0` (for `C-7781`) — a subtle field distinction to keep clear when reading raw JSON traces. *(Also note `financials.py:517` populates `eligible_amount_before_copay` from `d_raw_eligible` before deductible/sublimit/SI caps.)*

---

## 8. Thirty (30) High-Probability MCA Viva Questions & Technical Answers

### Group A — Architecture, Planner–Executor Pattern & DAG Design

**Q1. Why did Suraksha choose the Planner–Executor pattern over a ReAct agent loop?**
**Answer:** Under the assignment's workload model (`cost_analysis.py`), a ReAct loop invokes a large model ~`14` times per claim (`₹17.15/claim`), mixing reasoning with financial tool calls (`3.5%` incorrect payout target). Planner–Executor restricts frontier reasoning to `1` upfront structured planning call (`+12%` bounded replan probability) producing a 5-task DAG, followed by isolated deterministic executors (`₹2.254/claim`, **`86.86%` cost savings** under project assumptions) so payout arithmetic never depends on LLM token prediction.

**Q2. What exact checks does `ExecutionPlan` perform before allowing execution? How would a cyclic plan fail?**
**Answer:** In `models.py` (`ExecutionPlan.__post_init__`), it validates non-empty `claim_id`/`tasks`, unique `task_id`s, valid `ExecutorName` enums, absence of self-dependencies (`PlanTask.__post_init__`), existence of every referenced dependency in `known_task_ids`, and **acyclicity via Kahn's topological sort** (`_validate_acyclic_dependencies`). Any cycle causes `processed_count < len(self.tasks)` and raises `ValueError("Circular task dependencies detected")` before any executor runs; `AgentOrchestrator` catches this and returns `PENDING_HUMAN_DECISION` with `recommended_action="RECOMMEND_ESCALATION"` and `provisional_payout=0.0`.

**Q3. Follow-up: What bug occurred in live Groq testing on `CLM-0005` regarding DAG dependencies, and how did you fix it?**
**Answer:** `QwenPlannerAgent.create_plan` initially allowed `qwen3`/`gpt-oss-120b` to emit executor names like `"document_extraction"` inside `depends_on` instead of task IDs (`"TASK-001"`), causing `ExecutionPlan` to raise `Unknown dependency: document_extraction`. Updating the system prompt in `qwen_agents.py` (`lines 72-83`) to mandate exact `TASK-001`..`TASK-005` IDs and `task_id` references in `depends_on` resolved the failure (`CLM-0005` passed end-to-end at exact GT `₹80,400.00`).

**Q4. Follow-up: Look at `planner.py:99` — why does `TASK-005` (`payout_calculator`) list `depends_on=("TASK-002", "TASK-003")` and omit `"TASK-004"` (`fraud_score`), even though `PayoutCalculatorExecutor` consumes `fraud_result`?**
**Answer:** That is an inherited baseline DAG simplification (`docs/PLANNER_EXECUTOR.md` documents it explicitly, whereas `docs/ARCHITECTURE.md`'s Mermaid diagram depicts the logical Stage 5 barrier including `TASK-004`). Neither runtime runner breaks because `ClaimPipelineRunner` pops `deque` tasks FIFO after `TASK-001` (completing `002`, `003`, `004` before `005` arrives), and `AgentOrchestrator` explicitly awaits `f_pol`, `f_med`, `f_frd` in Stage 5 before invoking Stage 6/7. Still, an external parallel DAG scheduler reading only `depends_on` *could* launch `TASK-005` before `TASK-004` finished — a strong architectural follow-up point!

**Q5. How do `ClaimPipelineRunner` and `AgentOrchestrator` differ operationally?**
**Answer:** `ClaimPipelineRunner` (`runner.py`) is deterministic-only, traverses `plan.tasks` dynamically via Kahn's BFS `deque` sequentially, and calls `history_store.record_claim(...)` on both claim processing and human decision recording. `AgentOrchestrator` (`orchestrator.py`) adds fail-closed cloud privacy gating, supports `deterministic_baseline`, `qwen_planner_deterministic_executors`, `qwen_full_agent_pipeline`, plus interactive Stage-1 `groq` / `hybrid` modes (`groq_service.py`), executes Stage 5 in parallel via `ThreadPoolExecutor(max_workers=3)` with `contextvars.copy_context().run`, runs bounded `_run_bounded_replan` (max `2`), and attaches model/routing telemetry.

**Q6. Explain bounded replanning in `orchestrator.py`: what actually re-executes vs only logs?**
**Answer:** `max_replans` defaults to `2` (`PLANNER_REPLAN_SCHEMA`). Only Stage 1 (`TASK-001`, `document_extraction`) actually re-runs an executor inside the `while not doc_ok` loop — and **only** when `action == "replan"`, `"document_extraction" in tasks_to_rerun`, no documents are missing, `mode == "qwen_full_agent_pipeline"`, and Ollama isn't down. Replanning calls at Stage 5 technical failure, Stage 6 pre-payout gate, or Stage 8 post-exec review generate diagnostic `replan_events` and escalate/halt cleanly without infinite loops.

---

### Group B — Deterministic Financials, `C-7781` & Human Decision Authority

**Q7. Why must payout calculation NEVER be performed by an LLM, and how is `C-7781` computed?**
**Answer:** Regulated currency arithmetic requires exact rounding and audit reproducibility. In `financials.py`, `calculate_payout()` converts all figures to `Decimal` quantized with `ROUND_HALF_EVEN` (and verified in tests against `fractions.Fraction`). On `C-7781`: Gross `₹1,03,000` (`4×₹8,000` room + `₹40,000` doctor/nursing + `₹25,000` meds + `₹6,000` consumables) incurs `₹12,000` room excess (`4×(8,000−5,000)`), `₹15,000` proportionate deduction (`40,000×(3,000/8,000)`), and `₹6,000` excluded consumables -> `₹70,000` eligible -> `10%` co-pay (`-₹7,000`) -> **`₹63,000.00`** provisional payout.

**Q8. Follow-up: What is the difference between `provisional_payout` (`₹63,000.00`) and `task_outputs["TASK-005"]["expected_payout"]` (`0.0`) on `C-7781`?**
**Answer:** By deliberate design (`executors.py:721-722`), automated execution computes `provisional_payout = 63000.0` (and `supporting_evidence["provisional_financials"]["expected_payout"] = 63000.0`), while pinning `approved_payout = None`, `final_decision = None`, and top-level `TASK-005["expected_payout"] = 0.0` until an allowlisted human claims officer records approval via `HumanDecisionAuditLog.apply_decision()`.

**Q9. How does Suraksha enforce Human-in-the-Loop (HITL) authority technically, not just by prompt instructions?**
**Answer:** Three layers enforce it deterministically: (1) Neither `ClaimPipelineRunner` nor `AgentOrchestrator` ever sets `workflow_status` to `APPROVED` or `REJECTED` (always `PENDING_HUMAN_DECISION`); (2) `FraudScoreExecutor` and `QwenFraudAssessmentAgent` hardcode `confirmed_fraud = False` even when `fraud_risk_level == "high"`; (3) `HumanDecision.__post_init__` raises `PermissionError` on automated actor prefixes (`AUTO`, `SYSTEM`, `BOT`, `LLM`, `AI`, `EXECUTOR`, `PIPELINE`, `AGENT` with exact/`-`/`_` matching, HTTP `403` in `web_demo.py`), and `HumanDecisionAuditLog` checks `authorized_officers` before writing `0o600` append-only JSONL records.

**Q10. How did you fix the `100%` co-payment bug and `expanded_extended_policy_gap` fraud `F1 = 0.0` in the 2,500-claim audit?**
**Answer:** First, `ingestion.py` previously used `r"(\d{1,2}(?:\.\d+)?)\s*%"`, which truncated `"100%"` to `"00%"` (`0.0%`), breaking all `45` `zero_payable_claim` cases; replacing it with `parse_percentage()` raised `zero_payable_claim` payout match from `4.44%` to `100.0%`. Second, the `0.0` extended-policy fraud F1 resulted from `24` false negatives (no `ClaimHistoryStore` cross-claim memory for `duplicate_claim_attempt`) plus `17` false positives (`12` calibrated `insufficient_sum_insured` bills hitting `>=2.1x` outliers + `5` OCR artifacts firing high-consumables ratio on partial scans). Wiring `ClaimHistoryStore`, guarding `FraudScoreExecutor` against `unreadable_amounts`, and recalibrating templates raised extended-policy fraud F1 from `0.0000` to **`0.8750`** (overall E2E `84.04%` -> **`94.72%`**).

**Q11. Why does `AgentOrchestrator` NOT call `history_store.record_claim()` automatically after LLM processing, and what is the risk?**
**Answer:** Verified in `orchestrator.py`: `AgentOrchestrator` reads `history_store` in `_run_policy` and `_run_fraud` (and passes it to `self.det_runner` in baseline mode), but LLM stages and `AgentOrchestrator.record_human_decision()` never invoke `history_store.record_claim()`. Thus, sequential duplicate-claim detection (`duplicate_claim_attempt`) works in `ClaimPipelineRunner` and `deterministic_baseline`, whereas a standalone LLM batch would not populate `ClaimHistoryStore` automatically unless the caller records claims explicitly.

---

### Group C — Document Ingestion, OCR, Groq Evaluation & Phase 3 Semantics

**Q12. How does Suraksha avoid paying OCR/LLM cost on born-digital PDFs?**
**Answer:** `extract_pdf_content` (`ingestion.py:164-200`) opens the PDF with `PyMuPDF`, extracts embedded text across pages, and checks `alnum_count >= 80`. When `>= 80` (like `C-7781`'s `claim_form`, `discharge_summary`, `policy_schedule`), it routes through zero-OCR `pymupdf` + `pdfplumber` tables (`ocr_confidence = 1.0`, `0 ms` OCR latency); only image-based scans (`hospital_bill`, `prescription_or_lab`) are rasterized at 220 DPI for Tesseract `--psm 6` or `GLM-OCR`.

**Q13. Why is Tesseract `5.5.4` the production default instead of `GLM-OCR` or Groq `openai/gpt-oss-120b`?**
**Answer:** Against `GLM-OCR` (`189` scanned pages in `reports/glm_ocr/ocr_metrics.json`), Tesseract is **~44× faster** (`~445.51 ms/page` vs `~19,614.61 ms/page`) with higher key-token recall (`0.9706` vs `0.9037`) and zero concurrent 16 GB RAM contention against `qwen3:8b`. Against Groq `openai/gpt-oss-120b` (`299` validation claims), Tesseract still beats LLM extraction on readable 14-field accuracy (`0.9970` vs `0.9927`), whole-claim exact match (`0.9576` vs `0.8983`), inconsistency accuracy (`0.9197` vs `0.7157`), covers extended-policy fields, runs offline at `$0`, and avoids `3.69s` cloud latency — though `120B` strongly outperforms regex on obscured-bill null preservation (`0.9153` vs `0.2034`).

**Q14. What subtle failure mode did the Two-Claim Experiment (`CLM-0073`) expose in Tesseract table OCR, and why didn't it change the `₹49,300` payout?**
**Answer:** On `CLM-0073_hospital_bill.pdf`, Tesseract dropped all 8 itemized table columns (`line_items_count=None`, `line_items_sum=None`, `CER=0.5764`) and misread `"Total Claimed Amount"` as `"Amourits"` on the claim form. It didn't hurt `CLM-0073` because the hospital bill footer subtotals survived intact (`₹21,000 + ₹32,400 + ₹17,100 + ₹5,500 = ₹76,000`) and `PayoutCalculatorExecutor` skips line-item sum comparison when `line_items_sum is None` — exposing a real future vulnerability if an itemized scan had an inflated footer!

**Q15. Follow-up: In the 299-claim Groq evaluation, why did `openai/gpt-oss-120b` get `91.53%` null preservation yet still fail production integration?**
**Answer:** Two reasons stand out in forensic logs (`reports/groq_extraction_299_report.md`): (1) it filled **`5` obscured monetary slots** (`doctor_nursing` on `CLM-0176` and `consumables` on `CLM-1992/2061/2095/2231`) rather than keeping `null`, which in adjudication would risk paying unverified amounts; and (2) on readable claims (`236`), it dropped exact match to `89.83%` due to dropping `"Hospital"`/`"Home"` from `hospital_name` (`0.9492`) and misreading `"I21.4"` as `"121.4"` (`0.9661`), plus noisy `inconsistencies[]` (`0.7157`).

**Q16. Why did the Groq `openai/gpt-oss-120b` schema test (`strict=True`) strip `maxItems`/`minimum` before sending schemas, and how is full Draft 2020-12 still enforced?**
**Answer:** Groq's strict `json_schema` subset rejects validation keywords like `maxItems`, `minItems`, `minLength`, `minimum`, and `maximum`. `prepare_groq_json_schema()` (`llm/providers/schema_adapter.py`) strips unsupported wire keywords for the API call, records them in telemetry (`stripped_schema_keywords`), and then `parse_and_validate_json()` validates the returned JSON locally against the **unmodified** Draft 2020-12 schema via `jsonschema.Draft202012Validator`.

**Q17. What caused the first live `CLM-0073` Groq run to fail at Stage 4, and how does GPT-OSS internal reasoning affect token budgets?**
**Answer:** On `openai/gpt-oss-120b`, hidden reasoning (chain-of-thought) tokens count toward `max_completion_tokens`. Under the original flat `1024` ceiling, `qwen_document_extraction` ran out of tokens before finishing `inconsistencies`/`uncertainties` (Groq `HTTP 400 json_validate_failed`). Fixing `GroqConfig` (`DEFAULT_GROQ_AGENT_MAX_COMPLETION_TOKENS`: `4096` doc extraction, `2048` planner/policy, `1536` medical/fraud, `1024` replan) and adding `_is_truncated_finish_reason` (`"length"`/`"MAX_TOKENS"`) pre-parse rejection enabled `CLM-0073` to pass `5/5` calls cleanly (`₹49,300.00`).

**Q18. Why is Counterfactual Track C's `96.43%` E2E / `100.0%` payout exact match in Phase 3 explicitly NOT proof of real-world generalization?**
**Answer:** Both `ground_truth_calculations.json` (used to grade the 40 synthetic structured Phase 3 claims) and `phase3_validator.py` (`Track C`) invoke the exact same independent oracle (`evaluate_case_oracle` in `phase3_oracle.py`), and `Track C` retained Track B's existing OCR extraction on the 16 PDF cases. Thus `Track C` proves internal rule/authority consistency against synthetic specs and safe crash rescue (`2/56`), **not** independent clinical or real-hospital-bill accuracy.

**Q19. Why were `1,000` US CMS Medicare claims (`data/real/`) and `17` Indian artifacts (`data/real_indian/`) not used to train extraction/fraud models?**
**Answer:** Strictly verified in `data/real/README.md` & `reports/training_readiness_audit_report.md`: US CMS 2008 BSA PUF records have zero supporting PDFs, zero IRDAI/Indian cashless policy fields, 2-digit ICD-9-CM procedures instead of ICD-10, and quintile USD payments rather than itemized INR bills (`NOT EVALUABLE`). Indian open-web investigation found that IIB/IRDAI claim-level microdata (`F15A-C`) are either access-restricted (`HTTP 403/404`) or lack 5-PDF itemized bills (`449` CIO Ombudsman narratives are textual dispute prose). Suraksha refused to fabricate/relabel real claims.

---

### Group D — Privacy, Credentials, Multi-Provider Routing & System Safety

**Q20. How does Suraksha prevent accidental leakage of sensitive claim data to Gemini or Groq, even across multithreaded Stage 5 workers?**
**Answer:** Two independent boundaries enforce fail-closed local-only execution: (1) `CloudPrivacyPolicy` defaults to `local_only=True, cloud_routing_enabled=False`; (2) `AgentOrchestrator` defaults to `PrivacyRequestContext.sensitive_local_only()` and wraps calls with `RoutedLLMClient.scoped_privacy_context(...)`. Even if a `GeminiJsonAdapter` is passed directly, `AgentOrchestrator` aborts pre-ingestion (`CLOUD_PRIVACY_BLOCKED`). Crucially, Stage 5 parallel `ThreadPoolExecutor` workers invoke `contextvars.copy_context().run(...)` (`c8ec0fd`) so Python thread pools never drop `_scoped_privacy_var` back to a permissive context.

**Q21. Follow-up: What is the critical limitation of `PrivacyRequestContext.authorized_sensitive_cloud()` that prevents immediate production deployment?**
**Answer:** As explicitly disclosed in `privacy.py:71-75` and `docs/LIMITATIONS.md:7`, `authorized_by` and `reason` are **caller-asserted application strings** (even though `_NON_HUMAN_TOKENS` blocks `"AUTO"`/`"BOT"`/`"LLM"`), **not** cryptographically verified OIDC/IdP identities, enterprise RBAC, KMS encryption, or verifiable patient consent records.

**Q22. Why was external `Keypool` explicitly excluded, and how are API keys stored and resolved natively?**
**Answer:** Earlier audits showed Keypool had CLI/DB schema skew and lacked thread-safe lease reservation (`docs/DECISIONS.md` DEC-005). Suraksha uses zero external credential DBs (`0` Keypool imports): non-secret metadata (`credential_id`, alias, `quota_domain`, `keychain://...`) lives at `0o600` outside Git, while raw API keys live in macOS Keychain via `MacOSKeychainSecretStore`, written through `/usr/bin/security -q -i` stdin pipes (never CLI argv so `ps` cannot spy secrets) and scrubbed from errors/telemetry via `redact_text()`.

**Q23. What is `AMBIGUOUS_OUTCOME`, and why does `RoutedLLMClient` STOP instead of failing over on HTTP `500`, `502`, `503`, `504`, or `ReadTimeout`?**
**Answer:** Neither Gemini `generateContent` nor Groq `/v1/chat/completions` offers server-side `Idempotency-Key` request deduplication. When a `ReadTimeout` or `HTTP 500/502/503/504` occurs without pre-dispatch rejection proof (`ConnectTimeout` or `x-rejected-before-processing: true`), the remote server may have already started or billed execution. Blindly rotating keys or failing over risks duplicate execution, double billing, and false key quarantine (`allow_ambiguous_failover=False` -> `FallbackAction.STOP`).

**Q24. Explain how `CredentialReservationManager` prevents concurrent threads (like Stage 5) from colliding on the same API key, and how `QuotaDomainTracker` stops futile rotation.**
**Answer:** `CredentialReservationManager.reserve()` acquires locks only to atomically select an eligible key (lowest `in_flight` count, priority order) and increment `in_flight`, then releases the lock before network I/O and frees the lease cleanly in `finally` — explaining how live `CLM-0073` Stage 5 automatically spread Policy/Medical/Fraud across `groq-key-001`, `002`, and `004`. Meanwhile, `QuotaDomainTracker` operates independently at the shared project/org quota layer (`gemini:default` or `groq:default`): if `gemini-key-002` returns `QUOTA_EXHAUSTED`, marking `gemini:default` immediately blocks sibling keys `003..010` without burning futile calls.

**Q25. How did `routed_client.py` preserve original provider errors alongside subsequent reservation errors?**
**Answer:** Previously, if a provider call failed (e.g. quota/rate error) and the next failover key lookup hit a `CredentialReservationError`, `last_error_msg` could be overwritten. `RoutedLLMClient` (`routed_client.py:571-574`) now separates `provider_error_type` / `provider_error_message` from `reservation_error_type` / `reservation_error_message` and preserves the original `provider_error_msg` in `error_message`.

---

### Group E — Hardware Safety, Storage, Testing & ML Readiness

**Q26. How does Suraksha protect a 16 GB MacBook Air M5 from swap thrashing / OOM when running local `qwen3:8b` (`Q4_K_M`) and `glm-ocr:latest`?**
**Answer:** Three defenses operate together (`llm/fallback.py`): (1) `evaluate_local_ollama_memory()` requires `>= 5.00 GB` available RAM *before* loading Qwen (`>= 1.25 GB` runtime, `<= 10.00 GB` swap used, `>= 15%` free memory, VM pressure `< 4`, `>= 10.00 GB` free disk, and deduplicated Ollama PID-tree RSS `<= 6.50 GB` in production — temporarily `7.00 GB` in `run_phase3_semantic_eval.py`); (2) telemetry errors (missing `memory_pressure` line or unidentified `/api/ps` runner PID) fail closed; (3) `AgentOrchestrator` calls `unload_ollama_model()` (`keep_alive: 0`) so `glm-ocr` and `qwen3:8b` never sit resident together.

**Q27. Does Suraksha use PostgreSQL, SQLite, or a vector database anywhere?**
**Answer:** **No.** Suraksha uses zero SQL, NoSQL, or vector databases. Persistent records are deterministic files (`JSON` / `JSONL` / `CSV` manifests, `0o600` append-only audit logs, content-addressed `reports/groq_extraction_eval/cache/` files), macOS Keychain stores secrets, and `ClaimHistoryStore` maintains thread-safe `RLock`-protected in-memory dictionaries (`_claims_by_id`, `_claims_by_patient`, `_claims_by_policy`) re-seeded/replayed deterministically per evaluation batch.

**Q28. Look at the ML readiness audit: why did Document Classification score `1.0000` even with titles stripped, and what ML task SHOULD be trained first?**
**Answer:** Even after stripping document headings in `training_readiness_audit_report.md`, `MultinomialNB` and rule matchers reached `1.0000` on `validation` (`1,857` PDFs) because structural boilerplate field names (`"ROHINI ID"`, `"Sum Insured"`, `"Hospital Course"`) cleanly separate all 5 classes — making deep vision classification (`LayoutLMv3`) unjustified on synthetic data. The highest-leverage next ML task is **Information Extraction & OCR Repair (`Qwen3-4B` QLoRA via `mlx-lm` on `development` -> `validation`)** targeting comma-glitched INR amounts, wrapped multi-page tables, and `0%` obscured-amount hallucinations, followed by **Class-Weighted LightGBM** on tabular + `ClaimHistoryStore` features for fraud risk (`<1 ms`, SHAP-explainable).

**Q29. How do you guarantee there is zero train/validation/test data leakage across your `2,500`-claim benchmark and your `299`-claim Groq eval?**
**Answer:** Deterministic splitting (`70% development = 1,750` / `15% validation = 375` / `15% held_out_test = 375`) enforces `0` overlapping `claim_id`, `patient_id`, `policy_id`, `patient_group_id`, AND `0` overlapping canonical PDF SHA-256 hashes across splits (`validate_expanded_dataset.py`), keeping all `41` scenarios stratified cleanly. Additionally, `groq_extraction_eval.py` hard-blocks `held_out_test` (`FORBIDDEN_HOLDOUT_SPLIT`) at argument validation and manifest loading so zero prompt engineering or threshold tuning ever touches test claims.

**Q30. Suppose you upload a file named `../../etc/passwd.pdf` or a `.exe` to the local web workbench (`web_demo.py`). What exact controls trigger?**
**Answer:** `SurakshaDemoService` (`web_demo.py`) validates `claim_id` via strict alphanumeric/hyphen/underscore regex, rejects `/`, `\`, `..`, and null bytes in uploaded filenames, restricts extensions to `{.pdf, .png, .jpg, .jpeg, .tif, .tiff, .txt}`, caps payload size (`10` files, `10 MB` raw / `16 MB` request body), verifies resolved write paths satisfy `.is_relative_to(temp_dir)`, runs only loopback `127.0.0.1`, and cleans temporary upload directories in `finally`.
