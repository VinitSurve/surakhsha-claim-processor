# CMS Basic Stand Alone (BSA) Medicare Claims Data Dictionary & Audit Summary

- **Publisher:** Centers for Medicare & Medicaid Services (CMS), U.S. Department of Health and Human Services (`https://www.cms.gov/data-research/statistics-trends-and-reports/basic-stand-alone-medicare-claims-public-use-files`)
- **Primary Qualifying Dataset:** **CMS 2008 Basic Stand Alone (BSA) Inpatient Claims Public Use File (PUF)**
- **Reporting Period:** Inpatient stays with *Claim Through Date* ending in calendar year **2008**
- **License & Terms:** U.S. Government Public Domain PUF governed by the CMS Data Disclaimer – User Agreement – Public Use Data:
  1. Do not attempt to re-identify any beneficiary or provider.
  2. Review the General Documentation (`2008_bsa_inpatient_claims_puf_gendoc.pdf`), Data Dictionary (`2008_bsa_inpatient_claims_puf_datadic_cb.pdf`), and FAQ (`2008_bsa_inpatient_claims_puf_faq.pdf`) before analysis.
  3. Cite CMS as source; CMS does not guarantee 100% field accuracy.
  4. Never publish processed/repackaged files as official CMS releases.

## 1. CMS 2008 BSA Inpatient Claims PUF Schema (`8` Columns)

| Column Name | Type | Description (Authoritative PDF Codebook & GenDoc) | Values / Domain | Missing Rate (`588,415` rows) |
|---|---|---|---|---:|
| `IP_CLM_ID` | `str` | Unique cryptographic claim ID per inpatient claim; uniformly distributed random order (`FAQ #9`) | `IP-<16 hex chars>` (`588,415` unique) | `0.00%` |
| `BENE_SEX_IDENT_CD` | `int` | Beneficiary sex | `1` = Male (`43.883%`), `2` = Female (`56.117%`) | `0.00%` |
| `BENE_AGE_CAT_CD` | `int` | Beneficiary age at end of 2008 (or date of death) | `1` (`<65`), `2` (`65–69`), `3` (`70–74`), `4` (`75–79`), `5` (`80–84`), `6` (`85+`) | `0.00%` |
| `IP_CLM_BASE_DRG_CD` | `int` | Base Diagnosis Related Group collapsing MCC/CC severity tiers from MS-DRGs | `1..311` (`311` observed values; MS-DRG mapping in `cms_2008_inpatient_codebook.json`) | `0.00%` |
| `IP_CLM_ICD9_PRCDR_CD` | `str / null` | Truncated **2-digit** ICD-9-CM Vol 3 primary procedure heading (`''` when no primary procedure occurred) | `00..99` (`85` non-blank codes observed) or blank | **`47.00%` (`276,546` legitimate nulls)** |
| `IP_CLM_DAYS_CD` | `int` | Length of inpatient stay (`CLM_THRU_DT − CLM_FROM_DT`, minimum 1) | `1`=`1 day`, `2`=`2–4 days`, `3`=`5–7 days`, `4`=`8 or more days` | `0.00%` |
| `IP_DRG_QUINT_PMT_AVG` | `int` | **Population average Medicare payment (USD, rounded)** for all 2008 claims in that Base DRG × quintile tier (from 100% census) | `$0 .. $329,467` (`4` claims at `$0` under Base DRG 6 Quintile 1) | `0.00%` |
| `IP_DRG_QUINT_PMT_CD` | `int` | Base-DRG payment quintile index (`1` = lowest quintile .. `5` = highest quintile) | `1..5` (~20% each) | `0.00%` |

> [!NOTE]
> **Verified CMS Documentation Discrepancy Found:** CMS's companion SAS script (`BSA_Inpatient_Claims_PUF_2008.sas` lines 51–52) defines `Value LOSF` as `2 = '2-3 days'`, `3 = '4-7 days'`, whereas the PDF Codebook (p.15), General Documentation (p.4), and FAQ (p.1) consistently define `2 = '2-4 days'`, `3 = '5-7 days'`. Suraksha preserves raw `IP_CLM_DAYS_CD` integers and uses the authoritative PDF Codebook labels (`cms_2008_inpatient_codebook.json`).

## 2. Why CMS 2010 BSA Outpatient, Carrier, and DME PUFs Were Excluded from Unique Claim Counts
- **`2010_BSA_Outpatient_PUF.csv` (`1,385,188` rows):** No claim ID; column `PROC_CNT` sums to **`33,600,194` procedures** (`REAL_AGGREGATED` procedure-level tuples).
- **`2010_BSA_Carrier_PUF.csv` (`2,801,660` rows):** No claim ID; column `CAR_LINE_CNT` sums to **`70,052,393` line items** (`REAL_AGGREGATED` line-item tuples).
- **`2010_BSA_DME_PUF.csv` (`140,929` rows):** No claim ID; column `LINE_ITEM_CNT` sums to **`5,231,592` DME line items** (`REAL_AGGREGATED` line-item tuples).

Per CMS documentation, procedures and line items cannot be linked to individual claims. Excluding them prevents inflating claim counts with sub-claim line items or aggregated tuples.
