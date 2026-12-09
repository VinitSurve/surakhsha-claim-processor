# Phase 3 Dataset Audit & 56-Case Construction Report

## 1. Existing 250-Claim Dataset & C-7781 Audit Summary
- **Existing corpus:** `250` synthetic claims (`175` train `CLM-0001..0175`, `37` validation `CLM-0176..0212`, `38` test `CLM-0213..0250`) + `1` preserved case study `C-7781`. Zero split overlap by `claim_id`, `patient_id`, or `policy_id`.
- **Structural & circularity risks identified:**
  1. Zero sum-insured capping/exhaustion cases (`0/251` claims with `sum_insured_cap_deduction > 0`).
  2. Zero active non-consumable policy-exclusion deductions (`0/251` claims with `other_exclusions_deduction > 0`).
  3. Zero multi-deduction cases in the 250 primary corpus (only `C-7781` combines `>= 2` deduction types).
  4. Missing boundary tests: zero narrow room-rent overshoot (`0 < excess <= 500`), zero `100%` co-payment, zero `remaining_sum_insured`, zero `discharge_date < admission_date` or intra-doc `stay_days` paradoxes, zero `<8` line-item arithmetic tests, zero ambiguous policy clauses, and zero diagnosis–procedure semantic mismatch.
  5. Ground-truth generator (`scripts/build_dataset.py`) and validator (`scripts/validate_dataset.py`) re-encode the same simplified payout formula assumptions as `src/suraksha_claim_processor/financials.py`.

## 2. Re-Audited Legacy Anomalies Preserved Without Overwriting Originals

| Claim ID | Original Scenario | Legacy GT Anomaly Flagged | Independent Re-Audit Resolution |
|---|---|---|---|
| `CLM-0176` | `missing_or_unreadable_amounts` | Legacy annotation left ground_truth_outcome.consistency_issues=[], whereas hospital bill scan is intentionally obscured (obscured_amounts_scan) and ingestion emits unreadable_bill_amounts. | Flagged unreadable_amounts=True and explicit consistency issue unreadable_bill_amounts. |
| `CLM-0242` | `missing_or_unreadable_amounts` | Legacy annotation left ground_truth_outcome.consistency_issues=[], whereas hospital bill scan is obscured (obscured_amounts_scan) and ingestion emits unreadable_bill_amounts. | Flagged unreadable_amounts=True and explicit consistency issue unreadable_bill_amounts. |
| `CLM-0183` | `duplicate_procedures` | Legacy annotation left ground_truth_outcome.consistency_issues=[], even though line items contain a repeated procedure entry (is_duplicate=True) triggering duplicate_procedure_line_item. | Added duplicate_procedure_line_item in independent evidence_spec while preserving original claim file. |
| `CLM-0234` | `duplicate_procedures` | Legacy annotation left ground_truth_outcome.consistency_issues=[], even though line items contain a repeated procedure entry (is_duplicate=True) triggering duplicate_procedure_line_item. | Added duplicate_procedure_line_item in independent evidence_spec while preserving original claim file. |
| `CLM-0196` | `unusually_high_billing` | Legacy GT labels fraud_risk_level='high' for unusually_high_billing, while FraudScoreExecutor only scores 0.45 ('medium' < 0.55 high threshold) when consumables ratio <=30% and amounts are non-round. | Independent oracle computes 0.45 ('medium') under the documented scoring thresholds; legacy GT 'high' mismatch is flagged in legacy_audit_note. |
| `CLM-0215` | `unusually_high_billing` | Legacy GT labels fraud_risk_level='high' for unusually_high_billing, while FraudScoreExecutor scores 0.45 ('medium' < 0.55 high threshold) when consumables ratio <=30% and amounts are non-round. | Independent oracle computes 0.45 ('medium') under the documented scoring thresholds; legacy GT 'high' mismatch is flagged in legacy_audit_note. |

## 3. Phase 3 Independent 56-Case Evaluation Suite Composition
- **Total cases:** `56` (`16` re-audited PDF-backed existing cases from `case_study`/`validation`/`test` + `40` independent structured `EVAL-P3-001..040` cases).
- **Train split leakage:** `0` cases from `train` (`CLM-0001..0175`).

### Category Breakdown

| Category | Case Count |
|---|---:|
| `ambiguous_policy_clauses` | 3 |
| `cases_requiring_human_review` | 6 |
| `co_payment_calculations` | 4 |
| `conflicting_invoice_amounts` | 3 |
| `correctly_payable_claims` | 3 |
| `date_inconsistencies` | 3 |
| `duplicate_bills` | 2 |
| `fraud_indicators` | 5 |
| `medical_code_inconsistencies` | 2 |
| `missing_mandatory_documents` | 2 |
| `non_payable_consumables` | 5 |
| `policy_exclusions` | 4 |
| `proportional_deductions` | 3 |
| `room_rent_limit_violations` | 6 |
| `sum_insured_exhaustion` | 5 |

### Ground-Truth Outcome Distribution

| Expected Outcome | Count |
|---|---:|
| `APPROVED` | 11 |
| `APPROVED_WITH_DEDUCTIONS` | 16 |
| `ESCALATE_HUMAN_REVIEW` | 23 |
| `HOLD_MISSING_DOCUMENTS` | 2 |
| `REJECTED` | 4 |
