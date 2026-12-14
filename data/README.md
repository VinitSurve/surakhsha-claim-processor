# Suraksha Health Insurance Synthetic Claim Dataset

Reproducible benchmark dataset for the **Suraksha Health Insurance — Planner–Executor Cashless Claim Processing** system.

> **Expanded 2,500-Claim Benchmark:** The expanded `2,500`-claim (`15,985`-PDF) leakage-free synthetic dataset lives separately under [synthetic/expanded/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/README.md), while the preserved `250`-claim regression subset is documented at [synthetic/existing/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/existing/README.md). Real-world CMS records ([real/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/README.md)) and official Indian reference data ([real_indian/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/README.md)) remain completely separate.

## 1. Verified Dataset Counts

- **Random Seed:** `20261206`
- **Primary Claims:** `250`
- **Primary Documents (PDF):** `1250`
- **Preserved Case Study:** `C-7781` (`5` documents; stored separately under `data/case_studies/C-7781/`)
- **Automated Validation Passed:** `True` (Schema errors: `0`, File errors: `0`, Financial errors: `0`, Split leakage: `False`)

### Split Breakdown

| Split | Claims | Documents |
|---|---:|---:|
| `train` | 175 | 875 |
| `validation` | 37 | 185 |
| `test` | 38 | 190 |

## 2. Document Format & Scan Profile Distribution

| Scan / Render Profile | Document Count |
|---|---:|
| `clean_scan` | 162 |
| `digital_clean` | 585 |
| `faint_text_scan` | 104 |
| `low_res_scan` | 124 |
| `noisy_blurred_scan` | 139 |
| `obscured_amounts_scan` | 9 |
| `skewed_scan` | 127 |

## 3. Scenario Matrix (21 Scenarios)

| Scenario | Claims |
|---|---:|
| `co_payment_applicable` | 12 |
| `complete_valid` | 40 |
| `conflicting_dates` | 12 |
| `duplicate_bill` | 20 |
| `duplicate_procedures` | 9 |
| `excluded_consumables` | 12 |
| `human_review_required` | 9 |
| `inconsistent_diagnosis` | 10 |
| `incorrect_bill_totals` | 12 |
| `invalid_policy_number` | 11 |
| `mismatched_identifiers` | 12 |
| `missing_claim_form` | 7 |
| `missing_discharge_summary` | 7 |
| `missing_hospital_bill` | 6 |
| `missing_or_unreadable_amounts` | 9 |
| `multi_doc_inconsistent_values` | 11 |
| `policy_expired` | 11 |
| `room_rent_limit_exceeded` | 12 |
| `suspicious_claim_patterns` | 9 |
| `unrecognized_medical_codes` | 10 |
| `unusually_high_billing` | 9 |

## 4. Measured Pipeline Evaluation Results

- **Evaluated Splits:** `validation, test` (75 claims / 375 documents)
- **Document Classification Accuracy:** `1.0`
- **Overall Field Extraction Accuracy:** `0.9979`
- **Missing-Document Detection Accuracy:** `1.0`
- **Cross-Document Consistency Precision / Recall:** `0.8571` / `1.0`
- **Policy Validation Accuracy:** `1.0`
- **Payout Exact Match Accuracy (±1 INR):** `1.0` (MAE: `INR 0.0`)
- **Human-Review Escalation Accuracy (P / R):** `1.0` (`1.0` / `1.0`)
- **End-to-End Outcome Accuracy:** `1.0`
- **Fraud Risk Level Accuracy:** `0.9733` (`confirmed_fraud` always False: `True`)

### OCR Quality by Scan Profile

| Scan Profile | Docs | Mean CER | Mean WER | Key Token Recall | Mean OCR Confidence |
|---|---:|---:|---:|---:|---:|
| `clean_scan` | 39 | 0.2459 | 0.3157 | 0.9744 | 0.9402 |
| `digital_clean` | 188 | 0.0 | 0.0 | 1.0 | 1.0 |
| `faint_text_scan` | 35 | 0.2755 | 0.3423 | 0.969 | 0.9393 |
| `low_res_scan` | 41 | 0.2463 | 0.3162 | 0.9797 | 0.941 |
| `noisy_blurred_scan` | 44 | 0.2752 | 0.3463 | 0.9545 | 0.9382 |
| `obscured_amounts_scan` | 2 | 0.357 | 0.4681 | 0.75 | 0.8944 |
| `skewed_scan` | 26 | 0.2895 | 0.3644 | 0.9776 | 0.9399 |

### Supplementary External OCR Benchmark (CORD v2, CC BY 4.0)

- **Samples Evaluated:** `25` real receipt images (`naver-clova-ix/cord-v2 (CC-BY-4.0)`)
- **Raw Tesseract Mean CER / WER:** `0.6362` / `0.9567` (mean OCR confidence: `0.4599`)

## 5. Reproducible Commands

```bash
uv run python scripts/build_dataset.py
uv run python scripts/validate_dataset.py
uv run python scripts/evaluate_pipeline.py --splits validation test
uv run python scripts/generate_dataset_report.py
uv run python scripts/process_claim.py --claim-id C-7781
```

See [SOURCES_AND_LICENSES.md](sources/SOURCES_AND_LICENSES.md) for external dataset provenance and license compliance.
