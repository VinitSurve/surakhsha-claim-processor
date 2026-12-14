# Phase 5: Suraksha Field Compatibility Matrix (`37` Schema Fields)

Full JSON machine-readable version: [field_compatibility_matrix.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/manifests/field_compatibility_matrix.json).

Legend: **DIRECT** = natively present in standardized machine field; **DERIVED** = computable reliably from present fields; **PARTIAL** = inconsistently populated, aggregated, or embedded in prose; **STRUCTURAL_SPEC_ONLY** = schema profile exists without public records; **ABSENT** = missing at source.

## 1. Claim Metadata Fields (`7`)

| Suraksha Field | Suraksha Executor / Ingestion Expectation | IIB / IRDAI `F15A+B+C` | NHA / PM-JAY / NHCX FHIR R4 | CIO Ombudsman Compendiums |
|---|---|---|---|---|
| `claim_id` | Required string (`ingestion.py`, pipeline key) | **DIRECT** (`F-15c` Dict `150025` Claim Number) | **DIRECT** (`NHCX Claim.identifier` / PM-JAY case ID) | **DIRECT** (CIO Case No., post-dispute) |
| `policy_id` | Required string (`^SUR-HLT-\d{4}-\d{3,6}$` regex in `PolicyCheckExecutor`) | **DIRECT** (`F-15a`/`F-15c` Dict `150004`, insurer format) | **PARTIAL** (`Coverage.subscriberId` / PM-JAY ID) | **ABSENT** (Only policy name in prose) |
| `insurer_id` | Optional metadata / payer lookup | **DIRECT** (`F-15c` Dict `150002` Insurer Code & `150001` TPA Code) | **DIRECT** (`Organization` / payer code) | **DIRECT** (Respondent Insurer in heading) |
| `claim_type` | Cashless vs Reimbursement mode | **DIRECT** (`Cashless` / `Reimbursement` / `Cashless+Reimb` / `Benefit`) | **DIRECT** (PM-JAY cashless only / `Claim.use`) | **PARTIAL** (`~16%` mention cashless; mostly reimbursement disputes) |
| `admission_date` | Date consistency validation | **DIRECT** (`F-15c` Date of Admission) | **DIRECT** (`Claim.billablePeriod.start`) | **PARTIAL** (Inconsistently in prose) |
| `discharge_date` | Date consistency validation | **DIRECT** (`F-15c` Date of Discharge) | **DIRECT** (`Claim.billablePeriod.end`) | **PARTIAL** (Inconsistently in prose) |
| `stay_days` | Required int `>0` (`DocumentExtraction`, `PayoutCalculator`) | **DERIVED** (`discharge - admission`; LOS band reported) | **DERIVED** (`billablePeriod.end - start`) | **ABSENT / PROSE** (Rarely structured) |

## 2. Policy Coverage & Rule Fields (`9`)

| Suraksha Field | Suraksha Expectation | IIB / IRDAI `F15A+B+C` | NHA / PM-JAY / NHCX FHIR R4 | CIO Ombudsman Compendiums |
|---|---|---|---|---|
| `policy_status` | Required active status | **DERIVED** (From `F-15a` dates & cancellation flags) | **PARTIAL** (`Coverage.status`) | **PARTIAL** (Disputed when lapsed) |
| `policy_start_date` | Policy period check | **DIRECT** (`F-15a` Policy Start Date) | **DIRECT** (`Coverage.period.start`) | **PARTIAL** (Inception year cited for PED) |
| `policy_end_date` | Policy period check | **DIRECT** (`F-15a` Policy Expiry Date) | **DIRECT** (`Coverage.period.end`) | **ABSENT** |
| `sum_insured` | Required INR float cap | **DIRECT** (`F-15a`/`F-15b` Sum Insured) | **FIXED CAP** (`Rs. 5,00,000` family floater in PM-JAY) | **PARTIAL** (Cited when exhaustion/bonus disputed) |
| `room_rent_limit` | Required INR/day cap (proportionate cut trigger) | **ABSENT** (Not standardized as INR/day cap in `F15`) | **NOT APPLICABLE** (Bundled HBP tariff in PM-JAY; NHCX `InsurancePlan`) | **PARTIAL** (Cited in prose on Clause `1.2(c)` disputes only) |
| `co_payment_pct` | Required pct (`0-100`) | **ABSENT / NON-UNIFORM** | **NOT APPLICABLE IN PM-JAY** (`0%` co-pay) | **ABSENT / RARE** |
| `consumables_covered` | Required bool (excludes `consumables` if false) | **ABSENT** (Needs policy wording / rider text) | **BUNDLED IN HBP** (Not billed separately) | **ABSENT** |
| `exclusions` | List of excluded condition rules | **ABSENT** (Only post-hoc Reason Code `150047`) | **SCHEME HBP LIST** | **PARTIAL** (Clause numbers `4.1`, `4.8`, `4.10` in prose) |
| `waiting_periods` | Pre-existing / initial wait check | **DIRECT in `F-15b`** (`PED` declared & waiting period, Fact Book p. 3) | **NONE IN PM-JAY** | **PARTIAL** (`39.9%` mention PED / wait disputes) |

## 3. Medical Coding & Clinical Fields (`4`)

| Suraksha Field | Suraksha Expectation | IIB / IRDAI `F15A+B+C` | NHA / PM-JAY / NHCX FHIR R4 | CIO Ombudsman Compendiums |
|---|---|---|---|---|
| `diagnosis_codes` | Required list vs `VALID_ICD10_CODES` (`27` synthetic subset) | **DIRECT** (`F-15c` Dict `150027/150057` WHO ICD-10; caveat: insurer omissions noted in Fact Book p. 23) | **DIRECT** (`Condition.code` ICD-10 / SNOMED-CT) | **ABSENT** (`1` regex hit across `521` case blocks) |
| `procedure_codes` | Required list vs `VALID_PROCEDURE_CODES` (`25` synthetic subset) | **PARTIAL** (Non-uniform coding vs ICD-10-PCS) | **DIRECT** (PM-JAY **HBP 2022** `1,949` package procedure codes) | **ABSENT** (Prose description only) |
| `clinical_notes` | Clinical coherence check | **ABSENT** (Tabular only) | **STRUCTURAL_SPEC** (SGPGI `ICDS-R` real text requires IRB) | **PARTIAL** (Short factual treatment prose) |
| `discharge_summary` | Narrative extraction | **ABSENT** (No PDF/text) | **STRUCTURAL_SPEC** (NRCeS `DischargeSummaryRecord`) | **ABSENT** |

## 4. Financial & Settlement Fields (`9`)

| Suraksha Field | Suraksha Expectation | IIB / IRDAI `F15A+B+C` | NHA / PM-JAY / NHCX FHIR R4 | CIO Ombudsman Compendiums |
|---|---|---|---|---|
| `room_rent_per_day` | Required INR/day for proportionate deduction | **ABSENT** (`F-15c` `150036` is aggregate Room & Nursing total) | **ABSENT IN PM-JAY** (`Claim.item` optional in NHCX) | **ABSENT** (`1.5%` prose mentions only) |
| `doctor_nursing` | Required INR head | **PARTIAL** (`F-15c` `150037/150121` Surgery/Prof vs `150036` Room+Nursing) | **PARTIAL / BUNDLED** | **PARTIAL** (Deducted surgeon/anesthetist fees in select disputes) |
| `medicines` | Required INR pharmacy total | **DIRECT / GROUPED** (`F-15c` medicine/pharmacy subhead) | **PARTIAL / BUNDLED** | **ABSENT / RARE** |
| `consumables` | Required INR consumables total (`>30%` fraud trigger) | **ABSENT / MERGED** (Inside non-medical/other subheads) | **BUNDLED IN HBP** | **ABSENT** |
| `printed_bill_total` | Required INR bill sum (`bill_total_mismatch` check) | **PARTIAL** (`F-15c` `150035` Total Amount Claimed) | **PARTIAL** (`NHCX Claim.total`) | **PARTIAL** (`66.4%` mention INR claimed/billed amounts) |
| `claimed_amount` | Pre-adjudication billed ask | **DIRECT** (`F-15c` Dict `150035`) | **DIRECT** (HBP claimed / `Claim.total`) | **PARTIAL** (`66.4%` mention INR amounts) |
| `deducted_amount` | Computed deduction validation | **DERIVED** (`Total Claimed - Total Paid`) | **DERIVED** (`Claim.total - ClaimResponse.total`) | **PARTIAL** (`28.2%` mention deductions) |
| `settled_amount` | Ground-truth payout target | **DIRECT** (`F-15c` Dict `150044/150046` Total Claim Paid) | **DIRECT** (`ClaimResponse.total`) | **PARTIAL** (Settled / Ombudsman award Rs.) |
| `rejection_or_reduction_reason` | Outcome explainability | **DIRECT** (`F-15c` Dict `150047` Reason Code + `150049` Remarks) | **DIRECT** (`ClaimResponse.disposition` / adjudication) | **DIRECT** (Primary legal subject of every award) |

## 5. Supporting Document Artifacts (`8`)

| Suraksha Document / Field | Suraksha Expectation | IIB / IRDAI `F15A+B+C` | NHA / PM-JAY / NHCX FHIR R4 | CIO Ombudsman Compendiums |
|---|---|---|---|---|
| `claim_form.pdf` | Mandatory (`1/5`) | **ABSENT** | **STRUCTURAL_SPEC ONLY** | **ABSENT** |
| `hospital_bill.pdf` | Mandatory (`2/5`) | **ABSENT** | **STRUCTURAL_SPEC ONLY** | **ABSENT** |
| `discharge_summary.pdf` | Mandatory (`3/5`) | **ABSENT** | **STRUCTURAL_SPEC ONLY** | **ABSENT** |
| `prescription_or_lab.pdf` | Mandatory (`4/5`) | **ABSENT** | **STRUCTURAL_SPEC ONLY** | **ABSENT** |
| `policy_schedule.pdf` | Mandatory (`5/5`) | **ABSENT** | **ABSENT** (Public blank wordings only) | **ABSENT** |
| `query_letters` | Missing-doc / replan evidence | **ABSENT** | **SCHEMA ONLY** (`/v1/communication/request`) | **PARTIAL** (Prose dispute references) |
| `settlement_letters` | Deduction audit sheet | **ABSENT** | **SCHEMA ONLY** (`/v1/paymentnotice`, `ClaimResponse`) | **PARTIAL** (Award cites settlement sheet) |
| `bill_item_text` | Line-item duplicate fraud detection | **ABSENT** | **SCHEMA ONLY** (`Claim.item` text) | **ABSENT** |
