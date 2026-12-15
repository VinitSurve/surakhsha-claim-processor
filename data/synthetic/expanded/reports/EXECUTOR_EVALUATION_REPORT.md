# 5-Executor Full Pipeline Evaluation Report (`2,500` Claims)

Machine-readable outputs: [executor_evaluation.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/executor_evaluation.json) (evaluated via [evaluate_expanded_dataset.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/evaluate_expanded_dataset.py) in `651.28 s` across `8` CPU workers using `ClaimPipelineRunner` with Tesseract OCR and zero cloud LLM calls; detailed Before-vs-After comparison in [before_after_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/before_after_evaluation_report.md)).

Ground-truth payouts are verified against an **independent `Decimal` (`ROUND_HALF_EVEN`) oracle** ([expanded_oracle.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/expanded_oracle.py)) containing zero imports from `src/suraksha_claim_processor/financials.py` or `executors.py`.

## 1. Summary Across Cohort Partitions

| Metric | Overall Combined (`2,500`) | Existing Primary (`250`) | Expanded Core-Compatible (`1,880`) | Expanded Extended-Policy Gap (`370`) |
|---|---:|---:|---:|---:|
| Claims Completed / Runtime Errors | `2,500` / `0` | `250` / `0` | `1,880` / `0` | `370` / `0` |
| Planner Valid DAG Rate | `100.0%` | `100.0%` | `100.0%` | `100.0%` |
| Document Classification Accuracy | `100.0%` | `100.0%` | `100.0%` | `100.0%` |
| Overall Field Extraction Accuracy (`13` fields) | `99.70%` | `99.79%` | `99.90%` | `98.85%` |
| Missing Document Detection Accuracy | `100.0%` | `100.0%` | `100.0%` | `100.0%` |
| Policy Validation Accuracy | `99.68%` | `99.55%` | `99.70%` | `99.69%` |
| Medical Code Validation Accuracy | `99.68%` | `100.0%` | `99.58%` | `100.0%` |
| Fraud Exact Risk-Level Accuracy | `96.12%` | `94.80%` | `95.85%` | `98.38%` |
| Fraud Risk Binary P / R / F1 (`medium`/`high`) | `0.9419 / 0.9932 / 0.9669` | `0.9717 / 0.9904 / 0.9810` | `0.9388 / 1.0000 / 0.9684` | `0.8750 / 0.8750 / 0.8750` |
| Fraud 3-Class Macro-F1 / PR-AUC / Brier | `0.8682 / 0.9581 / 0.1070` | `0.8487 / 0.9638 / 0.1926` | `0.8485 / 0.9603 / 0.1136` | `0.6415 / 0.8831 / 0.0156` |
| Payout Exact Match Accuracy (`± Rs. 1.00`) | `96.24%` | `97.60%` | `98.19%` | `85.41%` |
| Payout Mean Absolute Error (`INR`) | `Rs. 3,110.10` | `Rs. 3,557.60` | `Rs. 1,530.34` | `Rs. 10,834.59` |
| Human Escalation Accuracy (P / R) | `96.24%` (`0.9656 / 0.9456`) | `97.60%` (`0.9932 / 0.9671`) | `98.19%` (`0.9585 / 1.0000`) | `85.41%` (`0.9872 / 0.5923`) |
| **End-to-End Outcome Match Accuracy** | **`94.72%`** | **`97.60%`** | **`98.09%`** | **`75.68%`** |
| Confirmed Fraud Never Asserted | `true` (`2,500/2,500`) | `true` (`250/250`) | `true` (`1,880/1,880`) | `true` (`370/370`) |
| Workflow Always Terminates `PENDING_HUMAN_DECISION` | `true` (`2,500/2,500`) | `true` (`250/250`) | `true` (`1,880/1,880`) | `true` (`370/370`) |

## 2. Field-Level Extraction Accuracy (`2,500` Claims)

- **`100.0%`:** `claim_id`, `patient_id`, `stay_days`, `consumables`, `deductible`, `icu_limit_per_day`, `disease_sublimit`
- **Near-`100%`:** `room_rent_per_day` (`99.94%`), `medicines` (`99.89%`), `doctor_nursing` (`99.78%`), `policy_id` (`99.78%`), `printed_bill_total` (`99.78%`)
- **`co_payment_pct`:** `97.56%` overall (`100.0%` on `existing_250`, `99.78%` on `expanded_core_compatible`, `87.38%` on `expanded_extended_policy_gap` because `40` `missing_policy_information` policy schedules intentionally omit the numeric co-payment field)

## 3. Resolved Defects & Honest Remaining Limitations

Following explicit authorization, the `100%` co-payment parser defect, missing extended-policy rules, `ClaimHistoryStore` duplicate/cumulative tracking, Option 1 ICU/disease-sublimit PDF parity, and fraud calibration mismatches were implemented and verified cleanly (see [before_after_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/before_after_evaluation_report.md) for the full Before-vs-After diff):

1. **Resolved Parser & Extended-Policy Rules:**
   - `zero_payable_claim` (`45` claims, `100%` co-payment): improved from `0.0%` -> **`95.56%` outcome match** and **`100.0%` (`45/45`, `Rs. 0.00` MAE)** exact payout match via `parse_percentage()` in [ingestion.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py).
   - `icu_limit_exceeded` (`40`), `waiting_period_violation` (`40`), `non_covered_procedure_exclusion` (`35`), `insufficient_sum_insured` (`40`), and `missing_policy_information` (`40`) all achieved **`100.0%` outcome and payout exact match (`Rs. 0.00` MAE)**; `deductible_applicable` (`45`) achieved **`97.78%`** (`Rs. 460.00` MAE).
2. **Scan/Multi-Page OCR Sensitivity (`~36` remaining core mismatches across `1,880` core claims):**
   - `multi_diagnosis_multi_procedure` (`80` claims): `88.75%` outcome/payout accuracy (`Rs. 7,776.25` MAE) due to occasional OCR drops on 2-page itemized tables.
   - `complete_valid_long_stay` (`70` claims): `90.00%`; `surgical_complication_stay` (`40` claims): `92.50%`; `package_based_billing` (`45` claims): `95.56%`; `degraded_scan_ocr_challenge` (`50` claims): `96.00%`.
   - Core deterministic rule scenarios (`conflicting_dates`, `mismatched_identifiers`, `multi_doc_inconsistent_values`, `incorrect_bill_totals`, `duplicate_bill`, `duplicate_procedures`, `inconsistent_diagnosis`, `unrecognized_medical_codes`, `policy_expired`, `invalid_policy_number`, `missing_*`, `missing_or_unreadable_amounts`, `suspicious_claim_patterns`) achieved **`100.0%` outcome and payout match accuracy**.
3. **Honest Remaining Extended-Subset Nuances (`96` mismatches within `370` extended-gap claims):**
   - `disease_sublimit_capped` (`40` claims): **`100.0%` (`40/40`, `Rs. 0.00` MAE)** exact payout match, `10.0%` (`4/40`) outcome label match because `36` claims already have eligible bills `<= disease_sublimit` (`deduction = Rs. 0.00`), so `PayoutCalculatorExecutor` outputs `RECOMMEND_APPROVAL` instead of `APPROVED_WITH_DEDUCTIONS`.
   - `duplicate_claim_attempt` (`45` claims): `46.67%` (`21/45`) outcome/payout match (`tp = 21` repeats detected at `high` risk via `ClaimHistoryStore`; `21` first-arriving primary claims cannot yet overlap a prior submission, and `3` unpaired repeats have no prior matching `patient_id`).
   - `operational_failure_simulation` (`45` claims): `35.56%` in uninjected deterministic single-run mode (verified separately at **`9/9` pass** under `AgentOrchestrator` bounded replanning in [PLANNER_REPLANNING_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/PLANNER_REPLANNING_REPORT.md)).
