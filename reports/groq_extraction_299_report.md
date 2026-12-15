# Groq `openai/gpt-oss-120b` Document Information-Extraction 299-Claim Validation Report

> [!IMPORTANT]
> **Experimental Controls Verified:** Groq-only inference (`fallback_providers = ()`), zero local models/training, `held_out_test` untouched, `groq-key-003` kept `disabled`, sequential `1`-worker execution respecting `groq:default`, and identical OCR inputs, prompt, and Draft 2020-12 `DOCUMENT_INTERPRETATION_SCHEMA` (`strict: true`).

## 1. Execution Configuration & Credential Audit

- **Generated (UTC):** `2026-12-15T04:41:30.294619Z`
- **Split / Cohort Claims:** `validation` (`299` scanned & multi-page claims; `299/299` evaluated by `openai/gpt-oss-120b`)
- **Keychain Service:** `suraksha.llm.groq` (`enabled`: `groq-key-001, groq-key-002, groq-key-004, groq-key-005, groq-key-006, groq-key-007, groq-key-008`; `disabled`: `groq-key-003`)
- **Shared Quota Domain:** `groq:default`
- **Privacy Gate Verified:** `sensitive_local_only_blocked = True` (`PrivacyRequestContext.synthetic_test_request` active only for synthetic calls)
- **Strict Schema Mode:** `response_format = json_schema (strict=True)` (`stripped_wire_keywords = ['maxItems']`, locally validated against full Draft 2020-12 `DOCUMENT_INTERPRETATION_SCHEMA`)
- **Machine-Readable Results:** [validation_299_results.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_eval_299/validation_299_results.json)

## 2. Side-by-Side Comparison: Deterministic Baseline vs `openai/gpt-oss-120b`

| Metric | Deterministic Tesseract Baseline (`299`) | `openai/gpt-oss-120b` (`strict=True`, `299`) |
|---|---:|---:|
| Claims Completed / Schema Valid | `299/299` | `299/299` (`100.0%`) |
| Document Classification Accuracy | `1.0000` | **`1.0000`** |
| Missing Document Detection Exact | `1.0000` | **`1.0000`** |
| Duplicate Document Accuracy | `1.0000` | **`1.0000`** |
| Inconsistency Detection Accuracy | `0.9197` | **`0.7157`** |
| **Overall 14-Field Accuracy (Unconditional, `236` readable claims)** | `0.9970` | **`0.9927`** |
| Conditional 14-Field Accuracy (`valid_predictions` only) | `0.9970` | `0.9927` (`236/236`) |
| **14-Field Whole-Claim Exact Match** | `0.9576` | **`0.8983`** |
| Missing/Null Slots on Readable Claims | `2` | `7` |
| Invalid Value Slots on Readable Claims | `8` | `17` |
| **Obscured/Missing-Bill Null Preservation (`59` slots)** | `12/59` (`0.2034`) | `54/59` (`0.9153`) |
| **Ungrounded Hallucination Claims / Events** | `0` / `0` | `0` / `0` |
| API Errors / Truncations / Retries / Cache Hits | `0 / 0 / 0 / —` | `0 / 0 / 0 / 299` |
| Mean / Median / p95 Latency (ms) | `—` | `3691.29 / 3402.65 / 6482.52` |
| Tokens (Prompt / Completion / Total) | `0 / 0 / 0` | `932,106 / 382,607 / 1,314,713` |
| Estimated Developer List Cost (`USD`) | `$0.000000` | **`$0.579246`** |

## 3. Per-Field Accuracy Breakdown (`14` Schema Fields, Readable Subset)

| Field | Deterministic Baseline | `openai/gpt-oss-120b` |
|---|---:|---:|
| `claim_id` | `1.0` | `1.0` |
| `patient_id` | `1.0` | `0.9915` |
| `policy_id` | `0.9915` | `0.9958` |
| `hospital_name` | `0.9915` | `0.9492` |
| `admission_date` | `1.0` | `1.0` |
| `discharge_date` | `1.0` | `1.0` |
| `stay_days` | `1.0` | `1.0` |
| `room_rent_per_day` | `1.0` | `1.0` |
| `doctor_nursing` | `1.0` | `1.0` |
| `medicines` | `1.0` | `1.0` |
| `consumables` | `1.0` | `0.9958` |
| `printed_bill_total` | `0.9958` | `1.0` |
| `diagnosis_codes` | `0.9788` | `0.9661` |
| `procedure_codes` | `1.0` | `1.0` |

## 4. Per-Scenario Breakdown

| Scenario | Cohort | Evaluated | Det Exact (All) | Det 14-Fld (All) | Det 14-Fld (Matched) | `openai/gpt-oss-120b` 14-Fld | `openai/gpt-oss-120b` Exact | Null-Pres | Ungrounded |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `co_payment_applicable` | `6` | `6` | `1.0000` | `1.0000` | `1.0000` | `0.9881` | `0.8333` | `—` | `0` |
| `complete_valid` | `6` | `6` | `1.0000` | `1.0000` | `1.0000` | `0.9881` | `0.8333` | `—` | `0` |
| `complete_valid_emergency` | `12` | `12` | `1.0000` | `1.0000` | `1.0000` | `0.9821` | `0.7500` | `—` | `0` |
| `complete_valid_long_stay` | `10` | `10` | `0.9000` | `0.9929` | `0.9929` | `0.9929` | `0.9000` | `—` | `0` |
| `complete_valid_planned_surgery` | `12` | `12` | `0.9167` | `0.9940` | `0.9940` | `0.9940` | `0.9167` | `—` | `0` |
| `complete_valid_routine` | `18` | `18` | `1.0000` | `1.0000` | `1.0000` | `0.9960` | `0.9444` | `—` | `0` |
| `conflicting_dates` | `10` | `10` | `—` | `—` | `—` | `—` | `—` | `—` | `0` |
| `deductible_applicable` | `6` | `6` | `1.0000` | `1.0000` | `1.0000` | `0.9881` | `0.8333` | `—` | `0` |
| `degraded_scan_ocr_challenge` | `8` | `8` | `0.8750` | `0.9911` | `0.9911` | `0.9911` | `0.8750` | `—` | `0` |
| `disease_sublimit_capped` | `6` | `6` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `duplicate_bill` | `7` | `7` | `—` | `—` | `—` | `—` | `—` | `—` | `0` |
| `duplicate_claim_attempt` | `5` | `5` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `duplicate_procedures` | `5` | `5` | `1.0000` | `1.0000` | `1.0000` | `0.9857` | `0.8000` | `—` | `0` |
| `excluded_consumables` | `11` | `11` | `0.9091` | `0.9935` | `0.9935` | `0.9805` | `0.7273` | `—` | `0` |
| `human_review_required` | `9` | `9` | `0.8889` | `0.9921` | `0.9921` | `0.9841` | `0.7778` | `—` | `0` |
| `icu_limit_exceeded` | `4` | `4` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `inconsistent_diagnosis` | `6` | `6` | `—` | `—` | `—` | `—` | `—` | `—` | `0` |
| `incorrect_bill_totals` | `6` | `6` | `—` | `—` | `—` | `—` | `—` | `—` | `0` |
| `insufficient_sum_insured` | `6` | `6` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `invalid_policy_number` | `3` | `3` | `1.0000` | `1.0000` | `1.0000` | `0.9524` | `0.3333` | `—` | `0` |
| `mismatched_identifiers` | `8` | `8` | `—` | `—` | `—` | `—` | `—` | `—` | `0` |
| `missing_claim_form` | `6` | `6` | `0.8333` | `0.9881` | `0.9881` | `1.0000` | `1.0000` | `—` | `0` |
| `missing_discharge_summary` | `4` | `4` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `missing_hospital_bill` | `7` | `7` | `—` | `—` | `—` | `—` | `—` | `1.0000` | `0` |
| `missing_or_unreadable_amounts` | `8` | `8` | `—` | `—` | `—` | `—` | `—` | `0.7222` | `0` |
| `missing_policy_information` | `6` | `6` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `missing_policy_schedule` | `3` | `3` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `multi_diagnosis_multi_procedure` | `12` | `12` | `0.6667` | `0.9762` | `0.9762` | `0.9881` | `0.8333` | `—` | `0` |
| `multi_doc_inconsistent_values` | `8` | `8` | `—` | `—` | `—` | `—` | `—` | `—` | `0` |
| `multi_restriction_compound` | `7` | `7` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `non_covered_procedure_exclusion` | `5` | `5` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `operational_failure_simulation` | `7` | `7` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `0` |
| `package_based_billing` | `5` | `5` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `policy_expired` | `7` | `7` | `1.0000` | `1.0000` | `1.0000` | `0.9898` | `0.8571` | `—` | `0` |
| `room_rent_limit_exceeded` | `14` | `14` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `surgical_complication_stay` | `6` | `6` | `1.0000` | `1.0000` | `1.0000` | `0.9881` | `0.8333` | `—` | `0` |
| `suspicious_claim_patterns` | `6` | `6` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `unrecognized_medical_codes` | `7` | `7` | `1.0000` | `1.0000` | `1.0000` | `0.9898` | `0.8571` | `—` | `0` |
| `unusually_high_billing` | `8` | `8` | `1.0000` | `1.0000` | `1.0000` | `0.9911` | `0.8750` | `—` | `0` |
| `waiting_period_violation` | `5` | `5` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |
| `zero_payable_claim` | `4` | `4` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `—` | `0` |

## 5. Per-Claim Breakdown (All 299 Claims)

| Claim ID | Scenario | Modes / Flags | Det Match | `openai/gpt-oss-120b` Match (`viol` / `ms` / `tok` / `cache`) |
|---|---|---|---|---|
| `CLM-0176` | `missing_or_unreadable_amounts` | `scanned, obscured` | `cls=5/5, miss=True, null_v=4` | `cls=5/5, miss=True, dup=True, inc=False (1 / 4217.3ms / 4763t / hit)` |
| `CLM-0177` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 2955.99ms / 4108t / hit)` |
| `CLM-0178` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3807.94ms / 4434t / hit)` |
| `CLM-0179` | `unrecognized_medical_codes` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 1912.71ms / 4181t / hit)` |
| `CLM-0180` | `complete_valid` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3897.33ms / 4167t / hit)` |
| `CLM-0181` | `missing_hospital_bill` | `scanned, missing=hospital_bill` | `cls=4/4, miss=True, null_v=4` | `cls=4/4, miss=True, dup=True, inc=True (0 / 3427.83ms / 3799t / hit)` |
| `CLM-0182` | `duplicate_bill` | `scanned` | `cls=6/6, miss=True, null_v=0` | `cls=6/6, miss=True, dup=True, inc=False (0 / 3541.8ms / 5072t / hit)` |
| `CLM-0183` | `duplicate_procedures` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2957.73ms / 4321t / hit)` |
| `CLM-0184` | `complete_valid` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3312.14ms / 4359t / hit)` |
| `CLM-0185` | `mismatched_identifiers` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3283.71ms / 4900t / hit)` |
| `CLM-0186` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4067.84ms / 4581t / hit)` |
| `CLM-0187` | `policy_expired` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2962.39ms / 3812t / hit)` |
| `CLM-0188` | `multi_doc_inconsistent_values` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3457.22ms / 4408t / hit)` |
| `CLM-0189` | `complete_valid` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4471.68ms / 4544t / hit)` |
| `CLM-0190` | `co_payment_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3110.86ms / 4416t / hit)` |
| `CLM-0191` | `complete_valid` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=0, miss=1) (0 / 3867.31ms / 4563t / hit)` |
| `CLM-0192` | `co_payment_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3380.0ms / 4414t / hit)` |
| `CLM-0193` | `missing_discharge_summary` | `scanned, missing=discharge_summary` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2869.72ms / 3579t / hit)` |
| `CLM-0195` | `duplicate_bill` | `scanned` | `cls=6/6, miss=True, null_v=0` | `cls=6/6, miss=True, dup=True, inc=True (0 / 4799.18ms / 5501t / hit)` |
| `CLM-0196` | `unusually_high_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2511.0ms / 3885t / hit)` |
| `CLM-0197` | `inconsistent_diagnosis` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3539.09ms / 4543t / hit)` |
| `CLM-0198` | `incorrect_bill_totals` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=False (0 / 1354.58ms / 3636t / hit)` |
| `CLM-0199` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2742.66ms / 4129t / hit)` |
| `CLM-0200` | `missing_claim_form` | `scanned, missing=claim_form` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3297.78ms / 3796t / hit)` |
| `CLM-0201` | `incorrect_bill_totals` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 7528.25ms / 4420t / hit)` |
| `CLM-0202` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 6796.23ms / 5153t / hit)` |
| `CLM-0203` | `unrecognized_medical_codes` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2739.63ms / 4079t / hit)` |
| `CLM-0204` | `policy_expired` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3181.07ms / 4071t / hit)` |
| `CLM-0205` | `suspicious_claim_patterns` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3178.88ms / 4267t / hit)` |
| `CLM-0206` | `complete_valid` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3834.66ms / 4253t / hit)` |
| `CLM-0207` | `complete_valid` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4706.75ms / 4200t / hit)` |
| `CLM-0208` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3467.49ms / 4251t / hit)` |
| `CLM-0209` | `mismatched_identifiers` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3672.42ms / 4434t / hit)` |
| `CLM-0210` | `human_review_required` | `scanned` | `exact=False (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 4817.54ms / 4174t / hit)` |
| `CLM-0211` | `invalid_policy_number` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=0, miss=1) (0 / 3500.81ms / 4283t / hit)` |
| `CLM-0212` | `duplicate_bill` | `scanned` | `cls=6/6, miss=True, null_v=0` | `cls=6/6, miss=True, dup=True, inc=False (0 / 3427.89ms / 5139t / hit)` |
| `CLM-1520` | `package_based_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 1642.1ms / 4117t / hit)` |
| `CLM-1580` | `missing_discharge_summary` | `scanned, missing=discharge_summary` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3201.11ms / 3935t / hit)` |
| `CLM-1604` | `missing_claim_form` | `scanned, missing=claim_form` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 1817.22ms / 4005t / hit)` |
| `CLM-1608` | `package_based_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2472.0ms / 4131t / hit)` |
| `CLM-1609` | `missing_claim_form` | `scanned, missing=claim_form` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 1703.56ms / 3843t / hit)` |
| `CLM-1621` | `missing_claim_form` | `scanned, missing=claim_form` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3481.38ms / 4057t / hit)` |
| `CLM-1633` | `multi_doc_inconsistent_values` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 4481.59ms / 4867t / hit)` |
| `CLM-1650` | `package_based_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2990.25ms / 4292t / hit)` |
| `CLM-1682` | `multi_doc_inconsistent_values` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3771.32ms / 4768t / hit)` |
| `CLM-1685` | `mismatched_identifiers` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3811.79ms / 4540t / hit)` |
| `CLM-1689` | `missing_claim_form` | `scanned, missing=claim_form` | `exact=False (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2903.11ms / 3741t / hit)` |
| `CLM-1696` | `missing_policy_schedule` | `scanned, missing=policy_schedule` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2659.49ms / 3835t / hit)` |
| `CLM-1698` | `missing_hospital_bill` | `scanned, missing=hospital_bill` | `cls=4/4, miss=True, null_v=4` | `cls=4/4, miss=True, dup=True, inc=True (0 / 2944.37ms / 3765t / hit)` |
| `CLM-1700` | `duplicate_procedures` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 3437.78ms / 4538t / hit)` |
| `CLM-1705` | `multi_doc_inconsistent_values` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3756.29ms / 4561t / hit)` |
| `CLM-1722` | `package_based_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2491.54ms / 4101t / hit)` |
| `CLM-1730` | `insufficient_sum_insured` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3313.06ms / 4212t / hit)` |
| `CLM-1731` | `duplicate_procedures` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2698.4ms / 4239t / hit)` |
| `CLM-1735` | `missing_hospital_bill` | `scanned, missing=hospital_bill` | `cls=4/4, miss=True, null_v=3` | `cls=4/4, miss=True, dup=True, inc=False (0 / 3214.72ms / 3766t / hit)` |
| `CLM-1739` | `mismatched_identifiers` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3395.52ms / 4592t / hit)` |
| `CLM-1747` | `missing_claim_form` | `scanned, missing=claim_form` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2519.19ms / 3801t / hit)` |
| `CLM-1750` | `missing_hospital_bill` | `scanned, missing=hospital_bill` | `cls=4/4, miss=True, null_v=4` | `cls=4/4, miss=True, dup=True, inc=False (0 / 3119.18ms / 3776t / hit)` |
| `CLM-1753` | `multi_doc_inconsistent_values` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 4153.63ms / 4802t / hit)` |
| `CLM-1758` | `suspicious_claim_patterns` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2526.96ms / 4099t / hit)` |
| `CLM-1759` | `duplicate_procedures` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3140.16ms / 4285t / hit)` |
| `CLM-1760` | `unusually_high_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3354.52ms / 4435t / hit)` |
| `CLM-1762` | `zero_payable_claim` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3478.05ms / 4298t / hit)` |
| `CLM-1768` | `suspicious_claim_patterns` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4977.99ms / 4641t / hit)` |
| `CLM-1773` | `operational_failure_simulation` | `scanned, obscured` | `cls=5/5, miss=True, null_v=2` | `cls=5/5, miss=True, dup=True, inc=False (0 / 4494.16ms / 4911t / hit)` |
| `CLM-1777` | `non_covered_procedure_exclusion` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2501.77ms / 4082t / hit)` |
| `CLM-1780` | `package_based_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2819.96ms / 4261t / hit)` |
| `CLM-1782` | `missing_discharge_summary` | `scanned, missing=discharge_summary` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4127.94ms / 4083t / hit)` |
| `CLM-1783` | `non_covered_procedure_exclusion` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3636.35ms / 4358t / hit)` |
| `CLM-1786` | `unrecognized_medical_codes` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2664.34ms / 4158t / hit)` |
| `CLM-1794` | `operational_failure_simulation` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3787.67ms / 4405t / hit)` |
| `CLM-1807` | `multi_diagnosis_multi_procedure` | `multipage` | `exact=False (inv=1, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3518.74ms / 4735t / hit)` |
| `CLM-1821` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3142.94ms / 4319t / hit)` |
| `CLM-1824` | `invalid_policy_number` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 3771.14ms / 4211t / hit)` |
| `CLM-1825` | `human_review_required` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3065.41ms / 4346t / hit)` |
| `CLM-1832` | `multi_doc_inconsistent_values` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 4077.16ms / 4715t / hit)` |
| `CLM-1834` | `zero_payable_claim` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2706.74ms / 4210t / hit)` |
| `CLM-1839` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4515.41ms / 4441t / hit)` |
| `CLM-1840` | `duplicate_claim_attempt` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2867.92ms / 4174t / hit)` |
| `CLM-1842` | `missing_hospital_bill` | `scanned, missing=hospital_bill` | `cls=4/4, miss=True, null_v=4` | `cls=4/4, miss=True, dup=True, inc=False (0 / 3755.9ms / 3696t / hit)` |
| `CLM-1843` | `co_payment_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2809.93ms / 4279t / hit)` |
| `CLM-1847` | `policy_expired` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3296.17ms / 4454t / hit)` |
| `CLM-1849` | `mismatched_identifiers` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3351.93ms / 4584t / hit)` |
| `CLM-1852` | `inconsistent_diagnosis` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3948.95ms / 4566t / hit)` |
| `CLM-1853` | `operational_failure_simulation` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4317.28ms / 4270t / hit)` |
| `CLM-1854` | `unusually_high_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2452.62ms / 4175t / hit)` |
| `CLM-1864` | `icu_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3582.7ms / 4492t / hit)` |
| `CLM-1865` | `insufficient_sum_insured` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3989.47ms / 4283t / hit)` |
| `CLM-1867` | `policy_expired` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3856.47ms / 4549t / hit)` |
| `CLM-1873` | `insufficient_sum_insured` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3005.1ms / 4287t / hit)` |
| `CLM-1874` | `operational_failure_simulation` | `scanned, obscured` | `cls=5/5, miss=True, null_v=2` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3680.66ms / 4736t / hit)` |
| `CLM-1875` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3014.07ms / 4320t / hit)` |
| `CLM-1876` | `invalid_policy_number` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2770.02ms / 4187t / hit)` |
| `CLM-1881` | `surgical_complication_stay` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3025.78ms / 4307t / hit)` |
| `CLM-1882` | `unrecognized_medical_codes` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2443.17ms / 4190t / hit)` |
| `CLM-1883` | `mismatched_identifiers` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3672.97ms / 4744t / hit)` |
| `CLM-1884` | `incorrect_bill_totals` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3270.92ms / 4561t / hit)` |
| `CLM-1885` | `surgical_complication_stay` | `multipage` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2677.16ms / 4373t / hit)` |
| `CLM-1889` | `suspicious_claim_patterns` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3148.48ms / 4316t / hit)` |
| `CLM-1891` | `human_review_required` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3973.96ms / 4291t / hit)` |
| `CLM-1892` | `unusually_high_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4095.97ms / 4665t / hit)` |
| `CLM-1893` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 2120.91ms / 4501t / hit)` |
| `CLM-1894` | `disease_sublimit_capped` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2741.21ms / 4223t / hit)` |
| `CLM-1895` | `surgical_complication_stay` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3636.13ms / 4529t / hit)` |
| `CLM-1897` | `multi_doc_inconsistent_values` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 5171.99ms / 4820t / hit)` |
| `CLM-1898` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3044.93ms / 4218t / hit)` |
| `CLM-1901` | `co_payment_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 4237.04ms / 4727t / hit)` |
| `CLM-1903` | `human_review_required` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3156.41ms / 4442t / hit)` |
| `CLM-1904` | `multi_doc_inconsistent_values` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 5461.93ms / 4797t / hit)` |
| `CLM-1905` | `zero_payable_claim` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2677.64ms / 4296t / hit)` |
| `CLM-1906` | `missing_policy_schedule` | `scanned, missing=policy_schedule` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2357.66ms / 3867t / hit)` |
| `CLM-1907` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3452.97ms / 4242t / hit)` |
| `CLM-1908` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3496.36ms / 4267t / hit)` |
| `CLM-1910` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2568.55ms / 4212t / hit)` |
| `CLM-1911` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2838.36ms / 4329t / hit)` |
| `CLM-1913` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3069.1ms / 4116t / hit)` |
| `CLM-1915` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3324.33ms / 4298t / hit)` |
| `CLM-1918` | `surgical_complication_stay` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4301.93ms / 4768t / hit)` |
| `CLM-1919` | `co_payment_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3671.11ms / 4186t / hit)` |
| `CLM-1920` | `multi_diagnosis_multi_procedure` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3154.73ms / 4508t / hit)` |
| `CLM-1921` | `surgical_complication_stay` | `multipage` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 2847.33ms / 4374t / hit)` |
| `CLM-1922` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3177.83ms / 4344t / hit)` |
| `CLM-1923` | `human_review_required` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2938.93ms / 4406t / hit)` |
| `CLM-1924` | `unrecognized_medical_codes` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 5019.49ms / 4784t / hit)` |
| `CLM-1926` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4892.77ms / 4881t / hit)` |
| `CLM-1927` | `inconsistent_diagnosis` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3676.66ms / 4461t / hit)` |
| `CLM-1928` | `mismatched_identifiers` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3660.78ms / 4642t / hit)` |
| `CLM-1929` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2958.27ms / 4204t / hit)` |
| `CLM-1932` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 3251.43ms / 4296t / hit)` |
| `CLM-1933` | `missing_policy_information` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2545.34ms / 4387t / hit)` |
| `CLM-1935` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2745.99ms / 4141t / hit)` |
| `CLM-1936` | `multi_diagnosis_multi_procedure` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 5312.53ms / 4504t / hit)` |
| `CLM-1937` | `complete_valid_long_stay` | `multipage` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2808.87ms / 4349t / hit)` |
| `CLM-1938` | `suspicious_claim_patterns` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3645.57ms / 4480t / hit)` |
| `CLM-1939` | `missing_hospital_bill` | `scanned, missing=hospital_bill` | `cls=4/4, miss=True, null_v=3` | `cls=4/4, miss=True, dup=True, inc=False (0 / 3451.45ms / 3713t / hit)` |
| `CLM-1941` | `duplicate_procedures` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3395.71ms / 4540t / hit)` |
| `CLM-1945` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 16070.2ms / 4705t / hit)` |
| `CLM-1947` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3944.25ms / 4611t / hit)` |
| `CLM-1948` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3601.26ms / 4521t / hit)` |
| `CLM-1949` | `missing_hospital_bill` | `scanned, missing=hospital_bill` | `cls=4/4, miss=True, null_v=3` | `cls=4/4, miss=True, dup=True, inc=True (0 / 2678.36ms / 3510t / hit)` |
| `CLM-1951` | `duplicate_claim_attempt` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3402.65ms / 4241t / hit)` |
| `CLM-1952` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3484.74ms / 4361t / hit)` |
| `CLM-1953` | `complete_valid_long_stay` | `multipage` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2896.11ms / 4483t / hit)` |
| `CLM-1956` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2131.66ms / 4374t / hit)` |
| `CLM-1957` | `complete_valid_long_stay` | `multipage` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3725.05ms / 4376t / hit)` |
| `CLM-1958` | `missing_policy_information` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3685.39ms / 4070t / hit)` |
| `CLM-1960` | `deductible_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=0, miss=1) (0 / 4151.64ms / 4725t / hit)` |
| `CLM-1961` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2745.76ms / 4298t / hit)` |
| `CLM-1962` | `deductible_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3764.05ms / 4759t / hit)` |
| `CLM-1963` | `missing_discharge_summary` | `scanned, missing=discharge_summary` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4407.38ms / 4285t / hit)` |
| `CLM-1964` | `mismatched_identifiers` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 4860.16ms / 4699t / hit)` |
| `CLM-1965` | `complete_valid_long_stay` | `multipage, scanned` | `exact=False (inv=1, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 3609.8ms / 4684t / hit)` |
| `CLM-1967` | `complete_valid_long_stay` | `multipage` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2700.01ms / 4304t / hit)` |
| `CLM-1969` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2821.01ms / 4204t / hit)` |
| `CLM-1970` | `operational_failure_simulation` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2640.25ms / 4235t / hit)` |
| `CLM-1971` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3158.27ms / 4353t / hit)` |
| `CLM-1972` | `co_payment_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3608.64ms / 4493t / hit)` |
| `CLM-1975` | `inconsistent_diagnosis` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 2106.31ms / 4466t / hit)` |
| `CLM-1976` | `complete_valid_long_stay` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3445.02ms / 4626t / hit)` |
| `CLM-1978` | `incorrect_bill_totals` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3163.7ms / 4414t / hit)` |
| `CLM-1980` | `complete_valid_long_stay` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4337.04ms / 4440t / hit)` |
| `CLM-1981` | `duplicate_claim_attempt` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2960.25ms / 4739t / hit)` |
| `CLM-1982` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2801.89ms / 4191t / hit)` |
| `CLM-1983` | `surgical_complication_stay` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2984.25ms / 4471t / hit)` |
| `CLM-1984` | `human_review_required` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 4113.01ms / 4701t / hit)` |
| `CLM-1985` | `disease_sublimit_capped` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3576.01ms / 4288t / hit)` |
| `CLM-1986` | `operational_failure_simulation` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4494.22ms / 4669t / hit)` |
| `CLM-1987` | `non_covered_procedure_exclusion` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3099.4ms / 4296t / hit)` |
| `CLM-1988` | `duplicate_claim_attempt` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3864.88ms / 4632t / hit)` |
| `CLM-1991` | `complete_valid_long_stay` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2060.26ms / 4462t / hit)` |
| `CLM-1992` | `missing_or_unreadable_amounts` | `scanned, obscured` | `cls=5/5, miss=True, null_v=1` | `cls=5/5, miss=True, dup=True, inc=True (1 / 4006.88ms / 4730t / hit)` |
| `CLM-1993` | `incorrect_bill_totals` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3881.62ms / 4598t / hit)` |
| `CLM-1998` | `missing_policy_information` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3049.54ms / 4699t / hit)` |
| `CLM-1999` | `multi_diagnosis_multi_procedure` | `multipage` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3479.39ms / 4675t / hit)` |
| `CLM-2000` | `unrecognized_medical_codes` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2794.32ms / 4179t / hit)` |
| `CLM-2002` | `insufficient_sum_insured` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3798.56ms / 4490t / hit)` |
| `CLM-2003` | `duplicate_bill` | `scanned` | `cls=6/6, miss=True, null_v=0` | `cls=6/6, miss=True, dup=True, inc=False (0 / 4066.7ms / 5188t / hit)` |
| `CLM-2004` | `inconsistent_diagnosis` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 4213.9ms / 4629t / hit)` |
| `CLM-2005` | `missing_policy_schedule` | `scanned, missing=policy_schedule` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3248.78ms / 3960t / hit)` |
| `CLM-2006` | `deductible_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4701.98ms / 4632t / hit)` |
| `CLM-2008` | `duplicate_bill` | `scanned` | `cls=6/6, miss=True, null_v=0` | `cls=6/6, miss=True, dup=True, inc=True (0 / 6673.89ms / 5318t / hit)` |
| `CLM-2009` | `incorrect_bill_totals` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 4227.71ms / 4622t / hit)` |
| `CLM-2011` | `policy_expired` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3508.89ms / 4527t / hit)` |
| `CLM-2012` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 3167.01ms / 4383t / hit)` |
| `CLM-2014` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=0, miss=1) (0 / 3152.44ms / 4440t / hit)` |
| `CLM-2015` | `missing_policy_information` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2922.79ms / 4243t / hit)` |
| `CLM-2016` | `degraded_scan_ocr_challenge` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3375.03ms / 4341t / hit)` |
| `CLM-2018` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3634.45ms / 4538t / hit)` |
| `CLM-2019` | `multi_restriction_compound` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4009.68ms / 4299t / hit)` |
| `CLM-2022` | `insufficient_sum_insured` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3146.32ms / 4234t / hit)` |
| `CLM-2024` | `policy_expired` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 5660.09ms / 4412t / hit)` |
| `CLM-2026` | `duplicate_claim_attempt` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3144.15ms / 4308t / hit)` |
| `CLM-2027` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3940.11ms / 4312t / hit)` |
| `CLM-2030` | `multi_diagnosis_multi_procedure` | `multipage, scanned` | `exact=False (inv=1, null_v=0)` | `exact=False (inv=0, miss=1) (0 / 6680.92ms / 5302t / hit)` |
| `CLM-2033` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3101.28ms / 4453t / hit)` |
| `CLM-2034` | `suspicious_claim_patterns` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 6274.21ms / 4366t / hit)` |
| `CLM-2035` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3577.23ms / 4060t / hit)` |
| `CLM-2038` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3287.78ms / 4179t / hit)` |
| `CLM-2041` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 7193.37ms / 4450t / hit)` |
| `CLM-2042` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 7270.05ms / 4544t / hit)` |
| `CLM-2045` | `zero_payable_claim` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2691.48ms / 4168t / hit)` |
| `CLM-2046` | `missing_policy_information` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 6755.93ms / 4449t / hit)` |
| `CLM-2047` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3482.92ms / 4343t / hit)` |
| `CLM-2048` | `deductible_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3963.01ms / 4541t / hit)` |
| `CLM-2050` | `non_covered_procedure_exclusion` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3813.19ms / 4496t / hit)` |
| `CLM-2051` | `degraded_scan_ocr_challenge` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3182.53ms / 4357t / hit)` |
| `CLM-2052` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3236.67ms / 4218t / hit)` |
| `CLM-2054` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3670.7ms / 4309t / hit)` |
| `CLM-2057` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3986.52ms / 4454t / hit)` |
| `CLM-2058` | `unusually_high_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3128.51ms / 4151t / hit)` |
| `CLM-2059` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 2877.66ms / 4222t / hit)` |
| `CLM-2060` | `disease_sublimit_capped` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3045.74ms / 4315t / hit)` |
| `CLM-2061` | `missing_or_unreadable_amounts` | `scanned, obscured` | `cls=5/5, miss=True, null_v=2` | `cls=5/5, miss=True, dup=True, inc=False (1 / 3515.27ms / 4501t / hit)` |
| `CLM-2062` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3325.5ms / 4312t / hit)` |
| `CLM-2064` | `unrecognized_medical_codes` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3083.32ms / 4183t / hit)` |
| `CLM-2065` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3105.76ms / 4299t / hit)` |
| `CLM-2068` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3357.61ms / 4580t / hit)` |
| `CLM-2074` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3630.21ms / 4605t / hit)` |
| `CLM-2076` | `deductible_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3298.54ms / 4202t / hit)` |
| `CLM-2077` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 3624.77ms / 4684t / hit)` |
| `CLM-2079` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3264.12ms / 4180t / hit)` |
| `CLM-2081` | `waiting_period_violation` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2978.72ms / 4278t / hit)` |
| `CLM-2083` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3470.04ms / 4525t / hit)` |
| `CLM-2084` | `multi_restriction_compound` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3205.78ms / 4293t / hit)` |
| `CLM-2085` | `insufficient_sum_insured` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3517.27ms / 4298t / hit)` |
| `CLM-2086` | `missing_or_unreadable_amounts` | `scanned, obscured` | `cls=5/5, miss=True, null_v=2` | `cls=5/5, miss=True, dup=True, inc=True (0 / 6215.74ms / 4899t / hit)` |
| `CLM-2087` | `waiting_period_violation` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3840.71ms / 4360t / hit)` |
| `CLM-2088` | `human_review_required` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3646.75ms / 4147t / hit)` |
| `CLM-2090` | `multi_diagnosis_multi_procedure` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4453.39ms / 4456t / hit)` |
| `CLM-2091` | `complete_valid_emergency` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3448.95ms / 4255t / hit)` |
| `CLM-2094` | `degraded_scan_ocr_challenge` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2981.47ms / 4188t / hit)` |
| `CLM-2095` | `missing_or_unreadable_amounts` | `scanned, obscured` | `cls=5/5, miss=True, null_v=1` | `cls=5/5, miss=True, dup=True, inc=False (1 / 4783.61ms / 4981t / hit)` |
| `CLM-2096` | `non_covered_procedure_exclusion` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3024.57ms / 4246t / hit)` |
| `CLM-2097` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 6111.3ms / 4677t / hit)` |
| `CLM-2098` | `waiting_period_violation` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3344.12ms / 4296t / hit)` |
| `CLM-2101` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3332.73ms / 4359t / hit)` |
| `CLM-2102` | `multi_restriction_compound` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3057.21ms / 4310t / hit)` |
| `CLM-2104` | `unusually_high_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3416.17ms / 4133t / hit)` |
| `CLM-2105` | `complete_valid_long_stay` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3507.29ms / 4517t / hit)` |
| `CLM-2109` | `duplicate_bill` | `scanned` | `cls=6/6, miss=True, null_v=0` | `cls=6/6, miss=True, dup=True, inc=False (0 / 3394.79ms / 5127t / hit)` |
| `CLM-2112` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3886.49ms / 4424t / hit)` |
| `CLM-2113` | `missing_or_unreadable_amounts` | `scanned, obscured` | `cls=5/5, miss=True, null_v=2` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3800.3ms / 4647t / hit)` |
| `CLM-2114` | `missing_or_unreadable_amounts` | `scanned, obscured` | `cls=5/5, miss=True, null_v=2` | `cls=5/5, miss=True, dup=True, inc=True (0 / 4394.9ms / 4831t / hit)` |
| `CLM-2115` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 4232.09ms / 4546t / hit)` |
| `CLM-2117` | `missing_policy_information` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4945.82ms / 4418t / hit)` |
| `CLM-2122` | `icu_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 6482.52ms / 4715t / hit)` |
| `CLM-2126` | `policy_expired` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3392.6ms / 4515t / hit)` |
| `CLM-2129` | `duplicate_bill` | `scanned` | `cls=6/6, miss=True, null_v=0` | `cls=6/6, miss=True, dup=True, inc=False (0 / 3408.93ms / 5096t / hit)` |
| `CLM-2131` | `complete_valid_planned_surgery` | `scanned` | `exact=False (inv=1, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3269.96ms / 4351t / hit)` |
| `CLM-2132` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3012.15ms / 4311t / hit)` |
| `CLM-2133` | `operational_failure_simulation` | `scanned, obscured` | `cls=5/5, miss=True, null_v=2` | `cls=5/5, miss=True, dup=True, inc=False (0 / 3517.78ms / 4672t / hit)` |
| `CLM-2136` | `complete_valid_long_stay` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 7376.88ms / 4414t / hit)` |
| `CLM-2137` | `inconsistent_diagnosis` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3344.03ms / 4474t / hit)` |
| `CLM-2142` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4982.35ms / 4531t / hit)` |
| `CLM-2144` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 6750.19ms / 4533t / hit)` |
| `CLM-2145` | `multi_restriction_compound` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3124.59ms / 4162t / hit)` |
| `CLM-2148` | `unusually_high_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 3009.63ms / 4252t / hit)` |
| `CLM-2151` | `multi_diagnosis_multi_procedure` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 7970.81ms / 4500t / hit)` |
| `CLM-2154` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 8828.63ms / 4325t / hit)` |
| `CLM-2157` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3230.14ms / 4497t / hit)` |
| `CLM-2160` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3283.67ms / 4436t / hit)` |
| `CLM-2161` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2647.16ms / 4182t / hit)` |
| `CLM-2162` | `complete_valid_routine` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2945.5ms / 4203t / hit)` |
| `CLM-2163` | `multi_diagnosis_multi_procedure` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=1, miss=0) (0 / 2799.49ms / 4414t / hit)` |
| `CLM-2164` | `unusually_high_billing` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2736.74ms / 4161t / hit)` |
| `CLM-2169` | `multi_diagnosis_multi_procedure` | `multipage` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 1943.02ms / 4550t / hit)` |
| `CLM-2170` | `degraded_scan_ocr_challenge` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3114.78ms / 4304t / hit)` |
| `CLM-2171` | `icu_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3517.1ms / 4458t / hit)` |
| `CLM-2173` | `waiting_period_violation` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 6247.64ms / 4345t / hit)` |
| `CLM-2182` | `excluded_consumables` | `scanned` | `exact=False (inv=1, null_v=0)` | `exact=False (inv=0, miss=1) (0 / 3284.18ms / 4440t / hit)` |
| `CLM-2183` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2548.73ms / 4067t / hit)` |
| `CLM-2185` | `deductible_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2802.32ms / 4212t / hit)` |
| `CLM-2189` | `multi_restriction_compound` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 5506.58ms / 4768t / hit)` |
| `CLM-2190` | `waiting_period_violation` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3052.53ms / 4255t / hit)` |
| `CLM-2193` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3275.62ms / 4317t / hit)` |
| `CLM-2195` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3544.36ms / 4375t / hit)` |
| `CLM-2196` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3304.01ms / 4483t / hit)` |
| `CLM-2202` | `complete_valid_planned_surgery` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3529.68ms / 4395t / hit)` |
| `CLM-2206` | `disease_sublimit_capped` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3865.11ms / 4535t / hit)` |
| `CLM-2208` | `degraded_scan_ocr_challenge` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2253.72ms / 4460t / hit)` |
| `CLM-2211` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3570.85ms / 4374t / hit)` |
| `CLM-2217` | `disease_sublimit_capped` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3599.27ms / 4290t / hit)` |
| `CLM-2218` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3228.13ms / 4208t / hit)` |
| `CLM-2227` | `multi_diagnosis_multi_procedure` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2713.1ms / 4413t / hit)` |
| `CLM-2231` | `missing_or_unreadable_amounts` | `scanned, obscured` | `cls=5/5, miss=True, null_v=2` | `cls=5/5, miss=True, dup=True, inc=True (1 / 3926.52ms / 4666t / hit)` |
| `CLM-2237` | `degraded_scan_ocr_challenge` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2264.33ms / 4391t / hit)` |
| `CLM-2241` | `multi_diagnosis_multi_procedure` | `multipage` | `exact=False (inv=1, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3455.18ms / 4646t / hit)` |
| `CLM-2242` | `multi_diagnosis_multi_procedure` | `multipage, scanned` | `exact=False (inv=1, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2869.43ms / 4425t / hit)` |
| `CLM-2246` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3106.25ms / 4333t / hit)` |
| `CLM-2252` | `human_review_required` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4141.51ms / 4594t / hit)` |
| `CLM-2256` | `human_review_required` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3766.49ms / 4251t / hit)` |
| `CLM-2259` | `degraded_scan_ocr_challenge` | `scanned` | `exact=False (inv=1, null_v=0)` | `exact=False (inv=0, miss=1) (0 / 5084.97ms / 4834t / hit)` |
| `CLM-2261` | `degraded_scan_ocr_challenge` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3260.38ms / 4167t / hit)` |
| `CLM-2267` | `disease_sublimit_capped` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2995.87ms / 4366t / hit)` |
| `CLM-2271` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 11562.22ms / 4488t / hit)` |
| `CLM-2282` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 9878.0ms / 4785t / hit)` |
| `CLM-2283` | `icu_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4367.9ms / 4720t / hit)` |
| `CLM-2331` | `multi_restriction_compound` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 3385.38ms / 4481t / hit)` |
| `CLM-2382` | `multi_restriction_compound` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 4602.14ms / 4733t / hit)` |

## 6. Forensic Diagnostic Findings (`30` entries)

- **`openai/gpt-oss-120b` Hallucination / Null-Preservation Finding (`CLM-0176`, `missing_or_unreadable_amounts`):** `ungrounded=[]`, `obscured_filled=['doctor_nursing']`, `uncertainties=['Medicines subtotal unreadable', 'Medical consumables subtotal unreadable', 'Grand total unreadable']`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-0177`, `excluded_consumables`):** `['hospital_name']` -> `{'hospital_name': 'Aravalli City Care'}`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-0210`, `human_review_required`):** `['diagnosis_codes']` -> `{'diagnosis_codes': ['121.4']}`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-1700`, `duplicate_procedures`):** `['diagnosis_codes']` -> `{'diagnosis_codes': ['I21.4', '121.4']}`.
- **Deterministic Baseline Miss (`CLM-1807`, `multi_diagnosis_multi_procedure`):** invalid `['diagnosis_codes']`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-1824`, `invalid_policy_number`):** `['hospital_name']` -> `{'hospital_name': 'Sahyadri Multispecialty'}`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-1893`, `complete_valid_emergency`):** `['diagnosis_codes']` -> `{'diagnosis_codes': ['I21.4', '121.4']}`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-1901`, `co_payment_applicable`):** `['diagnosis_codes']` -> `{'diagnosis_codes': ['121.4', 'I21.4']}`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-1921`, `surgical_complication_stay`):** `['hospital_name']` -> `{'hospital_name': 'Deccan Medicity & Trauma'}`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-1924`, `unrecognized_medical_codes`):** `['diagnosis_codes']` -> `{'diagnosis_codes': ['Z99.98X', '299.98X']}`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-1932`, `complete_valid_routine`):** `['hospital_name']` -> `{'hospital_name': 'Deccan Medicity & Trauma'}`.
- **Deterministic Baseline Miss (`CLM-1965`, `complete_valid_long_stay`):** invalid `['printed_bill_total']`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-1965`, `complete_valid_long_stay`):** `['hospital_name']` -> `{'hospital_name': 'Deccan Medicity & Trauma'}`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-1984`, `human_review_required`):** `['diagnosis_codes']` -> `{'diagnosis_codes': ['I21.4', '121.4']}`.
- **`openai/gpt-oss-120b` Hallucination / Null-Preservation Finding (`CLM-1992`, `missing_or_unreadable_amounts`):** `ungrounded=[]`, `obscured_filled=['consumables']`, `uncertainties=['Hospital bill GRAND TOTAL unreadable', 'ICD-10 code garbled in hospital bill']`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-2012`, `complete_valid_emergency`):** `['hospital_name']` -> `{'hospital_name': 'Hooghly Heritage Nursing'}`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-2024`, `policy_expired`):** `['hospital_name']` -> `{'hospital_name': 'Deccan Medicity & Trauma'}`.
- **Deterministic Baseline Miss (`CLM-2030`, `multi_diagnosis_multi_procedure`):** invalid `['diagnosis_codes']`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-2059`, `complete_valid_emergency`):** `['hospital_name']` -> `{'hospital_name': 'Sahyadri Multispecialty'}`.
- **`openai/gpt-oss-120b` Hallucination / Null-Preservation Finding (`CLM-2061`, `missing_or_unreadable_amounts`):** `ungrounded=[]`, `obscured_filled=['consumables']`, `uncertainties=['Printed bill total not readable in hospital bill']`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-2077`, `excluded_consumables`):** `['diagnosis_codes']` -> `{'diagnosis_codes': ['I21.4', '121.4']}`.
- **`openai/gpt-oss-120b` Hallucination / Null-Preservation Finding (`CLM-2095`, `missing_or_unreadable_amounts`):** `ungrounded=[]`, `obscured_filled=['consumables']`, `uncertainties=['Grand total line unreadable in hospital_bill']`.
- **Deterministic Baseline Miss (`CLM-2131`, `complete_valid_planned_surgery`):** invalid `['policy_id']`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-2148`, `unusually_high_billing`):** `['hospital_name']` -> `{'hospital_name': 'Sahyadri Multispecialty'}`.
- **`openai/gpt-oss-120b` Invalid Value (`CLM-2163`, `multi_diagnosis_multi_procedure`):** `['hospital_name']` -> `{'hospital_name': 'Hooghly Heritage Nursing'}`.
- **Deterministic Baseline Miss (`CLM-2182`, `excluded_consumables`):** invalid `['policy_id']`.
- **`openai/gpt-oss-120b` Hallucination / Null-Preservation Finding (`CLM-2231`, `missing_or_unreadable_amounts`):** `ungrounded=[]`, `obscured_filled=['consumables']`, `uncertainties=['Printed bill total unreadable in hospital bill']`.
- **Deterministic Baseline Miss (`CLM-2241`, `multi_diagnosis_multi_procedure`):** invalid `['diagnosis_codes']`.
- **Deterministic Baseline Miss (`CLM-2242`, `multi_diagnosis_multi_procedure`):** invalid `['diagnosis_codes']`.
- **Deterministic Baseline Miss (`CLM-2259`, `degraded_scan_ocr_challenge`):** invalid `['hospital_name']`.

## 7. Summary & Production Readiness Gate

**Evaluated Model:** **`openai/gpt-oss-120b`**

- **Evaluated Cohort Coverage:** `299/299` claims evaluated (`0` pending, `0` new live API calls, `299` cache hits).
- **Matched Comparison vs Deterministic Tesseract (`299` claims):** `openai/gpt-oss-120b` achieved `0.9927` 14-field accuracy (exact `0.8983`, schema validity `100.0%`) vs Tesseract `0.997` (exact `0.9576`).
- **Null Preservation & Hallucinations:** `null_preservation_rate=0.9153` (`54/59` slots), `ungrounded_hallucination_field_events=0`, `obscured_fill_violations=5`.
- **Latency, Tokens & Estimated Cost:** mean latency `3691.29 ms`, p95 `6482.52 ms`, total tokens `1,314,713`, estimated cost `$0.579246` USD.
- **Production Isolation Preserved:** Existing production executors (`executors.py`, `financials.py`, `document_executor.py`, `runner.py`) remain untouched pending explicit user review of this evaluation report.
