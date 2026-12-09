# Planner–Executor Pattern & DAG Semantics

## 1. Why Planner–Executor Replaces ReAct

In a naive ReAct loop, a large frontier model reasons step-by-step across tool observations (`14` large-model calls/claim under assignment assumptions), causing high token consumption, latency, and variance when computing payouts. Suraksha separates concerns:

1. **Planning (`Planner` / `QwenPlannerAgent`):** Inspects claim metadata once (`1` large call, plus an estimated `12%` bounded replan trigger) and outputs a structured JSON execution plan matching Draft 2020-12 schemas.
2. **DAG Validation (`ExecutionPlan` in [models.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/models.py)):** Validates unique `task_id` values, allowlisted `ExecutorName` values, existent `depends_on` references, and **acyclicity via Kahn's topological sort**. Invalid or cyclic plans raise `ValueError` cleanly and trigger safe escalation instead of executing.
3. **Specialized Executors (`TASK-001`..`TASK-005`):**
   - `TASK-001` (`document_extraction`, root node) -> produces structured fields and anomaly lists.
   - `TASK-002` (`policy_check`, depends on `TASK-001`) -> validates policy dates, sum insured, room rent limits, co-pay, exclusions.
   - `TASK-003` (`medical_code_check`, depends on `TASK-001`) -> validates ICD-10 diagnosis & procedure codes and clinical mismatches.
   - `TASK-004` (`fraud_score`, depends on `TASK-001`) -> computes non-conclusive risk indicators (`confirmed_fraud = False` always).
   - `TASK-005` (`payout_calculator`, depends on `TASK-002`, `TASK-003`) -> calculates exact deterministic INR payout using `Decimal` arithmetic.

## 2. Bounded Replanning & Pre-Payout Safety

- When `TASK-001` finds missing mandatory documents (`claim_form`, `hospital_bill`, `discharge_summary`, `policy_schedule`), dependent tasks `TASK-002`..`TASK-005` are safely skipped so incomplete claims never reach payout math.
- In `AgentOrchestrator` ([orchestrator.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py)), replanning is strictly capped by `max_replans` (default `2`), avoids re-running unrelated completed tasks, and prevents infinite loops.
- Every LLM-generated claim stage preserves `workflow_status="PENDING_HUMAN_DECISION"` and routes through deterministic pre-payout arithmetic checks before surfacing `provisional_payout`.
