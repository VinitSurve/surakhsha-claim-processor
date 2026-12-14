# 5-Executor Full Pipeline Evaluation Report (`2,500` Claims)

Machine-readable outputs: [executor_evaluation.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/executor_evaluation.json) (evaluated via [evaluate_expanded_dataset.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/evaluate_expanded_dataset.py) in `642.80 s` across `8` CPU workers using `ClaimPipelineRunner` with Tesseract OCR and zero cloud LLM calls).

Ground-truth payouts are verified against an **independent `Decimal` (`ROUND_HALF_EVEN`) oracle** ([expanded_oracle.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/expanded_oracle.py)) containing zero imports from `src/suraksha_claim_processor/financials.py` or `executors.py`.

## 1. Summary Across Cohort Partitions

| Metric | Overall Combined (`2,500`) | Existing Primary (`250`) | Expanded Core-Compatible (`1,880`) | Expanded Extended-Policy Gap (`370`) |
|---|---:|---:|---:|---:|
| Claims Completed / Runtime Errors | `2,500` / `0` | `250` / `0` | `1,880` / `0` | `370` / `0` |
| Planner Valid DAG Rate | `100.0%` | `100.0%` | `100.0%` | `100.0%` |
| Document Classification Accuracy | `100.0%` | `100.0%` | `100.0%` | `100.0%` |
| Overall Field Extraction Accuracy | `99.90%` | `99.77%` | `99.91%` | `99.93%` |
| Missing Document Detection Accuracy | `100.0%` | `100.0%` | `100.0%` | `100.0%` |
| Policy Validation Accuracy | `96.23%` | `99.55%` | `99.64%` | `76.62%` |
| Medical Code Validation Accuracy | `99.68%` | `100.0%` | `99.58%` | `100.0%` |
| Fraud Exact Risk-Level Accuracy | `94.72%` | `94.80%` | `95.85%` | `88.92%` |
| Fraud Risk Binary P / R / F1 (`medium`/`high`) | `0.9184 / 0.9575 / 0.9375` | `0.9717 / 0.9904 / 0.9810` | `0.9388 / 1.0000 / 0.9684` | `0.0000 / 0.0000 / 0.0000` |
| Payout Exact Match Accuracy (`± Rs. 1.00`) | `87.48%` | `97.60%` | `95.90%` | `37.84%` |
| Payout Mean Absolute Error (`INR`) | `Rs. 7,753.86` | `Rs. 3,557.60` | `Rs. 3,169.28` | `Rs. 33,883.78` |
| Human Escalation Accuracy (P / R) | `93.24%` (`0.9165 / 0.9260`) | `97.60%` (`0.9932 / 0.9671`) | `98.19%` (`0.9585 / 1.0000`) | `65.14%` (`0.5045 / 0.4308`) |
| **End-to-End Outcome Match Accuracy** | **`84.04%`** | **`97.60%`** | **`95.80%`** | **`15.14%`** |
| Confirmed Fraud Never Asserted | `true` (`2,500/2,500`) | `true` (`250/250`) | `true` (`1,880/1,880`) | `true` (`370/370`) |
| Workflow Always Terminates `PENDING_HUMAN_DECISION` | `true` (`2,500/2,500`) | `true` (`250/250`) | `true` (`1,880/1,880`) | `true` (`370/370`) |

## 2. Field-Level Extraction Accuracy (`2,500` Claims)

- `claim_id`: `100.0%`, `patient_id`: `100.0%`, `stay_days`: `100.0%`, `consumables`: `100.0%`
- `room_rent_per_day`: `99.94%`, `medicines`: `99.83%`, `doctor_nursing`: `99.78%`, `policy_id`: `99.78%`, `printed_bill_total`: `99.78%`

## 3. Genuine Bugs & Unimplemented Policy Gaps Surfacing Honest Limitations

Per project rules, production executor code in `src/` was **not modified** to accommodate the expanded dataset. Consequently, this `2,500`-claim stress test surfaced both a genuine parser defect and explicit policy-rule gaps:

1. **Real Production Parser Defect Discovered — `100%` Co-Payment Truncated to `0%` (`zero_payable_claim`, `45` claims):**
   In [ingestion.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py#L669), `re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", cp_raw)` captures only `1`–`2` digits before `%`. On `100%` co-payment schedules, it extracts `"00"` (`0.0%`), producing **`0.0%` outcome accuracy** (`4.44%` payout exact match, `Rs. 68,471.11` MAE) on `zero_payable_claim` (`45` claims). Fixing `1,2` -> `1,3` in a future PR resolves all 45 claims cleanly (explaining `~2.4` percentage points of the `4.20%` error in `expanded_core_compatible`).
2. **Scan/Multi-Page OCR Sensitivity (`~34` remaining core mismatches across `1,835` non-zero-payable core claims):**
   - `multi_diagnosis_multi_procedure` (`80` claims): `88.75%` outcome/payout accuracy (`Rs. 7,776.25` MAE) due to occasional OCR drops on 2-page itemized tables.
   - `complete_valid_long_stay` (`70` claims): `90.00%`; `surgical_complication_stay` (`40` claims): `92.50%`; `package_based_billing` (`45` claims): `95.56%`; `degraded_scan_ocr_challenge` (`50` claims): `96.00%`.
   - Deterministic rule scenarios (`conflicting_dates`, `mismatched_identifiers`, `multi_doc_inconsistent_values`, `incorrect_bill_totals`, `duplicate_bill`, `duplicate_procedures`, `inconsistent_diagnosis`, `unrecognized_medical_codes`, `policy_expired`, `invalid_policy_number`, `missing_*`, `missing_or_unreadable_amounts`, `suspicious_claim_patterns`) achieved **`100.0%` outcome and payout match accuracy**.
3. **Extended Policy Rules Outside Current Single-Claim `ClaimPipelineRunner` Scope (`370` claims, `15.14%` outcome accuracy):**
   - `deductible_applicable` (`45` claims): `0.0%` outcome, `Rs. 15,793.33` MAE (`deductible` not deducted in core `PayoutCalculatorExecutor`).
   - `icu_limit_exceeded` (`40` claims): `0.0%` outcome, `Rs. 8,925.00` MAE.
   - `disease_sublimit_capped` (`40` claims): `0.0%` outcome, `90.0%` payout exact match (`Rs. 55.00` MAE).
   - `waiting_period_violation` (`40` claims) & `non_covered_procedure_exclusion` (`35` claims): `0.0%` outcome accuracy (waiting-period / non-covered procedure rejection rules not modeled in core `PolicyCheckExecutor`).
   - `insufficient_sum_insured` (`40` claims): `0.0%` outcome, `17.5%` exact payout, `Rs. 78,225.00` MAE (single-claim runner passes `prior_utilized_sum_insured=0.0`; cumulative tracking resides in separate helper `calculate_shared_policy_payouts`).
   - `duplicate_claim_attempt` (`45` claims): `0.0%` outcome, `Rs. 76,351.11` MAE (requires cross-claim history store, which single-directory evaluation does not load).
   - `operational_failure_simulation` (`45` claims): `35.56%` in deterministic single-run mode (tested directly under `AgentOrchestrator` bounded replanning in [PLANNER_REPLANNING_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/PLANNER_REPLANNING_REPORT.md)).
   - `missing_policy_information` (`40` claims): **`100.0%`** handled gracefully (`PolicyCheckExecutor` safely escalates missing limits).
