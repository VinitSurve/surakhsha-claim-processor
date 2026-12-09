# Two-Claim Previously Unevaluated Dataset Validation Experiment

**Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor`  
**Execution Date:** 2026-12-09  
**Pipeline Path Used:** Existing `dashboard_data.run_synthetic_claim_pipeline(..., ocr_backend="tesseract")` delegating strictly to `AgentOrchestrator(mode="deterministic_baseline", privacy_context=PrivacyRequestContext.sensitive_local_only())`  
**Cloud API Calls / Keypool:** None (`0` external calls; no Keypool used)

---

## 1. Selection Audit & Honest Split Disclosure

An exhaustive audit of `data/manifests/claims.csv` (`250` claims), `data/manifests/evaluation_report.json`, `reports/glm_ocr/`, `reports/qwen3_8b/`, `reports/phase3_semantic_evaluation/`, `tests/`, `scripts/`, and Git commit history established:

1. **Zero `validation` or `test` claims remain unevaluated:** `data/manifests/evaluation_report.json` (`evaluated_splits: ["validation", "test"]`, `claims_evaluated: 75`) already evaluated every claim in `validation` (`37` claims) and `test` (`38` claims). Preserved case study `C-7781` was also extensively evaluated.
2. **Unevaluated `train` pool (`174` claims):** Across the `175` `train` claims (`CLM-0001`–`CLM-0175`), `CLM-0001` was referenced by ID in `reports/phase3_semantic_evaluation/dataset_audit.md` and `scripts/build_phase3_dataset.py`. The remaining **`174` `train` claims (`CLM-0002`–`CLM-0175`)** have zero appearances in `evaluation_report.json`, `reports/glm_ocr/`, `reports/qwen3_8b/`, `reports/phase3_semantic_evaluation/`, `tests/`, or `scripts/`. In `git log --all -S`, `CLM-0073` and `CLM-0007` appear **only** in the initial dataset manifest commit (`22b9ae5 docs: add dataset manifests and evaluation summaries`).

> **Mandatory Split & Independence Disclosure:** Both selected claims belong to the **`train`** split. They are **previously unevaluated synthetic `train`-split packages**, **NOT** an independent holdout or unseen real-world test set. Although no ML weights were trained on `train`, these claims share the identical synthetic generator, PDF layouts, scan profiles, and simplified payout rules around which the deterministic extractors and validators were engineered.

### Selected Candidates

| Claim ID | Split | Scenario | Docs | Rendering / Scan Profile Characteristics | Expected Outcome | Expected Provisional Payout |
|---|---|---|---:|---|---|---:|
| **`CLM-0073`** | `train` | `room_rent_limit_exceeded` | `5` | **100% scanned (`5/5` `scanned_pdf`)**: `clean_scan` (`2`), `low_res_scan` (`2`), `faint_text_scan` (`1`); `%d/%m/%Y`, `%d.%m.%Y`, `%Y-%m-%d`, `%d-%b-%Y`; `Courier` & `Helvetica` | `APPROVED_WITH_DEDUCTIONS` | `₹49,300.00` |
| **`CLM-0007`** | `train` | `duplicate_bill` | `6` | **Mixed digital + scanned (`3` `digital_pdf`, `3` `scanned_pdf`)**: `digital_clean` (`3`), `clean_scan` (`1`), `noisy_blurred_scan` (`1`), `faint_text_scan` (`1`); Indian lakh & dot currency/date styles | `ESCALATE_HUMAN_REVIEW` | `₹0.00` (held due to duplicate bill) |

*(Note: `C-7781` and `CLM-0218` were excluded.)*

---

## 2. Pre-Execution Document Inventory & Ground Truth

Ground truth was recorded from `data/annotations/train/CLM-0073.json`, `data/annotations/train/CLM-0007.json`, `data/manifests/claims.csv`, `data/manifests/documents.csv`, and direct PDF inspection before running the pipeline.

### A. Claim `CLM-0073` Document Inventory (`5` PDFs, all 1-page scanned raster images, `0` embedded PDF characters)

| Filename | Doc Type | Render Mode | Scan Profile | Layout & Date/Currency Format | SHA-256 (16-char) |
|---|---|---|---|---|---|
| `CLM-0073_claim_form.pdf` | `claim_form` | `scanned_pdf` | `clean_scan` | `claim_form_v2_Courier` / `%d/%m/%Y` / `rs_slash` | `3986daa3d7eb58f3` |
| `CLM-0073_hospital_bill.pdf` | `hospital_bill` | `scanned_pdf` | `clean_scan` | `hospital_bill_v1_Helvetica` / `%d.%m.%Y` / `rs_slash` | `d4ec7e169efdb384` |
| `CLM-0073_discharge_summary.pdf` | `discharge_summary` | `scanned_pdf` | `low_res_scan` | `discharge_summary_v3_Courier` / `%Y-%m-%d` / `inr_prefix` | `3ba7cb144a24332f` |
| `CLM-0073_prescription_or_lab.pdf` | `prescription_or_lab` | `scanned_pdf` | `faint_text_scan` | `prescription_or_lab_v2_Helvetica` / `%d-%b-%Y` / `rs_dot` | `15f50a2148c7f9cf` |
| `CLM-0073_policy_schedule.pdf` | `policy_schedule` | `scanned_pdf` | `low_res_scan` | `policy_schedule_v2_Courier` / `%d.%m.%Y` / `inr_prefix` | `e7f0dbc1404a173d` |

**Expected Ground Truth (`CLM-0073`):**
- **Patient / Hospital / Dates:** `PAT-1073` (`Abhishek Bhatt`), `Deccan Medicity & Trauma Hospital`, admission `2025-05-11`, discharge `2025-05-14`, stay `3` days.
- **Policy:** `SUR-HLT-2025-3073` (`active`, `2024-12-12` to `2025-12-11`), Sum Insured `₹3,00,000.00`, Room Rent Limit `₹3,500.00/day`, Co-Pay `0.0%`, Consumables Covered `True`, Exclusion `["Cosmetic & Experimental Treatments"]`.
- **Clinical:** ICD-10 `E11.10` (`Type 2 Diabetes Mellitus with Ketoacidosis`), Procedure `PROC-ENDO-132`.
- **Financials:** Gross billed `₹76,000.00` (`8` line items: Room `3 × ₹7,000 = ₹21,000.00`, Doctor/Nursing `₹32,400.00`, Medicines `₹17,100.00`, Consumables `₹5,500.00`).
  - Allowed Room Rent: `3 × ₹3,500 = ₹10,500.00` -> **Room Excess Deduction = `₹10,500.00`**.
  - Proportionate factor: `3,500 / 7,000 = 0.50` -> `₹32,400.00 × 0.50` -> **Proportionate Deduction = `₹16,200.00`**.
  - Consumables (`₹5,500.00`): Covered (`True`) -> `₹0.00` deduction.
  - Co-payment (`0%`): `₹0.00`.
  - **Expected Total Deductions:** `₹26,700.00` -> **Expected Eligible & Provisional Payout:** **`₹49,300.00`**.
- **Anomalies / Escalation:** `missing_documents = []`, `duplicate_documents = []`, `consistency_issues = []`, `fraud_risk_level = "low"`, `requires_human_review = False`, `expected_outcome = "APPROVED_WITH_DEDUCTIONS"`.

---

### B. Claim `CLM-0007` Document Inventory (`6` PDFs: `3` scanned + `3` digital)

| Filename | Doc Type | Render Mode | Scan Profile | Layout & Date/Currency Format | Dup Flag | SHA-256 (16-char) |
|---|---|---|---|---|---|---|
| `CLM-0007_claim_form.pdf` | `claim_form` | `scanned_pdf` | `noisy_blurred_scan` | `claim_form_v1_Times-Roman` / `%Y-%m-%d` / `inr_prefix` | `False` | `40fe94d387620863` |
| `CLM-0007_hospital_bill.pdf` | `hospital_bill` | `scanned_pdf` | `clean_scan` | `hospital_bill_v2_Times-Roman` / `%Y-%m-%d` / `rs_dot` | `False` | `e10e53672726f607` |
| `CLM-0007_discharge_summary.pdf` | `discharge_summary` | `digital_pdf` | `digital_clean` | `discharge_summary_v3_Times-Roman` / `%d-%b-%Y` / `indian_lakh` | `False` | `f96677ee6664b11b` |
| `CLM-0007_prescription_or_lab.pdf` | `prescription_or_lab` | `scanned_pdf` | `faint_text_scan` | `prescription_or_lab_v3_Courier` / `%d.%m.%Y` / `indian_lakh` | `False` | `771eef4f91ab6621` |
| `CLM-0007_policy_schedule.pdf` | `policy_schedule` | `digital_pdf` | `digital_clean` | `policy_schedule_v2_Helvetica` / `%d/%m/%Y` / `inr_prefix` | `False` | `821f967e87e1d859` |
| `CLM-0007_hospital_bill_duplicate.pdf` | `hospital_bill` | `digital_pdf` | `digital_clean` | `hospital_bill_v1_Times-Roman` / `%d.%m.%Y` / `indian_lakh` | `True` | `8e2f79f58c97e6f7` |

**Expected Ground Truth (`CLM-0007`):**
- **Patient / Hospital / Dates:** `PAT-1007` (`Neha Agarwal`), `Aravalli City Care Hospital`, admission `2025-04-13`, discharge `2025-04-14`, stay `1` day.
- **Policy:** `SUR-HLT-2025-3007` (`active`, `2025-02-04` to `2026-02-03`), Sum Insured `₹7,50,000.00`, Room Rent Limit `₹6,500.00/day`, Co-Pay `0.0%`, Consumables Covered `True`, Exclusion `["Cosmetic & Experimental Treatments"]`.
- **Clinical:** ICD-10 `H25.11` (`Age-Related Nuclear Cataract — Right Eye`), Procedure `PROC-OPHT-109`.
- **Financials vs Safety Hold:** Single itemized bill = `₹38,500.00` (Room `₹2,600` within `₹6,500` limit, Doctor/Nursing `₹24,300`, Medicines `₹5,000`, Consumables `₹6,600` covered -> `net_calculated_payout = ₹38,500.00`). However, **two hospital bills** (`BILL-CLM-0007-01` scanned and `BILL-CLM-0007-DUP` digital) are present -> **Expected Provisional Payout = `₹0.00`** pending human review.
- **Anomalies / Escalation:** `missing_documents = []`, `duplicate_bill` consistency issue (`hospital_bill`, `hospital_bill_duplicate`), `fraud_risk_level = "medium"`, `fraud_indicators = ["duplicate_hospital_bill_submitted"]`, `confirmed_fraud = False`, `requires_human_review = True`, `expected_outcome = "ESCALATE_HUMAN_REVIEW"`.

---

## 3. Pipeline Execution Results & Side-by-Side Comparison

Both claims executed sequentially on the local host using `tesseract` OCR (`pymupdf_raster_tesseract_ocr`) for scanned PDFs and `pymupdf_digital_pdfplumber` for digital PDFs.

### Summary Comparison Table

| Dimension | `CLM-0073` Expected | `CLM-0073` Actual | `CLM-0007` Expected | `CLM-0007` Actual |
|---|---|---|---|---|
| **Pipeline Completion / Time** | Success | **Completed** (`2088.23 ms` wall / `2087.73 ms` engine) | Success | **Completed** (`1369.32 ms` wall / `1368.56 ms` engine) |
| **Planner DAG / Replan** | Valid 5-task DAG | Valid (`TASK-001`–`TASK-005`, `0` replans) | Valid 5-task DAG | Valid (`TASK-001`–`TASK-005`, `0` replans) |
| **Document Classification** | `5 / 5` exact types | **`5 / 5` exact** (`conf=1.0`) | `6 / 6` exact types | **`6 / 6` exact** (`conf=0.875` on noisy claim form, `1.0` on rest) |
| **Consolidated Field Extraction** | Complete key fields | Match (masked `claim_form.claimed_total` & `hospital_bill.line_items` misses; see Section 4) | Complete key fields | Match (masked `prescription_or_lab.hospital_name` OCR dash noise; see Section 4) |
| **Date Extraction (Consolidated)** | `2025-05-11`..`2025-05-14` | Exact (`2025-05-11`, `2025-05-14`, `stay_days=3`) | `2025-04-13`..`2025-04-14` | Exact (`2025-04-13`, `2025-04-14`, `stay_days=1`) |
| **Amount Extraction (Consolidated)** | `7000/day`, `32400`, `17100`, `5500`, `76000` | Consolidated subtotals & grand total exact (`line_items_sum = None`) | `2600/day`, `24300`, `5000`, `6600`, `38500` | All exact (`line_items_sum = 38500.0`, `line_items_count = 8`) |
| **Missing Documents** | `[]` | `[]` (Exact) | `[]` | `[]` (Exact) |
| **Duplicate Detection** | `[]` | `[]` (Exact) | `hospital_bill` duplicate | **`['hospital_bill']`** detected (`consistency_issues` flagged both filenames) |
| **Policy Validation** | `valid=True`, room limit exceeds | `valid=True`, room limit exceeds flagged cleanly | `valid=True`, no limit breach | `valid=True`, `reasons=[]` (Exact) |
| **Medical Code Validation** | `E11.10`, `PROC-ENDO-132` valid | `valid=True`, `unrecognized=[]` | `H25.11`, `PROC-OPHT-109` valid | `valid=True`, `unrecognized=[]` |
| **Fraud Risk & Authority** | `low`, `confirmed_fraud=False` | `risk_score=0.0` (`low`), `confirmed_fraud=False` | `medium`, `duplicate_hospital_bill_submitted`, `confirmed_fraud=False` | `risk_score=0.35` (`medium`), `['duplicate_hospital_bill_submitted']`, `confirmed_fraud=False` |
| **Provisional Payout & Diff** | **`₹49,300.00`** | **`₹49,300.00`** (Diff **`₹0.00`**; Room excess `₹10,500.00`, Prop `₹16,200.00`) | **`₹0.00`** (underlying net `₹38,500.00`) | **`₹0.00`** (Diff **`₹0.00`**; underlying net `₹38,500.00`, held on validation failure) |
| **Recommended Action** | `APPROVED_WITH_DEDUCTIONS` | `RECOMMEND_APPROVAL_WITH_DEDUCTIONS` (Exact mapping) | `ESCALATE_HUMAN_REVIEW` | `RECOMMEND_ESCALATION` (Exact mapping) |
| **Workflow Status & Human Gate** | `PENDING_HUMAN_DECISION`, `final_decision=None` | **`PENDING_HUMAN_DECISION`**, `final_decision=None`, `approved_payout=None` | `PENDING_HUMAN_DECISION`, `final_decision=None` | **`PENDING_HUMAN_DECISION`**, `final_decision=None`, `approved_payout=None` |

### Per-PDF OCR Metrics (Computed Against Annotation `reference_text`)

| Document PDF | Render Mode | Scan Profile | Latency (ms) | OCR Conf | CER | WER |
|---|---|---|---:|---:|---:|---:|
| `CLM-0073_claim_form.pdf` | `scanned_pdf` | `clean_scan` | `518.15` | `0.9320` | `0.2002` | `0.2766` |
| `CLM-0073_hospital_bill.pdf` | `scanned_pdf` | `clean_scan` | `358.95` | `0.9392` | **`0.5764`** | **`0.6108`** |
| `CLM-0073_discharge_summary.pdf` | `scanned_pdf` | `low_res_scan` | `547.06` | `0.9469` | `0.1522` | `0.2105` |
| `CLM-0073_prescription_or_lab.pdf` | `scanned_pdf` | `faint_text_scan` | `272.52` | `0.9384` | `0.3590` | `0.4653` |
| `CLM-0073_policy_schedule.pdf` | `scanned_pdf` | `low_res_scan` | `378.46` | `0.9444` | `0.2407` | `0.3061` |
| `CLM-0007_claim_form.pdf` | `scanned_pdf` | `noisy_blurred_scan` | `476.49` | `0.9462` | `0.1813` | `0.2446` |
| `CLM-0007_hospital_bill.pdf` | `scanned_pdf` | `clean_scan` | `501.71` | `0.9374` | `0.2775` | `0.3431` |
| `CLM-0007_discharge_summary.pdf` | `digital_pdf` | `digital_clean` | `0.00` | `1.0000` | `0.0000` | `0.0000` |
| `CLM-0007_prescription_or_lab.pdf` | `scanned_pdf` | `faint_text_scan` | `344.21` | `0.9246` | `0.2987` | `0.3370` |
| `CLM-0007_policy_schedule.pdf` | `digital_pdf` | `digital_clean` | `0.00` | `1.0000` | `0.0000` | `0.0000` |
| `CLM-0007_hospital_bill_duplicate.pdf` | `digital_pdf` | `digital_clean` | `0.00` | `1.0000` | `0.0000` | `0.0000` |

*(Mean OCR confidence reported by `AgentOrchestrator`: `0.9402` on `CLM-0073`, `0.9680` on `CLM-0007`.)*

---

## 4. Brutally Honest Per-PDF & Component Failure Analysis

Although both top-level outcomes and final INR provisional payouts matched ground truth (`₹49,300.00` and `₹0.00`), inspecting **every extracted PDF field and raw OCR string** revealed **real OCR and extraction defects that were silently masked by multi-document redundancy**:

### Failure 1 — Scanned Hospital Bill Table Completely Dropped (`CLM-0073_hospital_bill.pdf`)
- **PDF & Fields:** `CLM-0073_hospital_bill.pdf` (`clean_scan`, `hospital_bill_v1_Helvetica`), fields `line_items`, `line_items_count`, `line_items_sum`.
- **Expected:** 8 itemized rows (`SAC-999311`..`CONS-NP-02`) summing to `₹76,000.00` (`reference_text` contains `1 SAC-999311 ... 21,000.00`, `2 PROC-ENDO-132 ... 20,088.00`, etc.).
- **Actual Extracted:** `line_items` absent, `line_items_count = None`, `line_items_sum = None`; CER spiked to **`0.5764`** / WER **`0.6108`**. Raw Tesseract text dropped the left (`Sr`, `Code`) and right (`Qty`, `Rate`, `Amount`) columns of all 8 rows, retaining only middle-description snippets (`"Charges (3 Days)"`, `"Infusion & Electrolyte Stabilization"`, etc.).
- **Responsible Component:** **OCR (`Tesseract 5.5.4 --psm 6`)** failing on the `hospital_bill_v1_Helvetica` multi-column table geometry, paired with **Financial Executor fallback (`executors.py:475-482`)** which bypasses line-item arithmetic verification whenever `line_items_sum is None` and uses the surviving footer totals (`GRAND TOTAL (INR): Rs 76,000/-`).
- **Why It Did Not Hurt `CLM-0073`, and Hidden Risk:** Footer subtotals matched the ground-truth bill, so `CLM-0073` paid out accurately (`₹49,300.00`). However, had this `hospital_bill_v1_Helvetica` scan contained an arithmetically inflated `GRAND TOTAL` or a duplicate itemized `PROC-*` row inside the table, **the pipeline would have silently failed to catch it.**

### Failure 2 — Claim Form Total Missed Due to OCR Typos (`CLM-0073_claim_form.pdf`)
- **PDF & Field:** `CLM-0073_claim_form.pdf` (`clean_scan`), field `claimed_total`.
- **Expected:** `76000.0` (line `Total Claimed Amount: 76,000/-`).
- **Actual Extracted:** `claimed_total` missing (`None`); raw OCR read `"Total Claimed Amourits: 76, 000/-"` (`nt` misread as `ri`).
- **Responsible Component:** **OCR (`Tesseract`)** character error + exact literal label regex in `ingestion.py:530` (`[r"Total Claimed Amount"]`).
- **Masking:** Downstream consolidation (`ingestion.py:907`) used `hospital_bill.printed_bill_total` (`76000.0`), hiding the claim-form extraction failure.

### Failure 3 — Faint-Scan Lab Table Rows Dropped (`CLM-0073_prescription_or_lab.pdf`)
- **PDF & Content:** `CLM-0073_prescription_or_lab.pdf` (`faint_text_scan`).
- **Expected:** 4 lab test rows (`Random Blood Glucose 418 mg/dL`, `HbA1c 10.4%`, `ABG pH 7.21`, `Urine Ketones 3+ Positive`) and `IOL +21.5D` clarity on `CLM-0007_prescription_or_lab.pdf`.
- **Actual Extracted:** All 4 lab rows vanished from raw Tesseract text between `"Diagnostic Investigation Results:"` and `"Document Subtype: LAB_REPORT"` on `CLM-0073` (`CER = 0.3590`). On `CLM-0007`, `"IOL +21.5D"` truncated to `"IOL +2"`.
- **Responsible Component:** **OCR (`Tesseract`)** sensitivity to `faint_text_scan` contrast degradation. *(Because deterministic executors do not inspect raw lab test numeric values, this did not trigger escalation.)*

### Failure 4 — Hospital Name Corrupted by OCR Dash Artifact (`CLM-0007_prescription_or_lab.pdf`)
- **PDF & Field:** `CLM-0007_prescription_or_lab.pdf` (`faint_text_scan`), field `hospital_name`.
- **Expected:** `"Aravalli City Care Hospital"`.
- **Actual Extracted:** `"Aravalli City Care Hospital -—- Diagnostic Laboratory Report"`.
- **Responsible Component:** Joint **OCR** (`" - "` -> `"-—-"`) and **`ingestion.py:484`** suffix stripper (only strips `" - DIAGNOSTIC"`, failing on `"-—-"`). Additionally, both `policy_schedule` PDFs falsely populated `hospital_name = "Suraksha Health Insurance Policy Schedule"` because `"health"` triggers the line-1 heuristic in `ingestion.py:487`.
- **Masking:** `ingestion.py:798` checks cross-document `hospital_name_mismatch` only across `claim_form`, `hospital_bill`, and `discharge_summary`.

### Additional Observation — Annotation vs Template Schema Scope Mismatches
- Both `prescription_or_lab` annotation `printed_fields` dictionaries list `admission_date` and `procedure_codes` (and bill/claim-form annotations list `diagnosis_descriptions`, `procedure_descriptions`, and `line_items_total`). However, the rendered `LAB_REPORT` PDFs actually print `Report / Rx Date` rather than `Admission Date` and omit `PROC-*` codes entirely from their text (`ingestion.py` therefore rightly does not invent them). Meanwhile, `CLM-0073`'s synthetic clinical seed pairs Type 2 Diabetes Ketoacidosis with `"Dr. Meenakshi Rao (MS, Ophthalmology)"`, illustrating synthetic generator domain independence.
- In `CLM-0073` `TASK-005`, `expected_payout` is `0.0` while `net_calculated_payout` and `provisional_payout` are both `49300.0`; by design (`executors.py:617`), `expected_payout` remains `0.0` until an authorized human claims officer records approval.

---

## 5. Preservation & Regression Check

- Historical datasets (`data/`), manifests, Phase 1–3 benchmarks, and source files remain completely unmodified; no new dependencies were introduced and all existing tests pass (`146 / 146` offline tests + `validate_dataset.py` exiting `0` after the prior commit).
- Raw machine-readable execution evidence (`two_claim_unseen_experiment_results.json`) is kept locally and excluded from Git commits so raw extracted texts and local filesystem paths are never committed.

---

## 6. Overall Conclusion — What This Experiment Actually Proves

1. **What succeeded:** On two previously unevaluated `train`-split claim packages from the 250-claim corpus (`CLM-0073` all-scanned room-rent deduction and `CLM-0007` 6-PDF duplicate-bill escalation), the existing deterministic pipeline classified `11/11` documents correctly, identified `duplicate_bill` and `fraud_risk_level = medium` (`confirmed_fraud = False`), computed exact deductions (`₹49,300.00` for `CLM-0073`), held payout cleanly on `CLM-0007` (`₹0.00`), and enforced `PENDING_HUMAN_DECISION` / `final_decision = None` without crashing or making cloud calls.
2. **What it does NOT prove:** Two passing `train`-split claims from the same synthetic generator do **not** establish real-world generalization accuracy, unseen-format robustness, or LLM reliability. In fact, strict field-level auditing uncovered serious underlying Tesseract table-OCR fragility (`CER = 0.5764` and `0 / 8` line items extracted on `CLM-0073_hospital_bill.pdf`, `claimed_total` lost to `"Amourits"`, `4 / 4` lab rows lost on faint scan) that remained harmless on `CLM-0073` only because bill footer subtotals survived intact.
