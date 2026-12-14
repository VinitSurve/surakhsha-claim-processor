# Suraksha Real-World Health Insurance Claims Dataset (`data/real/`)

Strict provenance-verified real-world claims extension for **Suraksha Health Insurance — Planner–Executor Pattern for Cashless Claim Processing**. Real records are stored completely separate from the existing `250` synthetic claim packages (`1,250` PDFs) and preserved `C-7781` case study (`5` PDFs).

---

## 1. Executive Summary & Source Counts

| Source | Original rows | Unique claims | Valid real claims (Pool / Selected) | Excluded | Classification |
|---|---:|---:|---:|---:|---|
| IRDAI India Health Claims (`F15C_1`, `F15C_2`) | `0` | `0` | `0` / `0` | `0` | `UNAVAILABLE_HTTP_404` |
| IRDAI India Health Policy/Member (`F15A`, `F15B`) | `0` | `0` | `0` / `0` | `0` | `UNAVAILABLE_HTTP_404` |
| **CMS 2008 BSA Inpatient Claims PUF** | **`588,415`** | **`588,415`** | **`588,415` / `1,000`** | **`0`** | **`REAL_DEIDENTIFIED`** |
| CMS 2010 BSA Outpatient Procedures PUF | `1,385,188` | `0` | `0` / `0` | `1,385,188` | `REAL_AGGREGATED` |
| CMS 2010 BSA Carrier Line Items PUF | `2,801,660` | `0` | `0` / `0` | `2,801,660` | `REAL_AGGREGATED` |
| CMS 2010 BSA DME Line Items PUF | `140,929` | `0` | `0` / `0` | `140,929` | `REAL_AGGREGATED` |
| CMS DE-SynPUF Sample 1 *(existing synthetic ref)* | `66,773` | `66,773` | `0` / `0` | `66,773` | `SYNTHETIC` |
| Kaggle Secondary Candidates *(audited)* | `0` | `0` | `0` / `0` | `0` | `UNKNOWN_PROVENANCE` |

- **Total Verified Real Claims Acquired (Benchmark Dataset):** **`1,000`** (`us_cms_medicare`, zero fabricated/duplicated rows; full `588,415`-claim untouched CMS file also preserved locally)
- **Total Synthetic Claims Retained Separately:** **`250`** primary synthetic claims + **`1`** preserved case study (`C-7781`) = **`251`** (untouched in `data/generated/`, `data/annotations/`, `data/case_studies/C-7781/`)
- **Records with DRG Quintile USD Benchmark (`IP_DRG_QUINT_PMT_AVG`):** **`1,000`** (`0` with itemized billed/allowed/co-pay ground truth)
- **Records with Indian Policy Rules:** **`0`** (`NOT EVALUABLE`)
- **Records with Medical Codes:** **`1,000`** CMS Base DRGs (`311` values / MS-DRG crosswalk) + **`488`** 2-digit ICD-9-CM primary procedures (`512` legitimately null); **`0`** native Suraksha ICD-10 codes
- **Records with Supporting Documents / PDFs:** **`0`** (`NOT EVALUABLE` — no fake PDFs generated)

---

## 2. Directory Layout

```text
data/
  real/
    README.md
    raw/                        # gitignored local raw downloads (untouched originals + PDFs)
      irdai/                    # sampledata.html + F15A..C HTTP 404 audit
      cms/
        inpatient_2008/         # 2008_bsa_inpatient_claims_puf.zip + CSV + DD/GenDoc/FAQ/SAS
        outpatient_2010/        # Excluded aggregated procedure PUF + docs
        carrier_2010/           # Excluded aggregated line-item PUF + docs
        dme_2010/               # Excluded aggregated DME line-item PUF + docs
        docs/                   # 2008 enrollment rates PDF & overview HTML
      kaggle_verified/          # Audited secondary rejections (0 files ingested)
    processed/                  # gitignored processed JSONL records
      us_cms_medicare/
        verified_real_claims_1000.jsonl
        splits/{development,validation,held_out_test}.jsonl
      indian_irdai/             # Explicit 0-claim partition disclosure
    manifests/                  # Tracked metadata, schema, provenance CSV & SHA-256 ledger
    documentation/              # Codebook JSON & full provenance/cleaning/mapping/split/GT reports
  synthetic/                    # Non-duplicative pointer to untouched 250 + C-7781 synthetic suite
```

## 3. Reproducible Acquisition & Verification Commands

```bash
# 1. Re-download / verify official sources & SHA-256 download ledger
uv run python scripts/acquire_real_claims.py

# 2. Rebuild verified 1,000-claim dataset, codebook JSON, splits & manifests from untouched raw CSV
uv run python scripts/build_real_dataset.py

# 3. Validate SHA-256 checksums, Draft 2020-12 schema, 0 missing-value fabrication & 0 leakage
uv run python scripts/validate_real_dataset.py

# 4. Run automated unit tests for real dataset + existing synthetic dataset validation
uv run python -m unittest tests/test_real_dataset.py -v
uv run python scripts/validate_dataset.py
```

## 4. Detailed Reports & Manifests
- [PROVENANCE_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/documentation/PROVENANCE_REPORT.md)
- [IRDAI_ACQUISITION_FAILURE_LOG.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/documentation/IRDAI_ACQUISITION_FAILURE_LOG.md)
- [CMS_BSA_DATA_DICTIONARY.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/documentation/CMS_BSA_DATA_DICTIONARY.md)
- [DATA_CLEANING_AND_DEDUPLICATION_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/documentation/DATA_CLEANING_AND_DEDUPLICATION_REPORT.md)
- [SCHEMA_AND_FIELD_MAPPING_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/documentation/SCHEMA_AND_FIELD_MAPPING_REPORT.md)
- [EVALUATION_SPLITS.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/documentation/EVALUATION_SPLITS.md)
- [GROUND_TRUTH_AVAILABILITY_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/documentation/GROUND_TRUTH_AVAILABILITY_REPORT.md)
- [real_dataset_manifest.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/real_dataset_manifest.json) · [record_provenance_index.csv](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/record_provenance_index.csv)
