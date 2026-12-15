# Planner–Executor Pattern & DAG Semantics

## 1. Why Planner–Executor Replaces ReAct

In a naive ReAct loop, a large frontier model reasons step-by-step across tool observations (`14` large-model calls/claim under hypothetical assignment assumptions), causing high token spend (`₹17.15/claim`), tail latency, and non-deterministic payout variance. Suraksha separates concerns:

1. **Planning (`Planner` / `QwenPlannerAgent`):** Inspects claim metadata once (`1` large call, plus an assumed `12%` replan probability in cost modeling) and emits a structured 5-task JSON execution plan matching Draft 2020-12 schemas. (`QwenPlannerAgent.create_plan` explicitly mandates exact `TASK-001`..`TASK-005` IDs inside `depends_on`, never executor names.)
2. **DAG Validation (`ExecutionPlan` in [models.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/models.py)):** Enforces non-empty claim/task IDs, unique `task_id` values, allowlisted `ExecutorName` enum values, zero self-dependencies, existent `depends_on` references, and **acyclicity via Kahn's topological sort** (`_validate_acyclic_dependencies()`). Invalid or cyclic plans raise `ValueError` and escalate safely without launching executors.
3. **Specialized Executors (`TASK-001`..`TASK-005`):**
   - `TASK-001` (`document_extraction`, `depends_on = ()`) -> ingests PDFs/scans (plus optional Stage-1 Groq structured interpretation in `groq`/`hybrid` modes) and validates 8 mandatory fields & mandatory documents.
   - `TASK-002` (`policy_check`, `depends_on = ("TASK-001",)`) -> validates policy window, active status, 30-day initial waiting period, explicit exclusions, room/ICU/disease caps, deductible, prior SI utilization, co-pay, and consumables.
   - `TASK-003` (`medical_code_check`, `depends_on = ("TASK-001",)`) -> validates ICD-10 diagnosis & procedure codes and cross-document consistency.
   - `TASK-004` (`fraud_score`, `depends_on = ("TASK-001",)`) -> computes deterministic heuristic risk signals (`confirmed_fraud = False` always).
   - `TASK-005` (`payout_calculator`, `depends_on = ("TASK-002", "TASK-003")`) -> calculates exact `Decimal` (`ROUND_HALF_EVEN`) rupee deductions and `provisional_payout` while pinning `TASK-005.expected_payout = 0.0`.
   - *Runtime Synchronization Note:* Although `TASK-005.depends_on` omits `"TASK-004"` in [planner.py:99](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/planner.py#L99) and [qwen_agents.py:80](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/qwen_agents.py#L80), both `ClaimPipelineRunner` (FIFO `deque` Kahn traversal) and `AgentOrchestrator` (`ThreadPoolExecutor(3)` Stage-5 `.result()` barrier with `contextvars.copy_context().run`) ensure `TASK-004` finishes before Stage 6/7.

## 2. Bounded Replanning & Pre-Payout Safety

- **Missing Mandatory Documents:** When `TASK-001` detects absent mandatory PDFs (`claim_form`, `hospital_bill`, `discharge_summary`, `policy_schedule`), dependent tasks `TASK-002`..`TASK-005` are skipped (`RECOMMEND_REQUEST_DOCUMENTS`, `provisional_payout = 0.0`).
- **Actual Replanning Scope (`AgentOrchestrator._run_bounded_replan`):** Strictly bounded by `max_replans` (default `2`). Only Stage 1 (`TASK-001` in `qwen_full_agent_pipeline` when `not missing_documents` and Ollama is reachable) actually re-executes an executor (`TASK-001-REPLAN-N`); calls at Stages 5, 6, and 8 append audit `replan_events` and escalate/halt without infinite loops. Interactive `groq` / `hybrid` mode uses deterministic `Planner` with no LLM replanning loop.
- **Human Sign-Off Enforcement:** All runs return `workflow_status = "PENDING_HUMAN_DECISION"`, `final_decision = None`, and `approved_payout = None`.
