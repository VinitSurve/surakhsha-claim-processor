# Real-World Evaluation Splits & Leakage-Control Report

**Manifest File:** [evaluation_split_manifest.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/evaluation_split_manifest.json) · **Provenance Index:** [record_provenance_index.csv](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/record_provenance_index.csv)

---

## 1. Source Partition Separation
- **`us_cms_medicare` (`data/real/processed/us_cms_medicare/`):** **`1,000`** verified `REAL_DEIDENTIFIED` claims from CMS 2008 BSA Inpatient Claims PUF (`USD`).
- **`indian_irdai` (`data/real/processed/indian_irdai/`):** **`0`** claims (`IRDAI F15*` downloads returned `HTTP 404 Not Found`).
- **`synthetic` (`data/generated/`, `data/annotations/`, `data/case_studies/C-7781/`):** **`250` synthetic claims + `C-7781` (`251` total)** retained strictly separate (`0` overlap).

## 2. Split Breakdown (`us_cms_medicare`)

| Partition / Split | Claims | Unique Feature Groups | Missing Proc (`null`) | SHA-256 (`jsonl`) | Intended Usage |
|---|---:|---:|---:|---|---|
| **`development`** | `700` (`70.0%`) | `664` | `347` | `ebff9f14f902398d...c47b` | Schema profiling, DRG/ICD-9 codebook inspection, compatibility prototyping. |
| **`validation`** | `150` (`15.0%`) | `138` | `88` | `1bb8757f9bb3a222...cf64` | Null-handling verification, threshold/mapping validation. |
| **`held_out_test`** | `150` (`15.0%`) | `138` | `77` | `dbea414dbd139684...ae60` | Strictly isolated held-out check; never inspected during prompt/code tuning. |
| **Total Verified Real** | **`1,000`** | **`940`** | **`512`** | `cb7df8a50330b221...da1c` | Full verified real benchmark partition. |

## 3. Data Leakage & Grouping Methodology
1. **Deduplication Before Splitting:** All `588,415` source rows and `1,000` selected rows were verified to have `100%` unique `IP_CLM_ID` values (`0` duplicates).
2. **Beneficiary Grouping Limitation (Explicit Disclosure):** CMS stripped `BENE_ID` prior to releasing the 2008 BSA Inpatient Claims PUF to prevent patient re-identification (`588,415` claims across `352,267` beneficiaries in the full PUF -> ~`1.67` stays/beneficiary). Because beneficiary linkage keys do not exist in the public data, cross-split beneficiary grouping cannot be enforced by any downstream consumer.
3. **Feature-Tuple Atomic Group Splitting:** Within the `1,000` unique `IP_CLM_ID` claims, `60` records share identical binned 6-tuples (`sex|age|base_drg|icd9_proc|los|quintile`) with at least one other claim ID (`940` unique feature vectors total). Rather than splitting naively row-by-row, our builder groups records atomically by `feature_group_key` before splitting into `700 / 150 / 150`.
   - **`claim_id` overlap across splits:** `0`
   - **`feature_group_key` overlap across splits:** `0` (`664 + 138 + 138 = 940`)
   - **Synthetic ID overlap:** `0`
