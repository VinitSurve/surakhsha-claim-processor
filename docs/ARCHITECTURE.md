# System Architecture — Suraksha Health Insurance Claim Processor

Suraksha Health Insurance uses a **Planner–Executor multi-agent architecture** paired with deterministic `Decimal` financial arithmetic, native multi-provider LLM routing (`Zero Keypool`), fail-closed privacy controls, and mandatory human claims-officer final decision authority (`PENDING_HUMAN_DECISION`).

## 1. High-Level Architecture Diagram

```mermaid
flowchart TD
    UI["CLI / Loopback Web Workbench (127.0.0.1) / Optional Streamlit UI"] --> SEC["Input & Upload Validation (claim_id regex, traversal/10MB caps)"]
    SEC --> ORCH["Orchestrator / ClaimPipelineRunner (runner.py, orchestrator.py)"]
    ORCH --> PRIV["Fail-Closed Privacy Gate (sensitive_local_only default)"]
    PRIV --> PLAN["Planner (Deterministic Planner or QwenPlannerAgent)"]
    PLAN --> DAG["ExecutionPlan DAG Validator (Kahn BFS cycle & dependency check)"]
    DAG --> EXEC1["TASK-001: DocumentExtractionExecutor (PyMuPDF + pdfplumber + Tesseract/GLM-OCR [+ Groq Stage 1])"]
    EXEC1 --> EXEC2["TASK-002: PolicyCheckExecutor (+ ClaimHistoryStore prior SI read)"]
    EXEC1 --> EXEC3["TASK-003: MedicalCodeCheckExecutor"]
    EXEC1 --> EXEC4["TASK-004: FraudScoreExecutor (+ ClaimHistoryStore overlap read; confirmed_fraud=False)"]
    EXEC2 --> EXEC5["TASK-005: PayoutCalculatorExecutor (Decimal arithmetic in financials.py)"]
    EXEC3 --> EXEC5
    EXEC4 -. Awaited in Stage 5 / FIFO before Stage 6-7 (omitted from TASK-005.depends_on) .-> EXEC5
    EXEC5 --> HITL["PENDING_HUMAN_DECISION (final_decision = None; TASK-005.expected_payout = 0.0)"]
    HITL --> OFFICER["Authorized Human Claims Officer (HumanDecisionAuditLog 0o600)"]
    ORCH -. Privacy-authorized or local-only .-> ROUTER["RoutedLLMClient (Gemini / Groq / Ollama 6.50 GB Guard)"]
```

## 2. Core Component Responsibilities & Actual Code Boundaries

| Component | Module | Verified Responsibility | Actual Scope / Boundary |
|---|---|---|---|
| **Planner & DAG Models** | [planner.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/planner.py), [models.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/models.py) | Emits 5-task DAG; `ExecutionPlan` rejects cycles/self-deps/unknown deps via Kahn BFS | `TASK-005.depends_on = ("TASK-002", "TASK-003")` (`TASK-004` synchronized by runtime) |
| **Document Extraction** | [ingestion.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py), [document_executor.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/document_executor.py), [groq_service.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/groq_service.py) | Extracts digital text/tables (`alnum>=80`) & 220 DPI Tesseract/GLM-OCR; optional Stage-1 Groq (`groq`/`hybrid`) | Never invents unreadable/missing fields; `groq` escalates on API/schema fail, `hybrid` records fallback |
| **Policy Check** | [executors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py) | Validates ID regex, active dates, 30-day initial waiting period, PED flags, explicit exclusions, room/ICU/disease limits, deductible, co-pay, consumables, prior SI | Surfaces policy flags & holds (`missing_policy_information` escalates safely) |
| **Medical Code Check** | [executors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py) | Validates `15` ICD-10 diagnosis codes, `10` procedure codes, and cross-document diagnosis mismatches | Deterministic catalog validation only |
| **Fraud Risk Assessment** | [executors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py) | Deterministic additive risk heuristic (`[0.0, 1.0]`: duplicates, outliers, consumables `>30%`, overlaps) | **Not an ML probability**; `confirmed_fraud = False` always |
| **Cross-Claim Ledger** | [history.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/history.py) | Thread-safe (`RLock`) in-memory YTD sum-insured & overlapping stay store (`0` SQL/NoSQL DB) | `ClaimPipelineRunner` reads & writes `record_claim()`; `AgentOrchestrator` reads in Stage 5 (`det_runner` writes in baseline) |
| **Payout Calculator** | [financials.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py), [executors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py) | Exact `Decimal` (`ROUND_HALF_EVEN`) cascading deductions and `provisional_payout` | Never LLM-computed; holds `TASK-005.expected_payout = 0.0` until officer sign-off |
| **Human Decision Audit Log** | [human_review.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/human_review.py) | Verifies officer allowlist, blocks automated actor prefixes (`PermissionError`), writes `0o600` JSONL | Exclusive final adjudication authority (identity strings caller-asserted) |
| **Native LLM Routing Stack** | [routed_client.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/routed_client.py) | Privacy-gated multi-key Gemini, Groq (`groq_service`), & local Ollama (`6.50 GB` Mac RSS guard) | Stops failover immediately on `AMBIGUOUS_OUTCOME` (`HTTP 500/502/503/504`, timeouts) |
| **Orchestration & UI** | [orchestrator.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py), [dashboard_data.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/dashboard_data.py) | Supports `deterministic_baseline`, `groq`, `hybrid`, `qwen_planner_deterministic_executors`, `qwen_full_agent_pipeline`; bounded replans (`max_replans=2`) | Only Stage-1 (`qwen_full`) re-executes in `_run_bounded_replan`; Stages 5/6/8 log audit events |
