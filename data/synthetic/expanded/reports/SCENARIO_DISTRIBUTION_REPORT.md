# Expanded Synthetic Dataset — Scenario Distribution Report (`2,500` Claims)

All claims in this benchmark are **explicitly labelled `SYNTHETIC`** (`data_origin: "SYNTHETIC_GENERATED_SURAKSHA_EXPANDED"` for `CLM-0251`–`CLM-2500`, and legacy synthetic for `CLM-0001`–`CLM-0250` + `C-7781`). Zero real-world CMS or Indian Ombudsman records are merged into this dataset.

## 1. High-Level Composition

- **Existing Primary Claims Preserved (`CLM-0001`–`CLM-0250`):** `250` claims (`1,250` PDFs untouched)
- **Newly Generated Claims (`CLM-0251`–`CLM-2500`, `9` controlled batches of `250`):** `2,250` claims (`11,135` canonical PDFs + `3,600` supplemental `extras/` PDFs)
- **Total Combined Synthetic Benchmark:** **`2,500` unique claims**, **`15,985` PDFs** (plus preserved Case Study `C-7781` with `5` PDFs)

## 2. Coverage Across Required Categories (Sections 4A–4H)

| Scenario | New (`2,250`) | Combined (`2,500`) | Section Category | Core Executor Compatible? |
|---|---:|---:|---|---|
| `complete_valid_routine` | `180` | `180` | 4A Normal | Yes |
| `complete_valid_planned_surgery` | `110` | `110` | 4A Normal | Yes |
| `complete_valid_emergency` | `90` | `90` | 4A Normal | Yes |
| `complete_valid_long_stay` | `70` | `70` | 4A Normal | Yes |
| `complete_valid` *(legacy)* | `0` | `40` | 4A Normal | Yes |
| `room_rent_limit_exceeded` | `80` | `92` | 4B Policy Restriction | Yes |
| `co_payment_applicable` | `80` | `92` | 4B Policy Restriction | Yes |
| `deductible_applicable` | `45` | `45` | 4B Policy Restriction | Extended Rule |
| `icu_limit_exceeded` | `40` | `40` | 4B Policy Restriction | Extended Rule |
| `disease_sublimit_capped` | `40` | `40` | 4B Policy Restriction | Extended Rule |
| `waiting_period_violation` | `40` | `40` | 4B Policy Restriction | Extended Rule |
| `non_covered_procedure_exclusion` | `35` | `35` | 4B Policy Restriction | Extended Rule |
| `policy_expired` | `40` | `51` | 4B Policy Restriction | Yes |
| `invalid_policy_number` | `40` | `51` | 4B Policy Restriction | Yes |
| `insufficient_sum_insured` | `40` | `40` | 4B/4C Sum Insured Cap | Extended Rule *(prior SI cumulative)* |
| `excluded_consumables` | `80` | `92` | 4C Financial Complexity | Yes |
| `multi_restriction_compound` | `65` | `65` | 4C Financial Complexity | Yes |
| `package_based_billing` | `45` | `45` | 4C Financial Complexity | Yes |
| `zero_payable_claim` | `45` | `45` | 4C Financial Complexity | Yes (`₹0.00` payout) |
| `incorrect_bill_totals` | `45` | `57` | 4C/4F Financial Arithmetic | Yes |
| `multi_diagnosis_multi_procedure` | `80` | `80` | 4D Medical Complexity | Yes |
| `surgical_complication_stay` | `40` | `40` | 4D Medical Complexity | Yes |
| `unrecognized_medical_codes` | `55` | `65` | 4D Medical Validation | Yes |
| `inconsistent_diagnosis` | `55` | `65` | 4D Medical Validation | Yes |
| `degraded_scan_ocr_challenge` | `50` | `50` | 4E Document OCR Stress | Yes |
| `missing_or_unreadable_amounts` | `45` | `54` | 4E/4G OCR Quality | Yes |
| `conflicting_dates` | `55` | `67` | 4E Consistency | Yes |
| `mismatched_identifiers` | `55` | `67` | 4E Consistency | Yes |
| `multi_doc_inconsistent_values` | `55` | `66` | 4E Consistency | Yes |
| `duplicate_bill` | `60` | `80` | 4F Fraud Indicator | Yes |
| `duplicate_procedures` | `45` | `54` | 4F Fraud Indicator | Yes |
| `unusually_high_billing` | `45` | `54` | 4F Fraud Indicator | Yes |
| `suspicious_claim_patterns` | `45` | `54` | 4F Fraud Indicator | Yes |
| `duplicate_claim_attempt` | `45` | `45` | 4F Cross-Claim Indicator | Extended Rule |
| `missing_claim_form` | `45` | `52` | 4G Missing Document | Yes |
| `missing_discharge_summary` | `45` | `52` | 4G Missing Document | Yes |
| `missing_hospital_bill` | `45` | `51` | 4G Missing Document | Yes |
| `missing_policy_schedule` | `40` | `40` | 4G Missing Document | Yes |
| `missing_policy_information` | `40` | `40` | 4G Missing Policy Info | Extended/Operational |
| `human_review_required` | `50` | `59` | 4H Human Review / PED | Yes |
| `operational_failure_simulation` | `45` | `45` | 4G/8 Replan & Failure | Extended/Operational |

## 3. Expected Outcome & Human Decision Coverage

- **Combined Pipeline Benchmark Expectations (`2,500` claims):**
  - `APPROVED`: `705`
  - `APPROVED_WITH_DEDUCTIONS`: `551`
  - `ESCALATE_HUMAN_REVIEW`: `872`
  - `HOLD_MISSING_DOCUMENTS`: `195`
  - `REJECTED`: `177`
- **Human Decisions Modeled (`2,250` new claims — Section 4H):**
  - `APPROVED`: `665`
  - `APPROVED_WITH_DEDUCTIONS`: `515`
  - `PENDING_HUMAN_DECISION`: `740`
  - `ADDITIONAL_DOCUMENTS_REQUESTED`: `175`
  - `REJECTED`: `155`
- **Human Authority Invariant:** Automated workflows terminate strictly in `PENDING_HUMAN_DECISION` (`0` autonomous approvals or rejections).
- **Fraud Label Hygiene:** `confirmed_fraud` is strictly `false` on all `2,500/2,500` claims.
