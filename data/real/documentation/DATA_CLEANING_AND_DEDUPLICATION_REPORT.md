# Data Cleaning & Deduplication Report

**Audit Script:** [build_real_dataset.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/build_real_dataset.py) · **JSON Output:** [cleaning_report.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/cleaning_report.json)

---

## 1. Full Raw CMS 2008 BSA Inpatient Audit (`588,415` Rows)

| Check | Observed Result | Interpretation & Handling |
|---|---:|---|
| **Original CSV Row Count** | `588,415` | Matches CMS Table 1 (`641,284 − 52,869 suppressed = 588,415`). |
| **Unique Primary Claim IDs (`IP_CLM_ID`)** | `588,415` (`0` duplicates) | Every row represents one unique inpatient claim. |
| **Exact Duplicate Full Rows** | `0` | Zero exact duplicate records exist. |
| **Missing `IP_CLM_ICD9_PRCDR_CD`** | `276,546` (`47.00%`) | Valid clinical absence (*no primary surgical procedure performed*, per CMS GenDoc p.3). **Preserved explicitly as `null`** — never imputed. |
| **Missing Values on Remaining 7 Columns** | `0` | 100% populated across ID, sex, age band, DRG, LOS band, quintile tier, and quintile USD average. |
| **Invalid Domain Codes (`sex`, `age`, `DRG`, `proc`, `LOS`, `quint`)** | `0` | Every row matches CMS PDF Codebook & SAS lookup tables (`311` Base DRGs, `85` non-null 2-digit ICD-9 proc codes). |
| **Negative Financial Amounts** | `0` | CMS pre-filtered 627 negative-payment records before release. |
| **Zero Payment (`$0`) Claims** | `4` (`0.0007%`) | `IP-0FA16BA5CCAFC31F`, `IP-2E559A55C416A54B`, `IP-B0BB22722597D661`, `IP-B70F742851B07585` (Base DRG `6`, Quintile `1`). Retained transparently — GenDoc Table 2 shows Quintile 1–2 lower bound is `$0`. |
| **Currency** | `USD` (`100%`) | Zero INR amounts present; no FX conversion fabricated. |
| **Outliers (`IP_DRG_QUINT_PMT_AVG`)** | Max `$329,467` | Legitimate Base DRG `1` (*Heart transplant / heart assist system*, Quintile `5`); not silently dropped. |
| **Final Usable Valid Claim Pool** | **`588,415`** | `0` invalid records excluded from Inpatient PUF. |

## 2. Selected `1,000`-Claim Verified Benchmark Sample (`rows 1..1000`)

Selected using CMS FAQ #9's endorsed unbiased random-ordering mechanism (first `1,000` rows in cryptographic `IP_CLM_ID` uniform order; **zero** cherry-picking or duplication):
- **Unique Claim IDs:** `1,000 / 1,000` (`0` duplicate claim IDs).
- **Distinct 6-Tuple Feature Vectors:** `940 / 1,000` (`60` distinct claims legitimately share an identical binned profile `(sex, age, DRG, proc, LOS, quint)` due to CMS `k >= 11` binning; kept atomic within single splits).
- **Distinct Base DRGs Represented:** `163` out of `311`.
- **Legitimately Missing Primary Procedure (`null`):** `512` (`51.2%`) — preserved faithfully as `null`.
- **Payment Distribution (Quintile Average USD):** Min `$1,184`, Mean `$8,883.75`, Max `$89,668`, `0` negative/null amounts (`0` fabricated).
- **Synthetic Overlap:** `0` collisions with `C-7781` or the `250` synthetic claims.
