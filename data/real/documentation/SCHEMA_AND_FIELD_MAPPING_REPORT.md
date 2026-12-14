# Schema & Field-Mapping Report (CMS 2008 BSA Inpatient -> Suraksha Executors)

> [!IMPORTANT]
> **Structural Non-Equivalence Warning:** US Medicare Fee-for-Service (FFS) inpatient public use records (`USD`, prospective MS-DRG reimbursement) are fundamentally different from Indian cashless health insurance hospitalization claims (`INR`, itemized bills, room-rent sub-limits, co-payments, consumables exclusions, and PDF documents). Missing Suraksha fields are strictly left `null` / `NOT_EVALUABLE`.

---

## 1. Source Field-by-Field Mapping

| CMS Field Name | CMS Meaning & Unit | Raw Type | Suraksha Equivalent Field (if any) | Conversion Safe? | Notes & Limitations |
|---|---|---|---|---|---|
| `IP_CLM_ID` | Unique cryptographic Medicare claim identifier | `str` | `claim_id` | Yes (Identifier only) | Preserved verbatim (`IP-...`); unrelated to patient/beneficiary IDs. |
| `BENE_SEX_IDENT_CD` | Beneficiary sex (`1`=Male, `2`=Female) | `int` | `patient.gender` (`"M"`/`"F"`) | Safe (Metadata) | Demographic metadata only; unused by Suraksha payout/policy logic. |
| `BENE_AGE_CAT_CD` | Beneficiary age category (`1..6`, e.g. `65-69`, `85+`) | `int` | `patient.age` *(bucketed)* | Lossy / Coarsened | Exact integer age is removed by CMS HIPAA privacy rules. |
| `IP_CLM_BASE_DRG_CD` | Base DRG (`1..311`) collapsing MS-DRG severity tiers | `int` | Coarse substitute for `clinical.diagnosis_codes` | **Partial Crosswalk Gap** | Maps to CMS **MS-DRG** groups (`cms_2008_inpatient_codebook.json`), **not** ICD-10 diagnosis codes (`VALID_ICD10_CODES` in `financials.py`). |
| `IP_CLM_ICD9_PRCDR_CD` | Truncated **2-digit** ICD-9-CM Vol 3 primary procedure (`00..99` or blank) | `str / null` | Coarse substitute for `clinical.procedure_codes` | **Partial / Missing 51.2%** | Only 2-digit ICD-9 headings (~47–51% legitimately absent); incompatible with Suraksha's India `PROC-*` catalog without mapping. |
| `IP_CLM_DAYS_CD` | Bucketed inpatient length of stay (`1d`, `2-4d`, `5-7d`, `8+d`) | `int` | `admission.stay_days` *(bucketed)* | **Lossy (Bucketed)** | Cannot supply exact integer `stay_days` required for `(room_rent − limit) × stay_days`. |
| `IP_DRG_QUINT_PMT_AVG` | **Population average Medicare payment (USD)** in that Base DRG quintile | `int` (`USD`) | **No exact Suraksha match** | **Unsafe for Settlement Math** | NOT claim-specific billed amount, allowed amount, or individual insurer payout; represents a 2008 census DRG quintile average in USD. |
| `IP_DRG_QUINT_PMT_CD` | Base DRG payment quintile rank (`1..5`) | `int` | None | Descriptive only | Indicates low-to-high Medicare cost tier within DRG. |

---

## 2. Explicit Financial, Policy, and Document Field Gap Analysis

| Suraksha Cashless Concept | Present in CMS 2008 BSA Inpatient? | Exact Status in Processed Real Dataset |
|---|---|---|
| **Actual Billed Amount** (`printed_bill_total` / gross charges) | **Missing** | `null` (`NOT_PRESENT_IN_SOURCE`) |
| **Allowed Amount** (`expected_eligible_amount`) | **Missing** | `null` (`NOT_PRESENT_IN_SOURCE`) |
| **Insurer-Paid Amount (Claim-Specific)** | **Missing** *(only DRG quintile population average USD exists)* | `individual_insurer_payment = null`; `drg_quintile_avg_payment_usd` preserved separately |
| **Patient Responsibility / Deductible / Co-payment** | **Missing** | `null` (Medicare Part A deductible/coinsurance omitted by CMS for k-anonymity) |
| **Policy Limits / Sum Insured / Room-Rent Cap** (`policy_record`) | **Missing** | `null` (US Medicare Part A uses DRG prospective payment, not IRDAI room-rent % limits or annual sum insured) |
| **Excluded Expenses** (`consumables_covered`, exclusions) | **Missing** | `null` |
| **Admission / Discharge / Policy Coverage Dates** | **Missing** | `null` (`reporting_year = 2008` only) |
| **Supporting Documents** (Hospital bills, claim forms, prescriptions, discharge summaries) | **Missing (`0` files)** | `[]` (`supporting_documents_present = false`; no fake PDFs created) |

---

## 3. Compatibility Assessment Across Suraksha's Five Executors

| Executor | Suraksha Input Contract | Evaluable on CMS Real Records? | Honest Disposition |
|---|---|---|---|
| **1. Document Extraction** (`DocumentExtractionExecutor`) | 5 classified PDFs/scans (`claim_form`, `hospital_bill`, etc.) + OCR INR/date fields | `0 / 1,000` | **`NOT_EVALUABLE`** (no PDFs/documents exist; structured CMS CSV only). |
| **2. Policy Check** (`PolicyCheckExecutor`) | `SUR-HLT-*` ID, dates, active status, `sum_insured`, `room_rent_limit`, `co_payment_pct`, exclusions | `0 / 1,000` | **`NOT_EVALUABLE`** (zero policy terms exist in CMS PUF). |
| **3. Medical Code Check** (`MedicalCodeCheckExecutor`) | Exact `VALID_ICD10_CODES` & `PROC-*` catalog + cross-document mismatch | `0 / 1,000` native; `1,000` DRG + `488` ICD-9-2digit | **`PARTIAL_US_DRG_ICD9_ONLY`** (format/codebook validity verifiable against CMS MS-DRGs & 2-digit ICD-9 headings; native Suraksha ICD-10 validator is `NOT_EVALUABLE` without US-DRG/ICD-9 support). |
| **4. Fraud Risk Score** (`FraudScoreExecutor`) | Duplicate bills, duplicate procedure line items, arithmetic mismatches, high consumables ratio | `0 / 1,000` | **`NOT_EVALUABLE`** (no fraud ground truth, line items, or multi-doc packages exist). |
| **5. Payout Calculator** (`PayoutCalculatorExecutor` / `financials.py`) | `Decimal` exact stay days × room rate − limits − exclusions − copay in INR | `0 / 1,000` | **`NOT_EVALUABLE`** (missing billed charges, allowed amounts, daily room rent, and policy terms). |
