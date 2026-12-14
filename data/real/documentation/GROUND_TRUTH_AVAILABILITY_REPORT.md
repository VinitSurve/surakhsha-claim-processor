# Ground-Truth Availability & Executor Evaluability Report

**Machine-Readable JSON:** [ground_truth_availability.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/ground_truth_availability.json)

> [!CAUTION]
> Real insurance records do **not** automatically supply adjudicated ground truth for every task. Never evaluate accuracy by comparing Suraksha against self-generated or invented targets, and never compute INR cashless payout accuracy against US DRG quintile averages.

---

## 1. Ground-Truth Field Availability (`1,000` Verified Real Claims)

| Ground-Truth Dimension | Verified Real Records Available | Source Basis / Honesty Constraint |
|---|---:|---|
| **Beneficiary Demographics (Sex, Age Bracket)** | **`1,000`** (`100.0%`) | Directly recorded (`BENE_SEX_IDENT_CD`, `BENE_AGE_CAT_CD` in 6 buckets). |
| **Base DRG & MS-DRG Grouping** | **`1,000`** (`100.0%`) | Directly recorded (`IP_CLM_BASE_DRG_CD` `1..311` + CMS MS-DRG crosswalk). |
| **Length-of-Stay Category** | **`1,000`** (`100.0%`) | Directly recorded (`IP_CLM_DAYS_CD`: `1d`, `2–4d`, `5–7d`, `8+d`). |
| **Primary Procedure (2-Digit ICD-9-CM Vol 3)** | **`488`** (`48.8%`) | Present where a primary procedure occurred; **`512` (`51.2%`) legitimately missing (`null`)**. |
| **DRG Quintile Average Medicare Payment (`USD`)** | **`1,000`** (`100.0%`) | Directly recorded (`IP_DRG_QUINT_PMT_AVG` + `IP_DRG_QUINT_PMT_CD`), representing *population quintile mean*, not individual claim bill. |
| **Exact Claim-Specific Billed Amount** | **`0`** | Not in CMS 2008 BSA PUF (`NOT EVALUABLE`). |
| **Exact Allowed Amount** | **`0`** | Not in CMS 2008 BSA PUF (`NOT EVALUABLE`). |
| **Exact Individual Insurer Payment** | **`0`** | Coarsened by CMS to Base-DRG quintile averages (`NOT EVALUABLE`). |
| **Patient Responsibility / Deductible / Co-Pay** | **`0`** | Omitted by CMS (`NOT EVALUABLE`). |
| **Policy Rules / Limits / Exclusions / Active Window** | **`0`** | No Indian cashless policy contracts exist (`NOT EVALUABLE`). |
| **ICD-10 Diagnosis Codes** | **`0`** | Dataset uses 2008 MS-DRG + ICD-9 (`NOT EVALUABLE`). |
| **Final Approval / Rejection Outcome** | **`0`** | Denied/negative claims pre-filtered by CMS before release; no decision label (`NOT EVALUABLE`). |
| **Fraud Labels / Actual Supporting PDFs** | **`0`** | No fraud labels and `0` supporting documents exist (`NOT EVALUABLE`). |

---

## 2. Suraksha Executor Suitability Summary

- **Records suitable for `DocumentExtractionExecutor` (PDF/OCR):** **`0` (`NOT EVALUABLE`)**
- **Records suitable for `PolicyCheckExecutor`:** **`0` (`NOT EVALUABLE`)**
- **Records suitable for `MedicalCodeCheckExecutor` (native Suraksha ICD-10):** **`0` (`NOT EVALUABLE`)** *(Note: `1,000` records carry valid CMS Base DRGs and `488` carry valid 2-digit ICD-9-CM procedure codes verifiable against `cms_2008_inpatient_codebook.json`, establishing a clean baseline for future US DRG/ICD-9 crosswalk support.)*
- **Records suitable for `FraudScoreExecutor`:** **`0` (`NOT EVALUABLE`)**
- **Records suitable for `PayoutCalculatorExecutor`:** **`0` (`NOT EVALUABLE`)**

**Retained Synthetic Suite for End-to-End Regression (`0` mixing):** `250` synthetic claims (`1,250` PDFs) + `C-7781` (`5` PDFs) remain in `data/generated/` and `data/case_studies/C-7781/` as the regression benchmark covering all 5 executors.
