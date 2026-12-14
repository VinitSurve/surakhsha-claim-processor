# Existing US Medicare Real Claims Dataset Pointer (`data/real/`)

The verified **1,000 genuine de-identified US Medicare inpatient claims** (CMS 2008 BSA Inpatient Claims Public Use File) remain preserved untouched in their original project path so all existing validation scripts and offline tests continue passing without modification:

- Overview & license: [data/real/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/README.md)
- Dataset manifest: [real_dataset_manifest.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/real_dataset_manifest.json)
- Automated validator: [validate_real_dataset.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/validate_real_dataset.py)

## Dataset Separation Policy

1. **Synthetic Suraksha benchmark (INR, 5 PDFs/claim):** [data/synthetic/existing/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/existing/README.md) (`250` synthetic claims / `1,250` PDFs + `C-7781` + `56` Phase 3 evaluation cases).
2. **Real US Medicare tabular benchmark (USD, ICD-9, 0 PDFs):** [data/real/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/README.md).
3. **Real Indian health-insurance acquisition & audit workspace (INR):** [data/real_indian/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/README.md).

Real US Medicare claims, synthetic Suraksha claims, and Indian reference sources are never merged, relabelled, or used as substitutes for one another.
