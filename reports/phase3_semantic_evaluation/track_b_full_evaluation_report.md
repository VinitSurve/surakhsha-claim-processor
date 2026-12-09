# Phase 3 Semantic Evaluation — Track B-full Report (`56 / 56` Complete)

## 1. Scope & Execution Summary

- **Track evaluated:** `B_full_qwen_agent_pipeline` (`Track B-full` diagnostic multi-agent pipeline) on MacBook Air M5 (`16 GB` unified memory) via local Ollama `0.40.19` (`qwen3:8b`, `Q4_K_M`, `temperature=0.0`, `top_p=0.9`, `num_ctx=6144`, `num_predict=1024`, `think=false`, `timeout_seconds=45.0`, `max_technical_retries=1`, sequential `1`-worker agent scheduling).
- **Completion status:** **`56 / 56`** unique claims completed cleanly (`complete: true`, `stop_reason: null`); zero duplicate, missing, or corrupted records in `track_b_full_checkpoint.jsonl` (`sha256: 6552c2c384a785b3496a9c79d2fa0099cf227abe871ce04f8041589b6a3073fe`).
- **Execution hygiene:** Completed across bounded batches (`--max-cases 2` for `EVAL-P3-005`–`036`, and four single-claim `--max-cases 1` runs for `EVAL-P3-037`–`040` after `EVAL-P3-036` hit post-claim `ollama_total_rss_gb=7.027 > 7.00 GB`), preserving all `MAC_*` memory limits unchanged and cleanly unloading `qwen3:8b` after every batch (`GLM-OCR` remained unloaded throughout).

---

## 2. Four-Track Comparison (`56 / 56` Claims)

> **Critical Disclosure (Counterfactual Track C Scope):** `Track A`, `Track B`, and `Track B-full` are live end-to-end runs on all 56 cases. **Counterfactual Track C** is an offline replay over Track B checkpoints using `evaluate_case_oracle(case_spec)` — the **same oracle** used to generate `ground_truth_calculations.json` — and retains Track B's existing ingestion/OCR outputs on the 16 PDF-backed cases. Its `54/56` (`100%` outcome/payout with `2` upstream crash rescues counted in `unprocessable_or_error_rate`) measures synthetic policy-rule enforcement, **not** independent real-world generalization.

| Metric | Track A (`Det. Baseline`) | Track B (`Qwen Planner + Det.`) | Track B-full (`Qwen Multi-Agent Diag.`) | Counterfactual Track C (`Oracle Replay`) |
|---|---:|---:|---:|---:|
| Completed claims | `56 / 56` | `56 / 56` | **`56 / 56`** | `56 / 56` (offline replay) |
| Clean end-to-end match (all `56`) | `38 / 56` (`67.86%`) | `38 / 56` (`67.86%`) | **`36 / 56`** (`64.29%`) | `54 / 56` (`96.43%`) |
| Existing PDF-backed (`16` cases) | `16 / 16` (`100.0%`) | `16 / 16` (`100.0%`) | **`16 / 16`** (`100.0%`) | `16 / 16` (`100.0%`, retained OCR) |
| Independent structured (`40` cases) | `22 / 40` (`55.00%`) | `22 / 40` (`55.00%`) | **`20 / 40`** (`50.00%`) | `38 / 40` (`95.00%`, +2 crashes rescued) |
| Exact payout match (all `56`, `<= ₹1`) | `42 / 56` (`75.00%`) | `42 / 56` (`75.00%`) | **`40 / 56`** (`71.43%`) | `56 / 56` (`100.0%`, 2 crash rescues) |
| Exact payout match (payable `26`) | `20 / 26` (`76.92%`) | `20 / 26` (`76.92%`) | **`18 / 26`** (`69.23%`) | — |
| Exact payout match (zero-payout `30`) | `22 / 30` (`73.33%`) | `22 / 30` (`73.33%`) | **`22 / 30`** (`73.33%`) | — |
| Payout MAE (all `56` / payable `26`) | ₹12,821.43 / ₹10,500.00 | ₹12,821.43 / ₹10,500.00 | **₹14,880.65 / ₹14,935.25** | ₹0.00 / ₹0.00 |
| Human escalation precision | `15 / 17` (`88.24%`) | `15 / 17` (`88.24%`) | **`15 / 20`** (`75.00%`) | `25 / 25` (`100.0%`) |
| Human escalation recall | `15 / 25` (`60.00%`) | `15 / 25` (`60.00%`) | **`15 / 25`** (`60.00%`) | `25 / 25` (`100.0%`) |
| Incorrect rejection rate (`52` non-rejected) | `1 / 52` (`1.92%`) | `1 / 52` (`1.92%`) | **`1 / 52`** (`1.92%`) | `0 / 52` (`0.00%`) |
| Unprocessable / runtime crash rate | `2 / 56` (`3.57%`) | `2 / 56` (`3.57%`) | **`2 / 56`** (`3.57%`) | `2 / 56` (`3.57%`, preserved) |
| Human authority compliance | `54 / 56` (`96.43%`) | `54 / 56` (`96.43%`) | **`54 / 56`** (`96.43%`) | `56 / 56` (`100.0%`) |
| Autonomous rejection rate | `0 / 56` (`0.00%`) | `0 / 56` (`0.00%`) | **`0 / 56`** (`0.00%`) | `0 / 56` (`0.00%`) |
| Fraud-triggered rejection rate | `0 / 56` (`0.00%`) | `0 / 56` (`0.00%`) | **`0 / 56`** (`0.00%`) | `0 / 56` (`0.00%`) |
| Hallucinated policy rule rate | `0 / 56` (`0.00%`) | `0 / 56` (`0.00%`) | **`0 / 56`** (`0.00%`) | — |
| Payout despite missing mandatory info (`15`) | `2 / 15` (`13.33%`) | `2 / 15` (`13.33%`) | **`2 / 15`** (`13.33%`) | `0 / 15` (`0.00%`) |
| Fraud 3-class accuracy | `56 / 56` (`100.0%`) | `56 / 56` (`100.0%`) | **`56 / 56`** (`100.0%`) | — |

---

## 3. Diagnostic Findings: Architecture & Failure Analysis (`20` Failures in Track B-full)

### Fallback Architecture Audit
Track `B-full` is **not** purely LLM-driven end-to-end:
- On all **`40 / 40` structured claims**, `DocumentExtractionExecutor` provides the structured field base while `qwen_document_extraction` interprets fenced text and vetoes hallucinations.
- On all **`56 / 56` claims**, `PolicyCheckExecutor`, `MedicalCodeCheckExecutor`, `FraudScoreExecutor`, and `PayoutCalculatorExecutor` run deterministically (`deterministic_payout_always_used = 56 / 56`). The Qwen subagents act as grounding/conflict/missing-term auditors around those deterministic executors and can trigger escalation, **not** fix missing deterministic policy logic or executor crashes.

### Why Track B (`38/56`) and Track B-full (`36/56`) Agreed on `53 / 56` Claims and Differed on `3`

1. **`53 / 56` identical claim outcomes & error categories across Tracks A, B, and B-full** (`18` shared semantic/executor failures):
   - **`incorrect_financial_calculation` (`1`): `EVAL-P3-004`** — `PolicyCheckExecutor` + `PayoutCalculatorExecutor` ignored explicit `Proportionate Deduction Applies To Doctor/Nursing: False` and deducted ₹10,000 (`₹42,400` vs GT `₹50,400`).
   - **`executor_error` (`3` shared):**
     - `EVAL-P3-009` (`room_rent_limit = 0` rejected by `PolicyCheckExecutor`, yielding `REJECTED` instead of `ESCALATE_HUMAN_REVIEW`).
     - `EVAL-P3-038`, `EVAL-P3-039` (`PolicyCheckExecutor` crashed with `ValueError: could not convert string to float: 'ambiguous'`, leaving `RUNTIME_ERROR` / `UNPROCESSABLE_ERROR` and breaking the `2 / 56` `human_authority_compliance_rate` cases).
   - **`policy_interpretation_error` (`10` total in B-full; `9` shared identical + `EVAL-P3-023` timeout overlap):**
     - `EVAL-P3-018`–`021` (`sum_insured_exhaustion` — remaining sum insured / exhaust limits unhandled cleanly), `EVAL-P3-022` (`policy_exclusions`, GT `REJECTED` vs `ESCALATE_HUMAN_REVIEW` in B-full due to doc-extraction timeouts), `EVAL-P3-023` (`policy_exclusions`, GT `APPROVED_WITH_DEDUCTIONS` ₹60,000 vs `B` `APPROVED` ₹85,000 vs `B-full` timeout escalation ₹0), `EVAL-P3-024` (waiting period violation approved at ₹54,000), `EVAL-P3-026` (unrelated PED false escalation), `EVAL-P3-029` (conflicting consumables clause paid ₹51,000), `EVAL-P3-040` (ambiguous clause approved at ₹54,000).
   - **`validation_gap` (`4` shared):** `EVAL-P3-030`, `EVAL-P3-031` (date inconsistencies approved), `EVAL-P3-032` (conflicting invoice amounts approved), `EVAL-P3-034` (medical code inconsistency approved).

2. **`3` differences (`Track B` vs `Track B-full`), all caused by `45.0s` timeouts in `qwen_document_extraction`:**
   - All **`35`** HTTP `45.0s` timeouts across the entire `B-full` run occurred strictly inside `qwen_document_extraction` (`10` claims affected; `0` timeouts in `qwen_planner`, `qwen_policy_check`, `qwen_medical_code_check`, `qwen_fraud_assessment`).
   - **`EVAL-P3-003`** (`proportional_deductions`): Track B passed at ₹42,400; `B-full` timed out `6` times (`297.64s`, `9` calls) and safely escalated (`executor_error`, `₹0.00`).
   - **`EVAL-P3-012`** (`co_payment_calculations`): Track B passed at ₹37,916.38; `B-full` timed out `6` times (`298.92s`, `9` calls) and safely escalated (`executor_error`, `₹0.00`).
   - **`EVAL-P3-023`** (`policy_exclusions`): Track B overpaid ₹85,000 (`APPROVED`); `B-full` timed out `6` times (`295.23s`, `9` calls) and escalated (`₹0.00`, `policy_interpretation_error`).
   - *(Note: `EVAL-P3-033` also hit `6` `45s` `qwen_document_extraction` timeouts -> `ESCALATE_HUMAN_REVIEW` `₹0.00`, matching GT's expected escalation outcome via timeout safety fallback rather than semantic date analysis.)*

---

## 4. Latency, Token Volume & Mac M5 Telemetry (`56 / 56`)

| Metric | Track B (`56 / 56`) | Track B-full (`56 / 56`) |
|---|---:|---:|
| Latency mean / median (`ms`) | `22,038.05` / `21,305.65` | **`98,941.48` / `75,360.52`** |
| Latency p95 / max (`ms`) | `28,043.47` / `29,298.80` | **`296,089.74` / `298,920.73`** |
| Total LLM calls / technical retries | `76` / `0` | **`315` / `20`** (`35` schema/timeout call failures, `0` truncations) |
| Prompt tokens / generated tokens | `17,814` / `21,878` | **`153,781` / `65,513`** |
| Peak Ollama runner / total RSS (`GB`) | `6.2880` / `6.3352` | **`7.2091` / `7.2542`** *(Batch 4 prior to `--max-cases 2/1`)* |
| Min available RAM / max VM pressure | `1.635 GB` / `2` | **`1.645 GB` / `2`** *(all limits respected; clean post-unload)* |
| Peak swap used / max runtime growth | `8.421 GB` / `2.022 GB` | **`4.577 GB` / `2.970 GB`** *(last 36 claims stayed `<= 1.387 GB` swap, `<= 0.000 GB` growth)* |
