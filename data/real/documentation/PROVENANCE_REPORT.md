# Source Provenance Audit Report

**Audit Date (UTC):** `2026-12-14`  
**Verified Target Count Achieved:** **`1,000` `REAL_DEIDENTIFIED` claim-level records** (drawn without duplication from a verified **`588,415`-claim** official pool)  
**Machine-Readable Ledger:** [provenance_summary.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/provenance_summary.json) & [download_log.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/download_log.json)

---

## 1. Per-Source Provenance Assessment

### A. IRDAI India — `https://irdaindia.org/sampledata.html`
- **Collector / Origin:** Insurance Regulatory and Development Authority of India (IRDAI), collected from Indian insurers and TPAs (`F15A` policy, `F15B` member, `F15C` claims tables).
- **Status Observed:** Portal page loads (`HTTP 200`), but all six archived ZIP files (`F15A_1.zip`, `F15A_2.zip`, `F15B_1.zip`, `F15B_2.zip`, `F15C_1.zip`, `F15C_2.zip`) return **`HTTP 404 Not Found`**; `irdai.gov.in` returned `HTTP 403` WAF / TLS chain errors.
- **Classification:** `UNAVAILABLE_HTTP_404` (**`0`** claims ingested).

### B. CMS 2008 Basic Stand Alone (BSA) Inpatient Claims PUF — QUALIFYING REAL SOURCE
- **Collector / Publisher:** Centers for Medicare & Medicaid Services (CMS), U.S. Department of Health and Human Services.
- **How Records Entered Source:** Actual Fee-for-Service Medicare Part A inpatient hospital claims ending in 2008 from an initial 5% simple random sample (`2,392,893` beneficiaries; `641,284` initial claims; `52,869` small-cell claims suppressed under k >= 11 HIPAA protection -> **`588,415` unique claims** across `352,267` beneficiaries).
- **Publisher Explicit De-Identification Statement:** *"The CMS 2008 BSA Inpatient Claims PUF is a claim-level file in which each record is an inpatient claim... all directly identifiable information has been removed in accordance with the HIPAA Privacy Rules"* (`2008_bsa_inpatient_claims_puf_gendoc.pdf`, `faq.pdf`).
- **Sampling Into Verified Benchmark:** Selected the first `1,000` rows in CMS's cryptographic `IP_CLM_ID` uniform sort order (explicitly endorsed in FAQ #9 as an unbiased random draw).
- **License / Research Use:** U.S. Government Public Domain PUF; permits academic/research evaluation subject to CMS Disclaimer (no re-identification attempts, cite CMS, altered derivatives cannot be claimed as official CMS files).
- **Classification:** **`REAL_DEIDENTIFIED`** (**`588,415`** pool -> **`1,000`** selected for processed benchmark).

### C. CMS 2010 BSA Outpatient, Carrier, and DME PUFs — NON-CLAIM / AGGREGATED
- **Files Audited:** `2010_BSA_Outpatient_PUF.csv` (`1,385,188` rows / `33,600,194` procedures via `PROC_CNT`), `2010_BSA_Carrier_PUF.csv` (`2,801,660` rows / `70,052,393` line items via `CAR_LINE_CNT`), `2010_BSA_DME_PUF.csv` (`140,929` rows / `5,231,592` line items via `LINE_ITEM_CNT`).
- **Why Excluded:** Explicitly lack claim IDs and aggregate identical feature-combination counts; CMS confirms procedures/lines cannot be linked to individual claims.
- **Classification:** **`REAL_AGGREGATED`** (**`0`** counted toward claim target).

### D. Explicitly Excluded Synthetic & Unknown-Provenance Sources
- **CMS 2008–2010 DE-SynPUF Sample 1 (`cms_de_synpuf_sample1`):** `66,773` inpatient rows already retained under `data/raw/permitted_public_datasets/`. Explicitly published as synthetic -> **`SYNTHETIC`** (**`0`** counted).
- **Suraksha Synthetic Benchmark (`data/generated/` + `C-7781`):** `250` generated Indian packages + `C-7781` -> **`SYNTHETIC`** (retained strictly separate).
- **Secondary Kaggle Candidates:**
  - *Indian Health Insurance Claims Data / Analysis*: Mock/synthetic Faker-style tables modeled after IRDAI heuristics -> **`SYNTHETIC` / `UNKNOWN_PROVENANCE`**.
  - *Healthcare Provider Fraud Detection Analysis*: Derived from CMS DE-SynPUF with artificial fraud labels -> **`SYNTHETIC`**.
  - *CMS National Summary of Inpatient Charge Data*: Provider-level DRG averages -> **`REAL_AGGREGATED`**.
  *(Zero Kaggle claims downloaded or admitted.)*

---

## 2. Final Provenance Summary Table

| Source | Original rows | Unique claims | Valid real claims (pool / selected) | Excluded | Classification |
|---|---:|---:|---:|---:|---|
| IRDAI India Health Claims (`F15C_1`, `F15C_2`) | `0` | `0` | `0` / `0` | `0` | `UNAVAILABLE_HTTP_404` |
| IRDAI India Health Policy/Member (`F15A`, `F15B`) | `0` | `0` | `0` / `0` | `0` | `UNAVAILABLE_HTTP_404` |
| **CMS 2008 BSA Inpatient Claims PUF** | **`588,415`** | **`588,415`** | **`588,415` / `1,000`** | **`0`** | **`REAL_DEIDENTIFIED`** |
| CMS 2010 BSA Outpatient Procedures PUF | `1,385,188` | `0` | `0` / `0` | `1,385,188` | `REAL_AGGREGATED` |
| CMS 2010 BSA Carrier Line Items PUF | `2,801,660` | `0` | `0` / `0` | `2,801,660` | `REAL_AGGREGATED` |
| CMS 2010 BSA DME Line Items PUF | `140,929` | `0` | `0` / `0` | `140,929` | `REAL_AGGREGATED` |
| CMS DE-SynPUF Sample 1 (existing seed ref) | `66,773` | `66,773` | `0` / `0` | `66,773` | `SYNTHETIC` |
| Kaggle Secondary Candidates (inspected) | `0` | `0` | `0` / `0` | `0` | `UNKNOWN_PROVENANCE` |
| **Total Verified Real Claims Target** | **`588,415`** *(qualifying)* | **`588,415`** | **`588,415` pool (`1,000` selected)** | **`4,394,550`** *(non-claim/synth)* | **`REAL_DEIDENTIFIED`** |
