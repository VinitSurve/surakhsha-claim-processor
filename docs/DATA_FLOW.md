# End-to-End Execution & Data Flow

## 1. Execution Flow Diagram

```mermaid
sequenceDiagram
    participant User as Claimant / Examiner
    participant UI as CLI or Local Web Demo
    participant Runner as Orchestrator / ClaimPipelineRunner
    participant Ingest as Ingestion & OCR (TASK-001)
    participant Parallel as Executors (TASK-002..004)
    participant Payout as PayoutCalculatorExecutor (TASK-005)
    participant Log as HumanDecisionAuditLog

    User->>UI: Submit synthetic claim ID or PDFs
    UI->>Runner: Validate claim_id / sanitized uploads -> start DAG
    Runner->>Ingest: Extract digital text + Tesseract/GLM-OCR
    alt Missing mandatory documents
        Ingest-->>Runner: status="failed", missing_documents=[...]
        Runner-->>UI: Skips TASK-002..005, emits PENDING_HUMAN_DECISION (RECOMMEND_REQUEST_DOCUMENTS)
    else All mandatory documents present
        Ingest-->>Runner: Structured claim fields + consistency_issues
        Runner->>Parallel: Run TASK-002 Policy, TASK-003 Medical, TASK-004 Fraud
        Parallel-->>Payout: Verified policy + clinical + fraud signals
        Payout-->>Runner: Deterministic Decimal payout + deduction explanations + evidence
        Runner-->>UI: workflow_status="PENDING_HUMAN_DECISION", final_decision=None
        User->>UI: Authorized Officer records HumanDecision
        UI->>Log: Verify officer allowlist -> append immutable JSONL record (0o600)
    end
```

## 2. Data Privacy & Memory Safeguards Along the Path

1. **No silent cloud egress:** `AgentOrchestrator` enforces `PrivacyRequestContext.sensitive_local_only()` unless overridden with explicit synthetic/authorized metadata under an enabled `CloudPrivacyPolicy`.
2. **Sequential OCR/LLM memory protection:** On 16 GB unified-memory Macs, `AgentOrchestrator` unloads resident `qwen3:8b` before invoking `glm-ocr:latest` when using `glm_ocr`, and `RoutedLLMClient` checks `MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50` before every local Ollama call.
3. **Traceability & non-fabrication:** Extracted fields carry per-document filenames, OCR mode (`digital_pdf` vs `scanned_pdf`), page confidence, and consistency issues; missing or obscured financial tokens remain `None` and force human escalation (`provisional_payout = 0.0`).
