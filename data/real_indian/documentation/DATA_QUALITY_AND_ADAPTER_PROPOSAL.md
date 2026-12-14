# Phase 8: Indian Real-World Data Quality Analysis & Adapter Architecture Proposal

No production source code under `src/` was modified during this audit. The recommendations below specify the schema, validation, and financial calibration adapters required whenever genuine Indian claims are onboarded via IIB, NHCX, or a Hospital/TPA partner.

## 1. Real-World Data Quality Caveats Observed in Official IIB Reports

Direct inspection of `data/real_indian/raw/iib/CST_Report_201419_975728e7e1.pdf` (Section 5, p. 8), `Fact_Book_201819_8c196aadc2.pdf` (p. 23), and `Study_On_Reimburs_Claims_ad633de8ca.pdf` (p. 7) documents three pervasive real-world issues in Indian insurer submissions:
1. **Incurred Amount Sign Anomalies:** IIB observed `24,000` claims totaling `-Rs. 550 Crore` (accounting adjustments / negative reserve reversals) and explicitly excluded claims `< Rs. 1,000` and `> Rs. 20,00,000` in aggregate Fact Book distortion checks.
2. **Missing Non-Mandatory Parameters & Uncoded Diagnoses:** Insurers omit optional `F15` parameters (`non-filling of the parameters in the database`) and inconsistently populate WHO ICD-10 diagnosis codes (`to the extent provided by the non-life Insurers`), causing missing `ICD-10` or consolidated multi-claim rows.
3. **Inter-Statement Reconciliation Drift:** Insurer transaction counts differ from summary financial returns (`94%` count ratio vs `99%` paid amount ratio in FY 2019-20).

## 2. Specific Suraksha Adapters Needed (Without Touching Production Code Today)

### A. Policy Identifier & Product Governance Adapter (`PolicyCheckExecutor`)
- **Gap:** `executors.py` line checks `^SUR-HLT-\d{4}-\d{3,6}$`, blocking real insurer/TPA policy IDs and PM-JAY ABHA IDs.
- **Proposed Adapter:** Accept a pluggable policy namespace enum (`SURAKSHA_SYNTHETIC`, `IRDAI_F15A`, `NHCX_COVERAGE`) preserving strict prefix validation per domain. Also ingest **IRDAI List I–IV Non-Payables** (`Annexure I` comfort items vs `List II-IV` bundled room/procedure items) explicitly alongside `consumables_covered`.

### B. Full WHO ICD-10 & NHA HBP 2022 Medical Catalog Adapter (`MedicalCodeCheckExecutor`)
- **Gap:** Suraksha's `VALID_ICD10_CODES` contains `27` codes and `VALID_PROCEDURE_CODES` contains `25` codes calibrated to synthetic claims. Genuine IIB `F15c` claims span all WHO **ICD-10** chapters (`Diseases20172020_d92f5a807c.pdf`, top chapter `R` Symptoms/Signs + Infectious + Genitourinary + Digestive > 50%), and NHA **HBP 2022** uses `1,949` specialty package codes across City Tiers X/Y/Z.
- **Proposed Adapter:** Load external WHO ICD-10 and HBP 2022 lookup tables via `data/schemas/` configuration rather than hardcoding 27-code allowlists, while keeping unknown-code escalation active.

### C. Tabular F15 + Multi-PDF Document Ingestion Modes (`ingestion.py` & `DocumentExtractionExecutor`)
- **Gap:** `ingestion.py` mandates all `5` PDFs (`claim_form`, `hospital_bill`, `discharge_summary`, `prescription_or_lab`, `policy_schedule`). Genuine `F15A+B+C` data has `0` PDFs, while real hospital cashless packets frequently omit `policy_schedule.pdf` or trigger **query letters** (missing investigation reports / itemized pharmacy breakups).
- **Proposed Adapter:** Add an explicit ingestion mode (`5PDF_CASHLESS_PACKET` vs `NHCX_FHIR_CLAIM_BUNDLE` vs `IIB_F15_TABULAR_AUDIT`) so missing-document replanning (`replan_needed=true`) evaluates real missingness honestly without inventing dummy PDFs.

### D. Indian Severity Scale & Cashless SLA Calibration (`PayoutCalculatorExecutor` & Benchmarks)
- **Empirical INR Scale (IIB):** Industry claim severity rose from ~`Rs. 36,000` (FY 2014-15) to ~`Rs. 75,000` (FY 2018-19) in `CST_Report_201419`, with top Metro district severity exceeding `Rs. 1,14,000–Rs. 3,69,000` (Mumbai, Bangalore, Delhi) and Fact Book state averages around `Rs. 43,847–Rs. 64,708`. Suraksha's synthetic benchmarks (e.g., `CLM-0073` at `Rs. 49,300`) sit squarely within authentic Indian mid-tier hospitalization costs, though sub-head granularity (`room_rent_per_day`, separate `consumables` vs `List I`, Clause `1.2(c)` room-tier proportionality) requires hospital itemized-bill parsing.
- **IRDAI May 2024 Cashless SLA Metadata:** Tag planner/executor end-to-end runtime benchmarks against IRDAI Master Circular **IRDAI/HLT/CIR/PRO/84/5/2024** (`1 hour` pre-authorization, `3 hours` final discharge authorization).

### E. NHCX HL7 FHIR R4 Envelope Ingestion (`NHCX_Sandbox_Postman_Collection.json`)
- **Gap:** Real NHCX exchanges deliver `JWEPayload`-encrypted FHIR `ClaimBundle` JSON containing structured `Claim.item`, `Condition`, `Procedure`, `Coverage`, and embedded `DischargeSummaryRecord` attachments.
- **Proposed Adapter:** Build a schema translator mapping FHIR `ClaimBundle` + `Coverage` directly into Suraksha's canonical `ExtractedClaimFields` and `PolicyRecord` contracts once an accredited payer/sandbox integration is authorized.
