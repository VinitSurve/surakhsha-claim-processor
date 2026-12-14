# Phase 7: Ready-to-Review Institutional Data-Access Request Drafts (UNSENT)

> [!CAUTION]
> **Notice:** None of these requests have been transmitted externally. They are prepared strictly as ready-to-review academic templates for explicit user/faculty review prior to any submission.

---

## Draft 1 — Insurance Information Bureau of India (IIB)

- **Recipient Authority:** The Chief Executive Officer / Head — Health Insurance Analytics & Data Protection Officer (`dataprotectionofficer@iib.gov.in`, Attn: Krishan Dev Nidumolu)
- **Address:** Insurance Information Bureau of India (IIB), 1st Floor, APSFC Building, 38/39, Financial District, Nanakramguda, Hyderabad, Telangana – 500032
- **Subject:** Academic Research Request for Masked / De-identified Sample Extract of Health Insurance Transaction Data (F-15a, F-15b, F-15c) — MCA Major Project Evaluation

Dear Sir / Madam,

We are conducting an academic MCA research project titled *"Suraksha Health Insurance: Intelligent Cashless Claim Processing Using the Planner–Executor Pattern"* at ITM Skills University. During our literature and regulatory review (`IRDA Journal, Nov 2009`; `IIB Health Insurance Fact Book 2018-19`; `IIB Study on Reimbursement Claims`), we noted that IRDAI/IIB historically facilitated academic research using masked sample extracts of Tables `F-15a` (Policy), `F-15b` (Member), and `F-15c` (Claims), and that `irdaindia.org/sampledata.html` links (`F15A_*.zip`–`F15C_*.zip`) are no longer accessible.

**1. Specific Dataset & Fields Requested (Strictly De-identified / Non-PII):**
- Joined/linkable anonymized sample (`1,000–5,000` health claim records, cashless and reimbursement) across `F-15a`, `F-15b`, and `F-15c`:
  - Masked Policy Token, Product Type (Individual/Floater/Group), Sum Insured tier, PED declared flag, Waiting Period status.
  - Masked Claim Token, Admission/Discharge dates (or Length of Stay in days), Masked Hospital ID / ROHINI tier, ICD-10 Diagnosis Code, Procedure indicator.
  - Itemized claimed breakup (Room & Nursing `150036`, Surgery/Professional `150037/150121`, Medicines, Non-medical/Other), `Total Amount Claimed` (`150035`), `Total Claim Paid` (`150044`), and Standardized Rejection/Reduction Reason Code (`150047`).
- Exact exclusion of all insurer names, policyholder names, PAN/Aadhaar/ABHA numbers, mobile numbers, street addresses, and exact DOBs.

**2. Purpose, Safeguards & Retention:**
- Used solely offline for schema validation, ICD-10 normalization testing, and severity calibration (`no cloud LLM transmission`, `human-in-the-loop audit only`).
- Stored on encrypted local university/student workstations under **DPDP Act** security guarantees, never redistributed publicly, and purged or archived post-evaluation per IIB Data Policy terms.

Respectfully,  
[Student Name & Enrollment ID] | Guided by [Faculty Advisor Name & Department], ITM Skills University

---

## Draft 2 — IRDAI Health / Statistics Department & Official RTI Application

- **Recipient Authority:** Chief General Manager (Health / Statistics & Research), Insurance Regulatory and Development Authority of India (IRDAI), Sy. No. 115/1, Financial District, Nanakramguda, Hyderabad – 500032
- **Alternative Statutory Route:** Central Public Information Officer (CPIO), IRDAI (`RTI Act, 2005` online portal / CPIO Health & Data Analytics)
- **Subject:** Request for Archival Restoration / Academic Access to Masked `F15A/F15B/F15C` Health Sample Datasets & Non-Confidential Health Claim Reporting Schema (`Health Insurance Data Reporting Manual`)

Respected Sir / Madam,

We respectfully refer to IRDA's Press Release dated **October 12, 2009** (*"Sample Transaction Level Data on Motor and Health Insurance"*, `irda_nov09.pdf`, p. 13) placing `1,00,000` masked sample records each from Health Tables `F15A`, `F15B`, and `F15C` on `sampledata.html` for insurance research. Our verification confirmed that `https://irdaindia.org/sampledata.html` remains online, whereas all six archive files (`motor_health/F15{A,B,C}_{1,2}.zip`) now return `HTTP 404 Not Found`.

**Specific Information / Dataset Requested:**
1. Current archival location or academic researcher application workflow to access a masked `F15A/F15B/F15C` health sample extract (or current successor reporting tables maintained through IIB).
2. Publicly shareable official **Health Insurance Data Reporting Manual / Data Dictionary** (`F-15a`, `F-15b`, `F-15c` field definitions and IRDAI Claim Rejection/Reduction Reason Code Masters) without revealing insurer-confidential commercial data.

*(Note under RTI Act Section 8(1)(d)/(j): The request seeks strictly de-identified statistical schemas and masked academic samples with zero personal data or commercial insurer identifiers.)*

Respectfully,  
[Applicant Name, Institution, Return Address & Email]

---

## Draft 3 — National Health Authority (NHA) Secure Data Environment (SDE)

- **Recipient Authority:** Data Access Committee / Privacy & Analytics Division (`gro.ndhm@nha.gov.in` / NHA Secure Data Environment Portal)
- **Institution:** National Health Authority (NHA), Ministry of Health & Family Welfare, 9th Floor, Tower-1, Jeevan Bharati Building, Connaught Place, New Delhi – 110001
- **Subject:** Research Proposal for Controlled Access inside NHA–IISc Secure Data Environment (SDE) — Evaluating Cashless Pre-Authorisation & Medical Coding Verification under AB PM-JAY HBP 2022 / NHCX FHIR R4

Dear Data Access Committee,

We seek governed sandboxed access inside the **NHA Secure Data Environment (SDE)** (developed with **IISc Bengaluru's Centre for Data for Public Good**) in accordance with the **ABDM Health Data Management Policy (HDMP)** and **NHA Data Privacy Policy**.

**1. Research Scope & Explicit Non-Export Commitment:**
- We do **not** request raw beneficiary downloads outside the SDE. All analysis runs solely inside NHA's isolated SDE notebooks and passes NHA's airlock review for aggregate metrics only.
- **Variables Requested:** De-identified PM-JAY encounter dates (length of stay), State/Tier category (`X/Y/Z`), ICD-10 diagnosis codes, HBP 2022 package procedure codes, pre-authorization vs final settlement status, claimed amount, approved amount, and medical-audit query/rejection reason categories.

**2. Value to AB-PMJAY & NHCX:**
- Benchmarking deterministic vs LLM-assisted ICD-10 / HBP 2022 procedure consistency checks, query-reduction latency (aligned with NHCX FHIR R4 `ClaimBundle` specs), and strict human-claims-officer preservation without autonomous rejections.

Respectfully,  
[Principal Investigator / Faculty Guide Name], [Co-Investigator / Student Name], ITM Skills University

---

## Draft 4 — Network Hospital / TPA Partner IRB & NDA Collaboration Proposal

- **Recipient Authority:** Institutional Ethics Committee (IEC/IRB) & Medical Records / TPA Billing Department — Partner NABH-Accredited Indian Hospital or IRDAI-Licensed TPA
- **Subject:** Ethics & De-Identification Protocol for Benchmarking Multi-Document AI Cashless Claim Adjudication on Retrospective Hospitalization Records (`DPDP Act` Compliant)

Dear Ethics Committee / Medical Superintendent,

To validate end-to-end OCR extraction, policy sub-limit deduction verification, and medical coding reliability on authentic Indian cashless hospitalization claims, we request IEC/IRB-approved access to a **small retrospective cohort (`50–100` completed anonymized cases)** under a signed Non-Disclosure Agreement (NDA).

**1. Required De-Identified Document Categories (`5` artifacts per claim, Zero PHI):**
1. Redacted Cashless Pre-Authorization / Claim Form (`insurer policy clauses only, zero name/ABHA/phone`).
2. Itemized Final Hospital Bill (preserving daily `room_rent_per_day`, ward category, doctor/surgeon/nursing charges, pharmacy total, and itemizable **consumables / IRDAI List I–IV non-payables**, with patient/doctor names blacked out).
3. Redacted Discharge Summary (admission/discharge dates, length of stay, clinical course, final diagnosis & procedures).
4. Redacted Supporting Lab / Pharmacy Summary (confirming billed diagnostics & medications).
5. Matching Anonymized Policy Coverage Parameters & TPA Settlement Sheet (`sum_insured`, `room_rent_limit` per day, `co_payment_pct`, `consumables_covered`, exclusions, deducted heads, and final approved payout in `INR`).

**2. Mandatory De-Identification & Offline Inference Guarantees:**
- **Zero Direct/Quasi-Identifiers:** Patient name, relative names, MRD/UHID/Aadhaar/PAN, address/PIN, contact numbers, employer names, and exact hospital registration stamps redacted at source prior to transfer.
- **Air-Gapped Local Inference Only:** Processed strictly locally (`MacBook Air` / university server using Tesseract OCR and local models, zero external cloud API transmission to Gemini/Groq/OpenAI).
- **Human Authority Rule:** Output serves exclusively as retrospective audit benchmark against historical TPA human settlement decisions.

Respectfully,  
[Faculty Principal Investigator & Student Researcher], ITM Skills University
