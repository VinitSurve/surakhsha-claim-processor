# Provenance, Licensing, Privacy, and Governance Report

## 1. Strict Provenance Classification Policy

Every candidate source investigated for Suraksha's Indian health-insurance dataset audit was classified strictly into one of six evidentiary categories:

1. **`REAL_RESTRICTED_CUSTODIAN`**: Authoritative statutory or government repository holding real Indian transaction records behind formal institutional governance (IIB `F15A/B/C`, NHA Secure Data Environment).
2. **`HISTORICAL_PORTAL_DEAD_LINKS`**: Official legacy portal listing historical sample files that now return `HTTP 404` (`irdaindia.org/sampledata.html`), while the successor portal blocks scripted access with `HTTP 403` Azure WAF (`irdai.gov.in`).
3. **`OFFICIAL_OMBUDSMAN_DISPUTE_NARRATIVE`**: Genuine, statutory Indian health claim dispute award texts published publicly by the Council for Insurance Ombudsmen (`cioins.co.in/GIC/mediclaim/Mediclaim-Book2..20.pdf`), useful for policy-dispute context **but disqualified from counting as complete cashless claim packages**.
4. **`IRB_RESTRICTED_REAL_HOSPITAL_TEXT`**: Real Indian clinical text corpus referenced in academic literature whose actual hospital records are withheld from public redistribution (`Exploration-Lab` / SGPGI Lucknow `ICDS-R`).
5. **`EXCLUDED_SYNTHETIC_OR_UNVERIFIED`**: Open-web datasets that failed provenance, synthetic-exclusion, licensing, or completeness checks (Mendeley synthetic clinical notes, HuggingFace `shaluyadav/newdataset` missing image files and license, Kaggle 404 links).
6. **`REAL_DEIDENTIFIED_NON_INDIAN`**: Existing preserved US Medicare inpatient dataset ([data/real/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/README.md)), kept strictly isolated from Indian claim evaluations.

## 2. Downloaded Reference Artifacts & License Status (`data/real_indian/raw/`)

All `17` artifacts (`38,085,637` bytes) recorded in [download_log.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/manifests/download_log.json) are **official reference PDFs, portal CMS JSON metadata, and FHIR schema specifications**, NOT redistributable patient-level evaluation datasets:

- **IIB Official Publications (`data/real_indian/raw/iib/`):** `Classification: Public` analytical reports published by the Insurance Information Bureau of India (`Fact_Book_201819`, `Study_On_Reimburs_Claims`, `CST_Report_201419`, `Health_Nonlife_Commercial_DA_Report_201819`, `Diseases20172020`, `PIR_Public_Consultation_Paper.pdf`) plus Strapi CMS JSON snapshots (`media_resource.json`, `rohini.json`, `bima-satark.json`, `hi-portability.json`, `privacy-policy.json`). Every IIB report explicitly carries a disclaimer against use in litigation and notes insurer data completeness caveats.
- **IRDAI Official Documents (`data/real_indian/raw/irdai/`, `reference_pdfs/`):** `irda_nov09.pdf` (IRDA Journal Vol. VII No. 11, Nov 2009) and `TPACommittee30Apr09.pdf` (IRDAI Committee Report on TPA Performance, Apr 2009).
- **NHA / ABDM Schema Specification (`data/real_indian/raw/nha_pmjay/`):** `NHCX_Sandbox_Postman_Collection.json` (`NHA-ABDM/nhcx` GitHub repository), containing official `JWEPayload` (`RSA-OAEP-256` / `A256GCM`) sandbox API envelopes aligned to NRCeS HL7 FHIR R4 `ClaimBundle`.
- **CIO Insurance Ombudsman Compendiums (`data/real_indian/raw/reference_pdfs/`):** `CIO_AnnualReport_2024_2025.pdf`, `CIO_Mediclaim_Book6.pdf`, and `CIO_Mediclaim_Book20.pdf`.

## 3. DPDP Act (India) & PII/PHI Risk Controls

- **CIO Ombudsman Privacy Control:** Although `CIO_Mediclaim_Book6.pdf` and `Book20.pdf` are publicly hosted on `cioins.co.in`, individual award summaries include unmasked appellant honorifics and names (e.g., `Mr. J S Gandhi`, `Mr. Rasikbhai Ghelani`). In alignment with India's **Digital Personal Data Protection (DPDP) Act** and Suraksha privacy hygiene, raw Ombudsman PDFs remain strictly **local-only inside `.gitignore`d `data/real_indian/raw/`** and no appellant names or raw extracts are committed to Git.
- **IIB DPDP Notice:** IIB's Privacy Policy (`Updated May 15, 2026`, captured in `data/real_indian/raw/iib/privacy-policy.json`) names Data Protection Officer **Krishan Dev Nidumolu** (`dataprotectionofficer@iib.gov.in`) and mandates DPDP Act Section 8(7) controls, identity verification, and CERT-In incident compliance.
- **No Unconsented Scraping / No WAF Bypass:** Every `HTTP 403` (`isb.edu`, `irdai.gov.in`, `nrces.in/examples.html`) and timeout (`pmjay.gov.in`, `abdm.gov.in:8081`) was recorded verbatim without evasion or circumvention.
