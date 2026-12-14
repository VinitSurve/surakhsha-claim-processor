# Genuine Indian Health Insurance & Cashless Claim Acquisition Audit (`data/real_indian/`)

This directory documents the systematic investigation of genuine **Indian health-insurance hospitalization and cashless claim** data sources for **Suraksha Health Insurance — Intelligent Cashless Claim Processing Using the Planner–Executor Pattern**.

> [!IMPORTANT]
> **Strict Honesty & Anti-Fabrication Verdict:** No publicly accessible open-web source currently distributes genuine, de-identified, itemized Indian cashless hospitalization claim packets (`5` supporting PDFs + policy schedules + settlement sheets). Zero synthetic, AI-generated, scraped/unlicensed, or US Medicare records were relabelled or placed into this dataset. Instead, `17` official Indian regulatory, statistical, FHIR schema, and Ombudsman reference artifacts (`38,085,637` bytes across `iib.gov.in`, `irdaindia.org`, `cioins.co.in`, and `github.com/NHA-ABDM/nhcx`) were downloaded into `.gitignore`d local storage (`data/real_indian/raw/`), SHA-256 verified, and mapped against all `5` Suraksha executors.

## Directory Layout

- `manifests/`
  - [real_indian_dataset_manifest.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/manifests/real_indian_dataset_manifest.json)
  - [real_indian_audit.schema.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/manifests/real_indian_audit.schema.json)
  - [download_log.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/manifests/download_log.json)
  - [provenance_summary.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/manifests/provenance_summary.json)
  - [field_compatibility_matrix.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/manifests/field_compatibility_matrix.json)
  - [executor_suitability.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/manifests/executor_suitability.json)
- `documentation/`
  - [PROVENANCE_AND_LICENSE_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/documentation/PROVENANCE_AND_LICENSE_REPORT.md)
  - [IIB_DATASET_INVESTIGATION.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/documentation/IIB_DATASET_INVESTIGATION.md)
  - [IRDAI_ACCESS_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/documentation/IRDAI_ACCESS_REPORT.md)
  - [PMJAY_NHA_INVESTIGATION.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/documentation/PMJAY_NHA_INVESTIGATION.md)
  - [DOCUMENT_LEVEL_INVESTIGATION.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/documentation/DOCUMENT_LEVEL_INVESTIGATION.md)
  - [FIELD_COMPATIBILITY_MATRIX.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/documentation/FIELD_COMPATIBILITY_MATRIX.md)
  - [EXECUTOR_SUITABILITY_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/documentation/EXECUTOR_SUITABILITY_REPORT.md)
  - [DATA_QUALITY_AND_ADAPTER_PROPOSAL.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/documentation/DATA_QUALITY_AND_ADAPTER_PROPOSAL.md)
  - [ACCESS_REQUEST_DRAFTS.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/documentation/ACCESS_REQUEST_DRAFTS.md)
- `raw/` (`.gitignore`d local-only official reference PDFs & JSON metadata — never committed to Git)
- `processed/`, `documents/` (empty by design — zero fabricated or synthetic Indian records created)

## Summary Verdict Table

| Source | Genuine claims | Indian claims | Cashless claims | Actual documents | Access status |
|---|---:|---:|---:|---:|---|
| IIB (`iib.gov.in` / F15A-C) | 0 downloaded (`1.04 Cr` FY19-20 held at source) | Yes | Yes (`31%` / `32.18L` in FY19-20) | No (`0` bills/PDFs; structured tables only) | Restricted (`IRDAI/Insurers/Gov Agencies only`) |
| ISB Polaris Capstone (`isb.edu`) | 0 downloaded | Yes | Unknown | No | Blocked (`HTTP 403` WAF; secondary PDF only) |
| IRDAI Portal (`irdaindia.org` / `irdai.gov.in`) | 0 downloaded | Yes | Historical F15 sample | No | Dead links (`HTTP 404` on all 6 ZIPs; `403` on new portal) |
| NHA / AB PM-JAY / NHCX | 0 downloaded | Yes | Yes | Yes (at source/Hospitals) | Public aggregates & NHCX FHIR schemas only; microdata via NHA-IISc SDE airlock |
| CIO Ombudsman Books (`cioins.co.in`) | `449` unique case narratives audited (`19` live books) | Yes | Partial (`~16%` mention cashless) | No (`0` bills/5-PDFs; dispute prose only) | Public statutory PDFs (excluded as cashless packets; kept gitignored for PII hygiene) |
| SGPGI ICDS-R (`Exploration-Lab` GitHub) | 0 real in public repo | Discharge text only | No | Real SGPGI withheld; synthetic Gemini/Llama in repo | Institutional IRB approval required |
| Hospital / TPA Partner Direct | 0 downloaded | Yes | Yes | Yes (complete 5-PDF target) | NDA + DPDP Act + Hospital IRB approval required |
| Rejected Open-Web (Kaggle / HF / Mendeley) | 0 qualifying | N/A | No | No | Rejected (`404`, missing images/license, or synthetic `note_generator_v2.py`) |
| Existing US CMS (`data/real/`) | `1,000` (preserved separately) | No (US Medicare) | No | No (`0` PDFs) | Verified public (`data/real/README.md`) |

## Verification Commands

```bash
uv run python scripts/validate_real_indian_audit.py
uv run python scripts/validate_real_dataset.py
uv run python scripts/validate_dataset.py
uv run --all-extras python -m unittest tests/test_real_indian_audit.py tests/test_real_dataset.py -v
```
