# Expanded Synthetic Dataset Schema & Executor Field Mapping (`v2.0`)

Schema file: [expanded_claim.schema.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/manifests/expanded_claim.schema.json).

## 1. Synthetic Provenance & Separation Guarantees

Every newly generated record (`CLM-0251`–`CLM-2500`) stores mandatory provenance fields:
- `is_synthetic`: `true` (`const: true` in JSON Schema)
- `data_origin`: `"SYNTHETIC_GENERATED_SURAKSHA_EXPANDED"`
- `batch_id`: `"BATCH-01"` through `"BATCH-09"`
- `patient_group_id`: `"FAM-{DEV|VAL|HEL}-XXXX"` ensuring related claims stay in the same split
- `seed`: deterministic integer seed (`20261214 + claim_num * 37`)

Every PDF carries visible **`SYNTHETIC - FICTIONAL EVALUATION DOCUMENT`** headers and footers across `15` fictional hospitals (`HOSP-01`–`HOSP-15`), `10` Indian clinical templates (`SYNTHETIC_CONDITIONS`), `5` valid comorbidity ICD-10 codes, `4` INR currency styles, `4` date styles, and `6` layout templates.

## 2. Canonical Document Packet vs Supplemental `extras/` Structure

To preserve seamless evaluation with Suraksha's `ClaimPipelineRunner` (`Path(documents_dir).glob("*.pdf")` inside [ingestion.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py)) without triggering false `duplicate_documents` alerts:

- **Canonical Packet Root (`documents/<split>/<claim_id>/`):**
  1. `{cid}_claim_form.pdf`
  2. `{cid}_hospital_bill.pdf` (`1`–`2` pages; duplicated as `{cid}_hospital_bill_duplicate.pdf` only in `duplicate_bill`)
  3. `{cid}_discharge_summary.pdf`
  4. `{cid}_prescription_or_lab.pdf`
  5. `{cid}_policy_schedule.pdf`
- **Supplemental Section 5 Artifacts (`documents/<split>/<claim_id>/extras/`):** Generated for `40%` of claims (`900` claims × `4` = `3,600` PDFs):
  - `{cid}_preauth_request.pdf`
  - `{cid}_admission_note.pdf`
  - `{cid}_room_icu_charges.pdf`
  - `{cid}_settlement_statement.pdf`

## 3. Core Field & Executor Compatibility Mapping

| Domain | Schema Path | Downstream Consumer Executor | Independent Decimal Ground Truth Field |
|---|---|---|---|
| Claim & Dates | `claim_id`, `admission.{admission_date, discharge_date, stay_days}` | `DocumentExtractionExecutor`, `PolicyCheckExecutor`, `PayoutCalculatorExecutor` | `financial_reconciliation.room_rent_total`, consistency checks |
| Patient & Identity | `patient.patient_id` (`PAT-1301..PAT-3800`), `hospital.hospital_name` | `DocumentExtractionExecutor`, `FraudScoreExecutor` | `consistency_issues` (`patient_id_mismatch`, `hospital_name_mismatch`) |
| Policy Contract | `policy.{policy_id, policy_status, sum_insured, prior_utilized_sum_insured, room_rent_limit, co_payment_pct, deductible, disease_sublimit, consumables_covered, waiting_period_violated, exclusions}` | `PolicyCheckExecutor`, `PayoutCalculatorExecutor` *(extended deductible/sublimit/ICU/waiting fields tracked separately from `src/`)* | `room_rent_excess_deduction`, `proportionate_deduction`, `excluded_consumables_deduction`, `deductible_deduction`, `disease_sublimit_deduction`, `sum_insured_cap_deduction`, `co_payment_deduction`, `expected_payout` |
| Clinical & Medical | `clinical.{diagnosis_codes, procedure_codes, medications, lab_tests}` | `MedicalCodeCheckExecutor`, `FraudScoreExecutor` | `expected_executor_outcomes.medical_code_check_valid`, `medical_unrecognized_codes` |
| Billing & Line Items | `billing.{room_rent_per_day, room_rent_total, doctor_nursing, medicines, consumables, line_items_total, printed_bill_total, line_items}` | `DocumentExtractionExecutor`, `FraudScoreExecutor`, `PayoutCalculatorExecutor` | `reconciled_line_items_total`, `expected_eligible_amount`, `net_calculated_payout` |
| Fraud Signals | `expected_executor_outcomes.{fraud_risk_level, fraud_indicators, confirmed_fraud}` | `FraudScoreExecutor` (`confirmed_fraud` always `false`) | Never asserts confirmed fraud automatically |
| Human Authority | `pipeline_workflow_status`, `expected_benchmark_outcome`, `expected_human_decision` | `ClaimPipelineRunner`, `HumanDecisionAuditLog` | `PENDING_HUMAN_DECISION` preserved across all automated stages |
