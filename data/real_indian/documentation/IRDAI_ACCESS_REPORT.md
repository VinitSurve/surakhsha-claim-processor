# Phase 2 Investigation: IRDAI Public Sample Data Portal & Regulatory Framework

## 1. Historical Origin of `sampledata.html` (`F15A`, `F15B`, `F15C`)

On **October 12, 2009**, IRDA issued a Press Release (*reprinted verbatim in `data/real_indian/raw/reference_pdfs/irda_nov09.pdf`, p. 13*):

> *"One lakh records of each of the above tables randomly selected from the data received by IRDA from insurers (totalling to six lakhs records), are placed on the website sampledata for downloading. In order to maintain the confidentiality and to protect the business interests of the data providers, some of the fields are masked in the data set."*

The prescribed schemas referenced `http://www.tac.org.in/format.html` across three motor tables (`F12A`, `F12B`, `F12C`) and three health tables:
- **Health Table 1:** Policy Data — `F15A`
- **Health Table 2:** Members Data — `F15B`
- **Health Table 3:** Claims Data — `F15C`

Notice also IRDA Circular **IRDA/DC/CIR/19/JULY 09** (July 13, 2009, verified on `https://irdaindia.org/circulartoall/cir_submission_data140709.html`) shifted insurer/TPA data submission from TAC Mumbai to **IRDA Data Centre, Hyderabad** prior to formal constitution of IIB in October 2009.

## 2. Live Verification of `irdaindia.org` and `irdai.gov.in`

| Endpoint Probed | Method | Observed HTTP Status | Content / Blocker |
|---|---|---|---|
| `https://irdaindia.org/` | `curl` / Python | `HTTP 200 OK` | Legacy frameset site (`2009-2010` archive) |
| `https://irdaindia.org/sampledata.html` | `curl` / Python | `HTTP 200 OK` (`8,328` bytes) | HTML index page listing `F15A_1.zip`, `F15A_2.zip`, `F15B_1.zip`, `F15B_2.zip`, `F15C_1.zip`, `F15C_2.zip` |
| `https://irdaindia.org/motor_health/F15A_1.zip` | `curl` | `HTTP 404 Not Found` | Dead link |
| `https://irdaindia.org/motor_health/F15A_2.zip` | `curl` | `HTTP 404 Not Found` | Dead link |
| `https://irdaindia.org/motor_health/F15B_1.zip` | `curl` | `HTTP 404 Not Found` | Dead link |
| `https://irdaindia.org/motor_health/F15B_2.zip` | `curl` | `HTTP 404 Not Found` | Dead link |
| `https://irdaindia.org/motor_health/F15C_1.zip` | `curl` | `HTTP 404 Not Found` | Dead link |
| `https://irdaindia.org/motor_health/F15C_2.zip` | `curl` | `HTTP 404 Not Found` | Dead link |
| `https://irdaindia.org/icd-10.zip` | `curl` | `HTTP 404 Not Found` | Dead link (CII Working Group ICD-10 tool) |
| `https://irdaindia.org/TPACommittee30Apr09.pdf` | `curl` | `HTTP 200 OK` (`367,955` bytes) | Downloaded (`data/real_indian/raw/irdai/TPACommittee30Apr09.pdf`) |
| `https://irdaindia.org/Journal_New/irda_nov09.pdf` | `curl` | `HTTP 200 OK` (`2,606,994` bytes) | Downloaded (`data/real_indian/raw/reference_pdfs/irda_nov09.pdf`) |
| `https://irdai.gov.in/sampledata.html` & `?documentId=9603959` | `curl` | `HTTP/2 403` (`Azure WAF`) | Blocked by Azure Front Door / WAF to automated clients; not bypassed |

## 3. Relevant IRDAI Domain Rules Verified (For Adapter & Policy Alignment)

Although zero transaction-level claim files can be downloaded from IRDAI today, official circulars and reports confirm why Suraksha's rule engine tracks authentic Indian regulatory constructs:
1. **Standardization of Non-Payables (`List I–IV`):** Policy schedules exclude List I personal/comfort items unless covered by a consumables rider (`consumables_covered` boolean in Suraksha's `PolicyCheckExecutor` and `PayoutCalculatorExecutor`), while Lists II–IV bundle specific charges into room/procedure/treatment fees.
2. **TPA Cashless SLA Evolution:**
   - **2009 TPA Committee (`TPACommittee30Apr09.pdf`, pp. 37–39):** Defined legacy 9–14 day processing windows and standard insurer/TPA claim terminology (`Any one illness` 45-day relapse window, 30-day pre-hospitalization norm).
   - **2024 Master Circular on Health Insurance Business (`IRDAI/HLT/CIR/PRO/84/5/2024`, May 29, 2024):** Mandated **1-hour** cashless pre-authorization decisions and **3-hour** final discharge authorization from receipt of final bills.

## 4. Conclusion for Phase 2

`irdaindia.org/sampledata.html` is a retired 2009 archive whose 6 `F15*.zip` files are all `HTTP 404`, and `irdai.gov.in` blocks automated inspection with Azure WAF `403` and delegates sector data warehousing to IIB (`iib.gov.in`). Obtaining `F15A/B/C` microdata requires an official research application to **IIB/IRDAI** (drafted in [ACCESS_REQUEST_DRAFTS.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/documentation/ACCESS_REQUEST_DRAFTS.md)).
