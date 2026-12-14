# Phase 1 Investigation: Insurance Information Bureau (IIB) & ISB Polaris Reference

## 1. Statutory Origin & Mandate (Primary Source Verification)

Inspection of the official IRDA Journal Vol. VII, No. 11 (**November 2009**, saved at `data/real_indian/raw/reference_pdfs/irda_nov09.pdf`, pages 13–14) establishes the statutory origin of IIB:

- **IRDA Order `No.IRDA/TAC/ORDER/Admn/042/10/2009` (October 15, 2009):** Constituted the **Insurance Information Bureau (IIB)** under Section 14(2)(1)(e) of the IRDA Act, 1999 as the *"single point official reference for the entire data requirement on insurance sector"*, inheriting data collection functions previously held by the Tariff Advisory Committee (`TAC`) and IRDA Data Centre in Hyderabad.
- **Confidentiality & Pricing Governance:** The 2009 Order explicitly directs IIB to disseminate data strictly *"as per the Data Policy annexed to this Order"*, ensure *"data obtained, processed and disseminated shall not breach business confidentiality"*, and maintain systems protecting confidentiality.

## 2. Verification of the `iib.gov.in` Portal & Strapi Endpoints

Direct inspection of `https://iib.gov.in/` and its public Next.js/Strapi endpoints revealed:

1. **Explicit Access Restriction on `https://iib.gov.in/contact-us`:**
   > *"⚠️ IIB works only with IRDAI, Insurers & Government Agencies. Please don’t use the Contact Us form for product or personal queries."*
2. **Health Repositories Operated by IIB:**
   - **Transaction Warehouse (`F15A/F15B/F15C`):** Collects transaction-level health data from 31 non-life and standalone health insurers since FY 2003-04 (*Fact Book 2018-19*, p. 3).
   - **Study on Reimbursement Claims (`Study_On_Reimburs_Claims_ad633de8ca.pdf`, p. 6 & p. 10):** Documents **`1,04,38,781` (10.44 million)** paid non-government health claims held in IIB for FY 2019-20 (94% of IRDAI's `1,11,42,695` total), comprising:
     - **Reimbursement:** `62,53,058` claims (`60%`, Rs. 14,938 Cr.)
     - **Cashless:** `32,17,968` claims (`31%`, Rs. 15,266 Cr.)
     - **Cashless + Reimbursement:** `9,53,975` claims (`9%`, Rs. 4,608 Cr.)
     - **Benefit:** `13,780` claims (`<1%`, Rs. 48 Cr.)
     - *(Note on p. 6: excludes Government-sponsored health schemes.)*
   - **ROHINI (`rohini.json`):** Validated registry of **70,000+ network hospitals and daycare centers** across India implemented in 2014 for cashless empanelment and fraud control.
   - **Bima Satark (`bima-satark.json`):** Real-time fraud analytics platform generating **EWST (Early Warning System Triggers)** via APIs across underwriting, policy issuance, and claims, adopted by **22 insurers**.
   - **HI Portability (`hi-portability.json`):** Real-time API data exchange enabling Port-In and Port-Out insurers to share longitudinal policy, member, and claim history (~1 lakh monthly hits).
   - **PIR — Public Insurance Registry (`PIR_Public_Consultation_Paper.pdf`):** Consultation paper proposing privacy-preserving Digital Public Infrastructure (DPI) for insurance under the **DPDP Act**, explicitly raising insurer commercial confidentiality and anonymized PIN-code/trend sharing (Section 10 & Question 8–10, pp. 77–78).
3. **Official DPO & Governance Contacts Observed:**
   - Registered address (`contact-us` / `privacy-policy.json`): *Insurance Information Bureau of India, 1st Floor, APSFC Building, 38/39, Financial District, Nanakramguda, Telangana 500032.*
   - DPO (`privacy-policy.json`, updated May 15, 2026): **Krishan Dev Nidumolu** — `dataprotectionofficer@iib.gov.in`.
   - PIR consultation contact: `pirfeedback@iib.gov.in`.

## 3. Exact Schema Structure Held in IIB (`F15A`, `F15B`, `F15C`)

From `irda_nov09.pdf` (p. 13), `Fact_Book_201819` (p. 3), and the standardized IRDAI/TAC Health Insurance Data Reporting Dictionary (`F-15c`):

| Table | Entity | Core Fields Verified | Missing for Suraksha |
|---|---|---|---|
| **F-15a** | Policy Data | Underwriting office code, policyholder identifiers, location, policy start/expiry, premium, co-insurance, distribution channel | Non-uniform `room_rent_limit` INR/day cap, rider `consumables_covered` boolean, policy wordings/PDFs |
| **F-15b** | Member Data | Member reference key, pre-existing diseases (PED) declared, maternity/baby cover, relationship, occupation, OPD/ambulance riders, waiting periods, entry/exit dates | Standardized exclusion clauses for automated policy executor |
| **F-15c** | Claims Data | `150001` TPA Code, `150002` Insurer Code, `150004` Policy Number, `150025` Claim Number, `150026` Diagnosis Desc, `150027/150057` ICD-10 Code, `150029/150030` Hospital Name & Reg No., Admission/Discharge dates, `150035` Total Amount Claimed, `150036` Room & Nursing Claimed, `150037/150121` Surgery/Professional Claimed, `150042/150043` Pre/Post-Hosp Claimed, `150044/150046` Total Claim Paid, `150047` Rejection/Reduction Reason Code, `150049` TPA Remarks | **Zero document PDFs**, zero itemized daily bills, no isolated `room_rent_per_day`, no consumables split, no discharge narrative |

## 4. Audit of the ISB AMPBA "Polaris" Capstone Reference

- Direct GET to `https://www.isb.edu/content/dam/sites/isb/study-isb/advanced-management-programmes/ampba/capstone-projects/Capstone_Polaris_InsuranceFraudDetection.pdf` returned **`HTTP Error 403: Forbidden`**. Per strict compliance rules, no bypass was attempted.
- Public ISB AMPBA project overview confirms student capstone teams analyze sponsor-provided industry sample datasets for **3 months (~450–500 hours)** under institutional academic agreements.
- The **100,000-record / 56-attribute** IIB study is therefore a **controlled institutional research dataset**, not a redistributable open benchmark, and contains structured merged attributes rather than scanned hospital bills or cashless claim packets.
