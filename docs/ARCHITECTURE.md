# System Architecture — Suraksha Health Insurance Claim Processor

Suraksha Health Insurance uses a **Planner–Executor multi-agent architecture** backed by deterministic financial arithmetic and mandatory human claims-officer final authority (`PENDING_HUMAN_DECISION`).

## 1. High-Level Architecture Diagram

```mermaid
flowchart TD
    UI["Local Web Workbench / CLI (web_demo.py, cli.py)"] --> SEC["Input & Upload Validation (claim_id regex, extension allowlist, size limit)"]
    SEC --> ORCH["Orchestrator / ClaimPipelineRunner (runner.py, orchestrator.py)"]
    ORCH --> PRIV["Orchestrator Privacy Gate (sensitive_local_only default)"]
    PRIV --> PLAN["Planner (Deterministic or QwenPlannerAgent)"]
    PLAN --> DAG["ExecutionPlan DAG Validator (cycle & dependency check)"]
    DAG --> EXEC1["TASK-001: DocumentExtractionExecutor (PyMuPDF + pdfplumber + Tesseract/GLM-OCR)"]
    EXEC1 --> EXEC2["TASK-002: PolicyCheckExecutor"]
    EXEC1 --> EXEC3["TASK-003: MedicalCodeCheckExecutor"]
    EXEC1 --> EXEC4["TASK-004: FraudScoreExecutor"]
    EXEC2 --> EXEC5["TASK-005: PayoutCalculatorExecutor (Decimal arithmetic in financials.py)"]
    EXEC3 --> EXEC5
    EXEC4 --> EXEC5
    EXEC5 --> HITL["PENDING_HUMAN_DECISION (final_decision = None)"]
    HITL --> OFFICER["Authorized Human Claims Officer (HumanDecisionAuditLog 0o600)"]
    ORCH -. LLM Routing (privacy-authorized or local-only) .-> ROUTER["RoutedLLMClient (Gemini / Groq / Ollama 6.50 GB Guard)"]
```

## 2. Core Component Responsibilities

| Component | Module | Responsibility | Authority Boundary |
|---|---|---|---|
| **Planner** | [planner.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/planner.py), [models.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/models.py) | Generates validated 5-task DAG with dependencies; rejects cycles or unknown executors | Cannot issue claim outcomes |
| **Document Extraction** | [ingestion.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py), [document_executor.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/document_executor.py) | Extracts text, tables, OCR scans, INR/date fields, missing docs, duplicates, discrepancies | Never invents missing/unreadable values |
| **Policy Check** | [executors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py) | Validates active dates, ID format, room limit, co-pay, consumables, PED flags | Surfaces policy flags & escalation reasons |
| **Medical Code Check** | [executors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py) | Verifies ICD-10 diagnosis codes, procedure codes, cross-document clinical consistency | Flags unknown/conflicting codes cleanly |
| **Fraud Risk Assessment** | [executors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py) | Scores risk indicators (duplicates, outliers, high consumables ratio, bill mismatches) | `confirmed_fraud = False` always; never rejects |
| **Payout Calculator** | [financials.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/financials.py), [executors.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/executors.py) | Computes deterministic INR deductions, sum-insured caps, co-pay, and provisional payout | Holds payout at `0.0` until officer sign-off |
| **Human Decision Audit Log** | [human_review.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/human_review.py) | Enforces allowlisted officer IDs, blocks automated actors, logs immutable decisions (`0o600`) | Exclusive final adjudication authority |
| **Native LLM Routing Stack** | [routed_client.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/routed_client.py) | Privacy-gated multi-key Gemini, Groq, and local Ollama (`6.50 GB` ceiling) routing | Stops failover on ambiguous timeouts & HTTP 5xx |
| **Cost & Telemetry Engine** | [cost_analysis.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/cost_analysis.py) | Computes exact Decimal ReAct vs Planner–Executor savings & separates local token stats | Uses explicit assignment vs measured separation |
