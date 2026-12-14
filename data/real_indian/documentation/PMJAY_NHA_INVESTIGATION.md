# Phase 3 Investigation: National Health Authority (NHA), AB PM-JAY, and NHCX

## 1. Public Endpoints & Infrastructure Audited

| Resource | Endpoint / Source | Observed Status | What Is Actually Exposed |
|---|---|---|---|
| NHA Main Website | `https://nha.gov.in/` | `HTTP/2 200` (React SPA) | Program info, Strapi CMS pointers (`https://nha.gov.in/strapi`), HBP new inclusion workflows |
| PM-JAY Dashboard | `https://dashboard.nha.gov.in/public/` | `HTTP/2 200` (React SPA) | Aggregate card counts, state/district hospital admissions, public/private splits, top specialties — **zero individual claim records** |
| PM-JAY Legacy Portal | `https://pmjay.gov.in/` | Timed out (`>15s`) | Unreachable directly from host during probe |
| ABDM Portals | `https://abdm.gov.in/`, `:8081/...` | `HTTP 200` HTML / `:8081` blocked | Consent & Health Data Management Policy specs; PDF uploads port `8081` unreachable externally |
| NHCX Sandbox Repo | `github.com/NHA-ABDM/nhcx` | `HTTP 200 OK` (Downloaded `778,285` bytes JSON) | Official Postman collection for `/v1/preauth/submit`, `/v1/claim/submit`, `/v1/claim/on_submit` using encrypted `JWEPayload` (`RSA-OAEP-256` + `A256GCM`) |
| NRCeS FHIR R4 IG | `https://www.nrces.in/ndhm/fhir/r4/StructureDefinition-ClaimBundle.html` | `HTTP 200` (`examples.html` returned `403`) | Authoritative HL7 FHIR R4 `ClaimBundle`, `ClaimResponseBundle`, `DischargeSummaryRecord` structural profiles — schemas only, not real claims |

## 2. Governed Research Access Path: NHA Secure Data Environment (SDE)

Public investigation confirmed that NHA does **not** release downloadable CSVs or PDFs of individual PM-JAY claims. Instead, NHA (with technical collaboration from **IISc Bengaluru's Centre for Data for Public Good**) operates the **NHA Secure Data Environment (SDE)**:

- **No Raw Download:** Researchers cannot export individual beneficiary rows or claim packets via email or open links.
- **Airlock Architecture:** Approved institutions execute Python/SQL analytics against pre-screened **de-identified AB PM-JAY & ABDM datasets inside isolated NHA notebooks**.
- **Output Review:** Aggregate tables and model metrics undergo mandatory NHA airlock review before release.
- **Policy Governance:** Access is regulated by the **ABDM Health Data Management Policy (HDMP)** and **NHA Data Privacy Policy** (grievance/privacy channel `gro.ndhm@nha.gov.in`).

## 3. Structural Comparison: AB PM-JAY vs Private Indemnity Insurance (Suraksha)

Even if research access inside the NHA SDE is granted, PM-JAY claims differ fundamentally from private retail/group indemnity cashless claims modeled by Suraksha:

| Dimension | AB PM-JAY (Government Cashless Assurance) | Suraksha Target (Private Indian Cashless Indemnity) |
|---|---|---|
| **Pricing Model** | Fixed package tariffs under **HBP 2022** (`1,949` procedures across `27` specialties, stratified by City Tier X/Y/Z) | Itemized fee-for-service hospital bill (`room_rent_per_day`, `doctor_nursing`, `medicines`, `consumables`) |
| **Room Rent Cap & Proportionate Cut** | Not applicable — stay/ward bundled inside fixed package | Core deduction logic (Clause `1.2(c)` proportionate reduction across associated medical expenses) |
| **Consumables Exclusion** | Bundled inside HBP package rate | Driven by `consumables_covered` boolean + IRDAI List I non-payables |
| **Co-payment & Individual Bonus** | `0%` co-pay up to Rs. `5,00,000` family cap | Variable `co_payment_pct`, deductible, sum insured + cumulative bonus |
| **Standard Claim Payload** | TMS / NHCX JWE-encrypted FHIR `ClaimBundle` | Multi-PDF cashless package (5 PDFs) or FHIR `ClaimBundle` via **NHCX** |

## 4. Strategic Value of NHCX & HBP 2022

While PM-JAY cannot test Suraksha's proportionate room-rent or consumables calculators directly, **NHA's NHCX FHIR R4 specification (`NHCX_Sandbox_Postman_Collection.json`)** is the national interoperability standard now rolling out across private insurers and TPAs, and **HBP 2022** supplies an authentic Indian 1,949-procedure reference catalog alongside WHO ICD-10.
