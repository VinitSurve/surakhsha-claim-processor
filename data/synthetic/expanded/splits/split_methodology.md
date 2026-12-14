# Expanded Dataset Split Methodology (`2,500` Unique Claims)

All **2,500** synthetic claims (`250` existing preserved + `2,250` newly generated) are partitioned deterministically into three leakage-free splits matching **70% / 15% / 15%** (`1,750 / 375 / 375`):

| Split | Existing Legacy Mapped | New Claims (`CLM-0251`–`CLM-2500`) | Total Claims | Share |
|---|---:|---:|---:|---:|
| **`development`** | `175` (`legacy train`) | `1,575` | **`1,750`** | `70.0%` |
| **`validation`** | `37` (`legacy validation`) | `338` | **`375`** | `15.0%` |
| **`held_out_test`** | `38` (`legacy test`) | `337` | **`375`** | `15.0%` |
| **Total** | **`250`** | **`2,250`** | **`2,500`** | **`100.0%`** |

*(Case Study `C-7781` remains separately preserved at [data/case_studies/C-7781/](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/case_studies/C-7781/) and is excluded from the 2,500 split counts.)*

## Anti-Leakage & Grouping Controls

1. **Patient & Family Grouping (`patient_group_id`):** Every synthetic policyholder belongs to an immutable family unit (`FAM-DEV-*`, `FAM-VAL-*`, `FAM-HEL-*` for expanded claims; `FAM-LEGACY-PAT-*` for the original `250`). Split assignment occurs strictly at the group level so linked hospitalizations—including **`duplicate_claim_attempt`** pairs sharing a `patient_id` and overlapping admission dates, and **`insufficient_sum_insured`** sequential claims sharing a policy limit—never straddle two splits.
2. **Co-located Document Packets:** All canonical (`4`–`6` per claim) and supplemental `extras/` PDFs reside strictly under `data/synthetic/expanded/documents/<split>/<claim_id>/` (or legacy `data/generated/<split>/claims/<claim_id>/`), ensuring PDFs never leak across splits.
3. **Held-out Discipline:** `held_out_test` (`375` claims) is reserved strictly for final out-of-sample evaluation metrics and must never be used for prompt, regex, or threshold tuning.
4. **Stratified Scenario Coverage:** Every scenario category (Sections 4A–4H) appears proportionally across `development`, `validation`, and `held_out_test`.

Machine-readable manifest: [split_manifest.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/splits/split_manifest.json).
