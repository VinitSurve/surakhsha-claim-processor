# Suraksha Expanded Synthetic Cashless Health Insurance Dataset (`2,500` Claims)

> [!IMPORTANT]
> **Explicit Synthetic Disclosure:** Every claim record (`CLM-0001`–`CLM-2500`) and PDF artifact indexed by this benchmark is **100% `SYNTHETIC`** (`data_origin: "SYNTHETIC_GENERATED_SURAKSHA_EXPANDED"` for the `2,250` newly generated claims). Zero real-world CMS records ([data/real/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/README.md)) or official Indian Health Insurance Audit artifacts ([data/real_indian/README.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/README.md)) are modified or merged into this benchmark.

## 1. Benchmark Composition

| Cohort | Claim Range | Claims | Canonical PDFs | Supplemental `extras/` PDFs | Total PDFs | Status |
|---|---|---:|---:|---:|---:|---|
| Existing Primary Synthetic | `CLM-0001`–`CLM-0250` | `250` | `1,250` | `0` | `1,250` | Preserved untouched (`legacy` location) |
| Newly Generated Expanded (`9` batches × `250`) | `CLM-0251`–`CLM-2500` | `2,250` | `11,135` | `3,600` | `14,735` | Deterministic Python + `Decimal` oracle |
| **Combined 2,500 Benchmark** | **`CLM-0001`–`CLM-2500`** | **`2,500`** | **`12,385`** | **`3,600`** | **`15,985`** | **Leakage-free `70/15/15` splits** |
| Preserved Case Study | `C-7781` | `1` *(separate)* | `5` | `0` | `5` | Preserved untouched |

- **Zero API Cost Synthesis:** `0` Groq/Gemini calls, `0` tokens, **`$0.00`** cost (`seed: 20261214`).
- **Splits (`2,500` total):** `development = 1,750` (`70.0%`), `validation = 375` (`15.0%`), `held_out_test = 375` (`15.0%`), partitioned strictly by family/patient group ID (`patient_group_id`) with `0` cross-split `claim_id`, `patient_id`, or `policy_id` leakage.

## 2. Directory Structure

```text
data/synthetic/expanded/
├── README.md
├── manifests/
│   ├── api_cost_report.json
│   ├── batch_logs.json
│   ├── claims_2500.csv
│   ├── documents_expanded.csv
│   ├── expanded_claim.schema.json
│   ├── expanded_dataset_summary.json
│   └── sha256_manifest.json          # 19,235 SHA-256 hashes (claims, GT JSONs, PDFs)
├── splits/
│   ├── split_manifest.json
│   └── split_methodology.md
├── reports/
│   ├── API_COST_REPORT.md
│   ├── DATASET_SCHEMA_AND_MAPPING.md
│   ├── DOCUMENT_QUALITY_REPORT.md
│   ├── EXECUTOR_EVALUATION_REPORT.md
│   ├── PLANNER_REPLANNING_REPORT.md
│   ├── SCENARIO_DISTRIBUTION_REPORT.md
│   ├── api_cost_report.json
│   ├── executor_evaluation.json
│   └── planner_replanning_evaluation.json
├── claims/         # (git-ignored local JSONs CLM-0251..CLM-2500)
├── ground_truth/   # (git-ignored independent Decimal GT CLM-0251..CLM-2500)
└── documents/      # (git-ignored PDFs under {development,validation,held_out_test}/<claim_id>/)
```

*(Large binary PDFs and raw per-claim JSONs live locally and are regenerated identically with `uv run python scripts/build_expanded_dataset.py`.)*

## 3. Verified Summary Metrics (`2,500` Claims)

- **Integrity & Financial Validation:** `validation_passed = true` (`0` schema errors, `0` independent `Decimal` `ROUND_HALF_EVEN` errors, `0` PyMuPDF read errors across `14,735` new PDFs, `0` cross-split leaks).
- **Combined 5-Executor Evaluation (`2,500` claims, `0` runtime errors, [before_after_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/before_after_evaluation_report.md)):**
  - `100.0%` valid Planner DAGs (`2,500/2,500`) + `6/6` negative DAG rejections + `9/9` operational failure / bounded `max_replans=2` stress tests + human-only approval authority enforced (`AUTO-EXECUTOR-01` blocked).
  - `100.0%` document classification, `99.70%` field extraction (`13` fields), `100.0%` missing-document detection, `99.68%` policy validation, `99.68%` medical validation, **`94.72%`** overall end-to-end outcome match (`96.24%` exact payout match, `Rs. 3,110.10` MAE), `0.9669` fraud binary F1 (`precision = 0.9419, recall = 0.9932`), `0.8682` fraud 3-class Macro-F1, `0.9581` fraud PR-AUC, `0.1070` Brier score, `confirmed_fraud = false` across all `2,500` claims, and `PENDING_HUMAN_DECISION` preserved across all `2,500` claims.
  - **Expanded Core-Compatible Subset (`1,880` claims):** **`98.09%`** end-to-end outcome match (`98.19%` exact payout match, `Rs. 1,530.34` MAE) after resolving the `100%` co-payment parser bug on `zero_payable_claim`.
  - **Expanded Extended-Policy-Gap Subset (`370` claims):** **`75.68%`** outcome match (`85.41%` payout exact match, `Rs. 10,834.59` MAE, `99.69%` policy validation, `0.8750` fraud binary F1, `0.8831` PR-AUC) after implementing deductibles, ICU caps, disease sub-limits, waiting periods, explicit exclusions, `ClaimHistoryStore`, Option 1 PDF parity, and fraud calibration fixes.

## 4. Detailed Reports & Reproduction

- [SCENARIO_DISTRIBUTION_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/SCENARIO_DISTRIBUTION_REPORT.md)
- [DATASET_SCHEMA_AND_MAPPING.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/DATASET_SCHEMA_AND_MAPPING.md)
- [DOCUMENT_QUALITY_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/DOCUMENT_QUALITY_REPORT.md)
- [EXECUTOR_EVALUATION_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/EXECUTOR_EVALUATION_REPORT.md)
- [PLANNER_REPLANNING_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/PLANNER_REPLANNING_REPORT.md)
- [API_COST_REPORT.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/API_COST_REPORT.md)
- [split_methodology.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/splits/split_methodology.md)

```bash
# Regenerate all 2,250 expanded claims across 9 deterministic batches ($0.00 cost)
uv run python scripts/build_expanded_dataset.py

# Run complete integrity, independent Decimal oracle, PDF, and leakage verification
uv run python scripts/validate_expanded_dataset.py

# Run full 2,500-claim 5-executor, OCR, and Planner/Replanning evaluation
uv run python scripts/evaluate_expanded_dataset.py --workers 8

# Run automated offline tests for expanded dataset
uv run python -m unittest tests/test_expanded_dataset.py -v
```
