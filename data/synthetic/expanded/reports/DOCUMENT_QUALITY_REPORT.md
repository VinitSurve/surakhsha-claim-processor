# Document Quality & OCR Evaluation Report (`15,985` Combined Synthetic PDFs)

Machine-readable source: [executor_evaluation.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/executor_evaluation.json) and [expanded_dataset_summary.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/manifests/expanded_dataset_summary.json).

All PDFs across both the legacy primary benchmark (`1,250` PDFs) and the expanded synthetic dataset (`14,735` PDFs) carry explicit `SYNTHETIC` identifiers and were verified by PyMuPDF (`0` unreadable/corrupted files).

## 1. Document Packet Volume & Diversity (`2,250` New Claims)

- **Canonical Document PDFs Generated:** `11,135`
  - **Digital PDFs (`digital_clean`):** `8,525` (`76.56%`)
  - **Scanned / Degraded PDFs (`8` scan profiles, 165 DPI rasterized):** `2,610` (`23.44%`)
- **Supplemental Section 5 Artifacts (`extras/`):** `3,600` PDFs (`900` claims = `40.0%` × `4` docs: `preauth_request`, `admission_note`, `room_icu_charges`, `settlement_statement`)
- **Total New Synthetic PDFs:** `14,735` (`15,985` combined with `1,250` existing PDFs; plus preserved Case Study [C-7781](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/case_studies/C-7781/) with `5` PDFs)
- **Multi-Page Itemized Hospital Bills:** `190` newly generated claims (`complete_valid_long_stay`, `multi_diagnosis_multi_procedure`, `surgical_complication_stay`)
- **Format Diversity:** `6` color/table layout variants (`layout_0`–`layout_5`), `3` typography families (`Helvetica`, `Times-Roman`, `Courier`), `4` date formats (`%d/%m/%Y`, `%d-%b-%Y`, `%Y-%m-%d`, `%d.%m.%Y`), `4` INR currency styles (`rs_dot`, `inr_prefix`, `rs_slash`, `indian_lakh`).

## 2. Scan Profile Distribution & Measured Tesseract OCR Quality (`2,500` Claims)

*(Measured across `12,385` canonical claim PDFs ingested through `ClaimPipelineRunner` using PyMuPDF direct text for `digital_clean` and Tesseract `5.5.4` for scanned profiles; Character Error Rate (CER) and Word Error Rate (WER) compare extracted/OCR text against pre-rasterization ground-truth text).*

| Scan Profile | New PDFs (`CLM-0251`–`CLM-2500`) | Combined Docs (`2,500` Claims) | Mean CER | Mean WER | Mean OCR Confidence |
|---|---:|---:|---:|---:|---:|
| `digital_clean` | `8,525` | `9,110` | `0.0000` | `0.0000` | `1.0000` |
| `clean_scan` | `513` | `675` | `0.3251` | `0.3479` | `0.9391` |
| `low_res_scan` | `465` | `589` | `0.3275` | `0.3504` | `0.9342` |
| `skewed_scan` | `447` | `574` | `0.3288` | `0.3527` | `0.9349` |
| `noisy_blurred_scan` | `386` | `525` | `0.3333` | `0.3579` | `0.9373` |
| `rotated_scan` | `377` | `377` | `0.3450` | `0.3569` | `0.9280` |
| `faint_text_scan` | `240` | `344` | `0.3256` | `0.3558` | `0.9389` |
| `handwritten_annotated_scan` | `122` | `122` | `0.3637` | `0.3933` | `0.9207` |
| `obscured_amounts_scan` | `60` | `69` | `0.3884` | `0.3942` | `0.8718` |

## 3. Downstream Extraction & Resilience Findings

1. **Document Classification Accuracy:** **`100.0%` (`1.0000`)** across all `2,500` claims (`existing_250`, `expanded_core_compatible`, and `expanded_extended_policy_gap`).
2. **Structured Field Extraction (`2,500` claims, `13` fields):** **`99.70%` (`0.9970`)** overall (`claim_id`, `patient_id`, `stay_days`, `consumables`, `deductible`, `icu_limit_per_day`, `disease_sublimit` at `100.0%`; `room_rent_per_day` at `99.94%`; `medicines` at `99.89%`; `doctor_nursing`, `policy_id`, `printed_bill_total` at `99.78%`; `co_payment_pct` at `97.56%`, `100.0%` on legacy and `99.78%` on core claims, with `40` expected blanks on `missing_policy_information`).
3. **Stress-Test Robustness (`degraded_scan_ocr_challenge`):** On `50` deliberately stressed scanned packets combining low resolution, noise/blur, faint contrast, skew, and rotation (`2.5°–4.0°`), `ClaimPipelineRunner` achieved **`96.0%` (`48/50`)** exact outcome and payout match (`2` escalated cases arose from genuine Tesseract space-insertion around INR comma grouping such as `Rs 85, 900/-`).
4. **Unreadable Amount Detection (`missing_or_unreadable_amounts`):** `obscured_amounts_scan` drove OCR confidence down to `0.8718` (and missing monetary fields), yielding **`100.0%` (`54/54`)** escalation accuracy.
