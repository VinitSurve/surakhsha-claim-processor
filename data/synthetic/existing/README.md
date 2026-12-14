# Existing Synthetic Claims Regression Dataset

The existing **250 primary synthetic claims (`1,250` PDFs)** plus the separate preserved **`C-7781` case study (`5` PDFs)** and **`56` Phase 3 evaluation cases** remain untouched in their original project locations so existing pipelines, manifests, and tests continue operating unchanged:

- Generated synthetic claim PDFs: `data/generated/{train,validation,test}/claims/`
- Ground-truth annotations: `data/annotations/{train,validation,test}/`
- Preserved case study: `data/case_studies/C-7781/`
- Synthetic dataset manifests & schemas: `data/manifests/` and `data/schemas/`

For the expanded **2,500-claim synthetic benchmark (`CLM-0001`–`CLM-2500`, `15,985` combined PDFs across `9` deterministic batches)**, see [data/synthetic/expanded/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/README.md).

All **real-world** claims live strictly separated under [data/real/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/README.md). Synthetic and real datasets are never merged.
