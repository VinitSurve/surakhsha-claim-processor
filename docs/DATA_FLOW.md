# End-to-End Execution & Data Flow

## 1. Execution Flow Diagram

```mermaid
sequenceDiagram
    participant User as Claimant / Examiner
    participant UI as CLI / HTTP Demo / Streamlit UI
    participant Runner as Orchestrator / ClaimPipelineRunner
    participant Ingest as Ingestion, OCR & Optional Groq Stage 1 (TASK-001)
    participant Parallel as Deterministic / Parallel Executors (TASK-002..004)
    participant Payout as PayoutCalculatorExecutor (TASK-005)
    participant Log as HumanDecisionAuditLog (0o600)

    User->>UI: Select synthetic claim ID or submit sanitized uploads
    UI->>Runner: Validate claim_id & fail-closed Privacy Gate -> validate Kahn DAG
    Runner->>Ingest: Digital text/tables (alnum>=80) or 220 DPI Tesseract/GLM-OCR (+ Groq in groq/hybrid)
    alt Missing mandatory docs or unrecovered Groq strict-mode failure
        Ingest-->>Runner: status="failed" -> skip TASK-002..005
        Runner-->>UI: PENDING_HUMAN_DECISION (RECOMMEND_REQUEST_DOCUMENTS or RECOMMEND_ESCALATION, INR 0.00)
    else Stage 1 valid (+ explicit hybrid fallback if triggered)
        Ingest-->>Runner: Consolidated claim fields + consistency_issues
        Runner->>Parallel: Run Policy, Medical & Fraud (FIFO Kahn deque or ThreadPoolExecutor(3)+copy_context)
        Parallel-->>Payout: Pre-payout gate check -> Decimal deductions + provisional_payout
        Payout-->>Runner: workflow_status="PENDING_HUMAN_DECISION", TASK-005.expected_payout=0.0
        User->>UI: Authorized Officer records HumanDecision
        UI->>Log: Block AUTO/BOT/LLM -> append immutable 0o600 JSONL record
    end
```

## 2. Data Privacy, Cross-Claim Ledger & Memory Safeguards

1. **Fail-Closed Cloud Privacy:** `AgentOrchestrator` defaults to `PrivacyRequestContext.sensitive_local_only()` and scopes `RoutedLLMClient` via `ContextVar` (`copy_context().run` across Stage-5 worker threads). `groq` / `hybrid` runs require explicit synthetic/authorized context and block if unavailable (`CLOUD_PRIVACY_BLOCKED`).
2. **Groq vs Deterministic Fallback (`groq` / `hybrid`):** In `groq` mode, any Groq API, Draft 2020-12 schema, truncation, or numeric grounding failure aborts Stage 1 cleanly without silent fallback. In `hybrid` mode, deterministic OCR fallback runs **explicitly and visibly** (`fallback_used=True`, `fallback_reason`, per-field `field_provenance`). Stages 2–5 (`Policy`, `Medical`, `Fraud`, `Payout`) remain 100% deterministic.
3. **`ClaimHistoryStore` State Scope:** `ClaimPipelineRunner` both queries prior claims/YTD utilization AND calls `history_store.record_claim(...)`. `AgentOrchestrator` reads `history_store` in Stage 5 (and forwards it to `det_runner`), but LLM/`groq`/`hybrid` orchestration and `AgentOrchestrator.record_human_decision()` do not write back automatically into `ClaimHistoryStore`.
4. **Sequential OCR/LLM Memory Protection:** On 16 GB unified-memory Macs, `AgentOrchestrator` unloads resident `qwen3:8b` before `glm-ocr:latest`, and `RoutedLLMClient` checks `MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50` before every local Ollama call.
5. **Strict Dataset Isolation:** Synthetic claims (`2,500` expanded / `250` primary / `C-7781`), US CMS structured records (`1,000` in `data/real/`), and Indian regulatory/FHIR/Ombudsman reference artifacts (`17` files in `data/real_indian/`) remain cleanly separated with zero file/ID overlap.
