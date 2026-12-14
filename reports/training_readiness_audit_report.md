# Suraksha 2,500-Claim Benchmark Audit & ML Training-Readiness Report

> [!IMPORTANT]
> **Audit Mode Notice:** Per instructions, **no production source code (`src/`) was edited** and **no model training / fine-tuning was started** in this phase. All empirical baseline checks (`dev -> validation`) were strictly read-only, leaving `held_out_test` (`375` claims / `1,857` canonical PDFs) untouched.

---

## 1. Root-Cause Audit of Percentage Parsing Bug (`100%` Case)

- **Defect Location:** [ingestion.py#L667-L671](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py#L667-L671)
  ```python
  cp_raw = _line_value_after_label(text, [r"Co-Payment Percentage"])
  if cp_raw:
      m_cp = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", cp_raw)
  ```
- **Failure Mechanism:** Because `\d{1,2}` only accepts `1`–`2` digits before `%`, any `100%` (or `100.0%`) co-payment schedule matches only the trailing two digits `"00%"` -> `float("00") = 0.0%`. Downstream `PolicyCheckExecutor` (`co_pay = 0.0`) and `calculate_payout()` (`co_payment_pct = 0.0`) already handle `100.0` cleanly (verified directly in [test_financials_cost_and_security.py#L120](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_financials_cost_and_security.py#L120)), so the parser truncation alone causes all `45/45` `zero_payable_claim` cases to fail (`0.0%` outcome accuracy, `Rs. 68,471.11` MAE across `2,500` claims; `13/13` failures on `validation`).
- **Secondary Edge Risks Audited:**
  - `O` vs `0` OCR substitution (`"1OO%"` on degraded scans) is handled for rupee amounts in `parse_inr_amount()` ([ingestion.py#L389-L390](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/ingestion.py#L389-L390)), but NOT applied before `%` matching.
  - No `%` validation bounds check guards against malformed values `> 100%` at parse time.
- **Proposed Fix (Awaiting Approval):** Replace `r"(\d{1,2}(?:\.\d+)?)\s*%"` with a dedicated helper `parse_percentage(raw)` normalizing OCR `O->0` within numeric tokens before `%`, matching `r"\b(\d{1,3}(?:\.\d+)?)\s*%"`, clamping/rejecting values outside `[0.0, 100.0]`, and adding unit tests for `0%`, `10%`, `12.5%`, `100%`, `100.0%`, `1OO%`, and invalid `125%`.

---

## 2. Extended-Policy Rules Audit & Proposed Implementation (`370`-Claim Gap)

| Scenario | Count | Currently in Generated PDFs? | Currently in `src/`? | Proposed Engineering Approach |
|---|---:|---|---|---|
| `deductible_applicable` | `45` | **Yes** (`Annual Deductible: Rs. X` in `policy_schedule.pdf`) | No (`0/45` outcome, `Rs. 15,793.33` MAE) | Extract `deductible` in `ingestion.py` (default `0.0` when absent -> zero legacy impact); add `deductible: float = 0.0` in `PolicyCheckExecutor`, `calculate_payout()`, and `PayoutCalculatorExecutor` matching [expanded_oracle.py#L283-L299](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/expanded_oracle.py#L283-L299) (`raw_eligible -> deductible -> sublimit -> available_si -> copay`). |
| `waiting_period_violation` | `40` | **Yes** (`30-Day Initial Waiting Period` in `Policy Exclusions` + dates; verified `adm - start = 5..22d`) | No (`0/40` outcome) | In `PolicyCheckExecutor`, check `"30-day initial waiting period"` against `(admission_date - policy_start_date).days < 30` (distinct from `"24-Month Waiting Period on Pre-Existing Conditions (PED)"` which remains `ped_review_required -> RECOMMEND_ESCALATION`). |
| `non_covered_procedure_exclusion` | `35` | **Yes** (`Explicit Policy Exclusion: Unproven / Non-Payable Elective Procedure`) | No (`0/35` outcome, `Rs. 78,831.43` MAE) | In `PolicyCheckExecutor`, trigger policy invalidity (`RECOMMEND_REJECTION` under `PENDING_HUMAN_DECISION`) only for explicit procedure/treatment exclusions while explicitly excluding baseline `"Cosmetic & Experimental Treatments"`, `"IRDAI Non-Medical Consumables"`, and waiting periods. |
| `insufficient_sum_insured` | `40` | Partial (`Sum Insured` in PDF; `prior_utilized_sum_insured` is cross-claim history) | Partial (`calculate_payout` supports it; `ClaimPipelineRunner` passes `0.0`) | Support optional `ClaimHistoryStore` / `prior_utilized_sum_insured` in `ClaimPipelineRunner` & `PolicyCheckExecutor` while preserving default single-claim signature (`0.0`). |
| `duplicate_claim_attempt` | `45` | No (`24` repeats share `(patient_id, overlapping dates)` across claims) | No (`0/45` outcome, `24/24` FN in fraud) | Wire optional `ClaimHistoryStore` into `ClaimPipelineRunner` & `FraudScoreExecutor` to detect overlapping `(patient_id, admission_date..discharge_date)` across previously seen claims. |
| `icu_limit_exceeded` | `40` | **No** (`icu_limit_per_day` & `icu_excess` omitted from `policy_schedule.pdf` & `hospital_bill.pdf`) | No (`0/40` outcome, `Rs. 8,925.00` MAE) | **Requires PDF parity decision:** Render `"ICU Room Limit"` & ICU stay tariff lines in [expanded_pdf_renderer.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/expanded_pdf_renderer.py) + regenerate expanded PDFs (`~36s`), then extract & deduct `icu_excess` in `ingestion.py` / `financials.py` / `executors.py`. |
| `disease_sublimit_capped` | `40` | **No** (`disease_sublimit` omitted from `policy_schedule.pdf`) | No (`0/40` outcome) | **Requires PDF parity decision:** Render `"Disease Sub-Limit: Rs. X"` in `policy_schedule.pdf` + regenerate expanded PDFs, then extract & apply cap in `financials.py` / `executors.py`. |

*(Note: `missing_policy_information` (`40` claims) already achieves `100.0%` outcome accuracy, and `operational_failure_simulation` (`45` claims) tests bounded `AgentOrchestrator` replanning.)*

---

## 3. Root-Cause Audit: Why Extended-Policy Fraud `F1 = 0.0` (`tp=0, fp=17, fn=24`)

Direct per-claim execution across all `370` `expanded_extended_policy_gap` claims accounted for **100%** of the `0.0` precision, `0.0` recall, and `0.0` F1 score:
- **All `24 / 24` False Negatives:** Every positive (`high`) label in the `370`-claim subset comes exclusively from the `24` repeat admissions in `duplicate_claim_attempt` (`21` initial `low`, `24` repeat `high`). Single-claim directory execution lacks cross-claim memory, so `tp = 0` (`recall = 0.0`).
- **All `17` False Positives (`12` calibration contradictions + `5` OCR artifacts):**
  - **`12` clean digital `insufficient_sum_insured` claims** (`CLM-0324`, `CLM-0524`, `CLM-0692`, `CLM-0721`, `CLM-0743`, `CLM-0861`, `CLM-0958`, `CLM-1056`, `CLM-1716`, `CLM-1865`, `CLM-2085`, `CLM-2304`): [build_expanded_dataset.py#L504-L506](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/build_expanded_dataset.py#L504-L506) forced `doctor_nursing >= 78,200` and `medicines >= 26,400`, which pushed lower-cost templates (e.g., Dengue, Cataract) past `FraudScoreExecutor`'s genuine `>= 2.1x` benchmark outlier rule (`+0.45 -> medium`) while ground truth hardcoded `fraud_risk_level = "low"`.
  - **`5` genuine OCR / unreadable-field FPs:** `CLM-0289` (`26, 400` comma-space OCR glitch -> `bill_arithmetic_discrepancy`), `CLM-2118` & `CLM-2143` (truncated scanned `policy_id: 'SUR-HLT-2026-03'`), `CLM-1686` (scanned letterhead diff), and `CLM-1678` (`obscured_amounts_scan` left `doctor_nursing = 0.0`, causing `consumables / partial_reconciled > 30%` to fire `high_consumables_ratio_over_30pct` despite `unreadable_amounts = True`).
- **Proposed Fraud Remediation:** Wire `ClaimHistoryStore` for `duplicate_claim_attempt`, recalibrate `insufficient_sum_insured` bills below `2.1x` benchmark (adjusting `prior_utilized_sum_insured` cleanly without inflating bills into fraud-outlier territory), and suppress ratio-based `high_consumables_ratio_over_30pct` in `FraudScoreExecutor` when `unreadable_amounts` is `True`.

---

## 4. Data Integrity, Split Isolation, Class Balance & Label Quality Audit

### 4.1 Split Integrity & Zero Leakage Verification (`2,500` Claims, `12,385` Canonical PDFs)
- **Splits (`70% / 15% / 15%`):** `development = 1,750` (`8,671` canonical PDFs), `validation = 375` (`1,857` PDFs), `held_out_test = 375` (`1,857` PDFs).
- **Exact Cross-Split Isolation:** `0` overlapping `claim_id`, `patient_id`, `policy_id`, `patient_group_id`, AND **`0` overlapping canonical PDF SHA-256 hashes** (`8,671` unique in `development`, `1,857` in `validation`, `1,857` in `held_out_test`).
- **Scenario Stratification:** All `41` scenarios (`40` expanded + legacy `complete_valid`) appear in all three splits.
- **External Data Suitability Check:**
  - `data/real/` (`1,000` US CMS claims): `0` PDFs, `0` document classes, `0` INR billing fields, `0` fraud labels (`ground_truth_availability.json`). **Not usable for DocCls, IE, or Fraud supervision.**
  - `data/real_indian/` (`17` regulatory/Ombudsman files): Reference audit only (`0` cashless 5-PDF claims). **Not usable for model training.**

### 4.2 Class Distributions (`development` / `validation` / `held_out_test`)
- **Document Classification (`5` balanced classes across `12,385` PDFs):**
  `claim_form` (`1,714` / `367` / `367`), `hospital_bill` (`1,771` / `379` / `379`), `discharge_summary` (`1,714` / `367` / `367`), `prescription_or_lab` (`1,750` / `375` / `375`), `policy_schedule` (`1,722` / `369` / `369`).
- **Fraud-Risk Classification (`3` imbalanced classes across `2,500` claims):**
  - `low`: `1,912` (`76.48%`) — `1,342` dev / `288` val / `282` test
  - `medium`: `456` (`18.24%`) — `316` dev / `67` val / `73` test
  - `high`: `132` (`5.28%`) — `92` dev / `20` val / `20` test
  - **Label Quality Caveat:** Besides the `12` `insufficient_sum_insured` calibration mismatches above, synthetic `fraud_risk_level` labels are deterministically generated from fixed thresholds (`2.1x`, `>30%`, round `5000`, `duplicate_bill`, etc.), meaning supervised models risk merely distilling known deterministic rules unless class-weighted metrics and out-of-distribution/real samples are introduced later.

---

## 5. Non-Destructive Empirical Baselines (`development -> validation` Only; `held_out_test` Untouched)

All baseline scripts ran purely read-only with `development` fit and `validation` evaluation (`held_out_test` `375` claims untouched):

### 5.1 Task 1 — Document Classification (`validation`, `n = 1,857` PDFs incl. `524` scanned)
| Baseline Model | Evaluation Scope | Accuracy | Macro-F1 | Finding |
|---|---|---:|---:|---|
| Majority Class (`hospital_bill`) | Clean text (`n=1,857`) | `0.2041` | `0.0678` | Trivial floor |
| Keyword Matcher (`classify_document`, no filename) | Live PDF + Tesseract OCR (`n=1,857`) | **`1.0000`** | **`1.0000`** | Saturated even on `524/524` scans |
| Title-Masked Keyword Matcher | Live OCR with document titles stripped (`n=1,857`) | **`1.0000`** | **`1.0000`** | Structural boilerplate keys still uniquely separate types |
| Title-Masked Multinomial NB (fit on `dev`, no filename) | Live Title-Masked OCR (`n=1,857`, `V=5,990+`) | **`1.0000`** | **`1.0000`** | **Synthetic DocCls is already solved by classical linear/keyword baselines** |

### 5.2 Task 2 — Information Extraction (`validation`, `n = 271` readable non-conflicting claims)
Deterministic regex + Tesseract extraction (`ingestion.extract_document_fields`) baseline on `validation`:
- **`1.0000` (`271/271`):** `claim_id`, `consumables`, `doctor_nursing`, `medicines`, `patient_id`, `room_rent_per_day`, `stay_days`
- **`0.9963` (`270/271`):** `printed_bill_total` (`72/73 = 0.9863` on scanned bills)
- **`0.9926` (`269/271`):** `policy_id`
- **`0.9520` (`258/271`):** `co_payment_pct` (**ALL `13` errors = `100%` co-payment truncated to `0.0%` by `\d{1,2}` regex!**)
- *(On stressed multi-page / degraded scenarios across the `2,500`-claim benchmark, end-to-end outcome accuracy drops to `88.75%` on `multi_diagnosis_multi_procedure` and `96.0%` on `degraded_scan_ocr_challenge` due to comma-space OCR glitches and wrapped table drops.)*

### 5.3 Task 3 — Fraud-Risk Classification (`validation`, `n = 375` claims; `low=288, medium=67, high=20`)
| Baseline Model | Feature Set | Accuracy | 3-Class Macro-F1 | Per-Class F1 (`L / M / H`) | Binary (`M+H`) P / R / F1 |
|---|---|---:|---:|---|---|
| Majority Class (`low`) | None | `0.7680` | `0.2896` | `0.8688 / 0.0000 / 0.0000` | `0.0000 / 0.0000 / 0.0000` |
| Softmax Logistic Regression (`dev -> val`) | **Raw billing amounts only** (`6` numeric OCR fields, no rule flags) | `0.8053` | `0.5763` | `0.8868 / 0.0000 / 0.8421` | `0.8889 / 0.1839 / 0.3048` |
| Deterministic `FraudScoreExecutor` | Live OCR + single-claim rules | `0.9440` | `0.8120` | `0.9772 / 0.8874 / 0.5714` | `0.9022 / 0.9540 / 0.9274` |
| Softmax Logistic Regression (`dev -> val`) | Full GT billing + cross-doc + dev overlap flags | `0.9973` | `0.9909` | `0.9983 / 1.0000 / 0.9744` | `1.0000 / 0.9885 / 0.9942` |

- **Crucial Insight:** `medium` risk (`67` val cases) gets **`0.0000` F1** from raw billing amounts alone because `medium` risk is driven primarily by cross-document mismatches (`patient_id`, `policy_id`, `dates`, `duplicate_bill`, `bill_total_mismatch`). Meanwhile `high` reaches `0.8421` F1 from raw tabular billing features alone (`reconciled`, `consumables`), vs `0.5714` in single-claim `FraudScoreExecutor` (which misses cross-claim `duplicate_claim_attempt`).

---

## 6. ML Training-Readiness Plan, Architectures, Environment & Cost Estimate

### 6.1 Task Selection & Model Recommendations
1. **Document Classification (`LOW priority / NOT justified for heavy fine-tuning yet`):**
   - Synthetic templates already score **`1.0000`** with zero-parameter keyword rules and `MultinomialNB`. Only invest in **LayoutLMv3-base** or **TF-IDF + LinearSVC** (as an out-of-domain robustness classifier) if external non-template hospital PDFs/images are acquired.
2. **Information Extraction & OCR Repair (`HIGHEST value ML task`):**
   - **Recommended Model A (Local/Cloud VLM or LLM Extractor):** **Qwen3-4B** or **Qwen3-8B (QLoRA SFT)** mapping noisy raw OCR text -> strict JSON ([DOCUMENT_INTERPRETATION_SCHEMA](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/agent_schemas.py#L105-L199) + extended policy fields `deductible`, `icu_limit_per_day`, `disease_sublimit`), specifically targeting comma-split OCR fixes (`Rs 85, 900/-`), wrapped table recovery, and obscured `null` preservation (zero hallucination).
   - **Recommended Baseline Comparison:** Fix regex bugs cleanly first, then compare **Light Transformer Encoder / DeBERTa-v3-small BIO tagger** or **Qwen3-4B QLoRA** strictly on scanned/degraded packets where regex drops below `100%`.
   - **Evaluation Metrics:** Exact-match per field (monetary ±`Rs. 1.00`), Hallucination Rate on `obscured_amounts_scan` (must predict `null`, **`0%` invented amounts**), and end-to-end downstream payout MAE.
3. **Fraud-Risk Classification (`MEDIUM priority — Tabular + Graph/Cross-Claim Hybrid`):**
   - **Recommended Baseline / Production ML Model:** **Class-Weighted LightGBM / XGBoost** (or scikit-learn `HistGradientBoostingClassifier` / calibrated `LogisticRegression`) trained on combined OCR-extracted monetary ratios + cross-document mismatch counts + `ClaimHistoryStore` temporal overlap features (post-fix of the `12` `insufficient_sum_insured` labels!). Do **NOT** use an `8B` LLM for tabular fraud scoring where calibrated GBDTs run in `< 1 ms` with full SHAP feature explainability for human officers (`confirmed_fraud` strictly `false`).
   - **Evaluation Metrics:** `3`-class **Macro-F1** (primary, due to `5.28%` `high` class imbalance), per-class Recall/Precision, **PR-AUC** (`medium+high`), Brier calibration score, and False Escalation Rate.

### 6.2 Environment Readiness, Training Requirements & Compute/API Cost Estimates
- **Current Environment Gap ([pyproject.toml](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/pyproject.toml)):** `numpy 2.5.5` and `pandas 3.1.2` are installed; `scikit-learn`, `lightgbm`/`xgboost`, `torch`, `transformers`, `peft`, `mlx`, and `mlx_lm` are **NOT yet installed** (need an optional `[ml]` dependency extra cleanly isolated from `[cloud]`). Local Ollama already has `qwen3:4b` (`2.5 GB`), `qwen3:8b` (`5.2 GB`), and `glm-ocr:latest` (`2.7 GB`).
- **Compute & Cost Estimates:**

| Training Workload | Target Hardware | Est. Runtime | Est. API / Cloud Cost |
|---|---|---|---:|
| DocCls + Fraud Tabular Baselines (`TF-IDF+LogReg`, `LightGBM`, `MLP`) | Local MacBook Air M5 (`16 GB` RAM, CPU) | `~1–5 min` | **`$0.00`** |
| Document IE Fine-Tuning (`Qwen3-4B` QLoRA 4-bit via `mlx-lm` on `~1,750`–`5,000` noisy-OCR SFT examples) | Local MacBook Air M5 (`16 GB` unified RAM) | `~30–60 min` (memory-safe with `4B` 4-bit) | **`$0.00`** |
| Document IE Fine-Tuning (`Qwen3-8B` QLoRA `rank=16` via Unsloth / PEFT 4-bit) | Google Colab Tesla T4 (`15 GB` VRAM — *16 GB M5 unified RAM is too tight for 8B PyTorch/LoRA training*) | `~1.5–2.5 hrs` (`~1`–`2` epochs on `5k` examples) | **`$0.00`** (Colab free quota, if available) or **`~$1–$3 USD`** (Colab Pay-As-You-Go) |
| Post-Training Offline Evaluation (`validation` `375` -> one-time final `held_out_test` `375`) | Local Ollama (`qwen3:4b` / `qwen3:8b`) or Groq `openai/gpt-oss-120b` (`~$0.0045/claim`) | `~15–45 min` local | **`$0.00`** local (or **`~$1.70 USD`** full `held_out_test` on paid cloud) |

---

## 7. Proposed Execution Sequence (Awaiting User Approval)

Before starting any fine-tuning or changing production code (`src/`):
1. **Approve Phase A (Code & Rule Fixes in `src/`):**
   - Fix `co_payment_pct` `100%` regex + OCR `O->0` + `[0, 100]` validation in `ingestion.py`.
   - Implement `annual_deductible`, `waiting_period_violation` (30-day initial), `non_covered_procedure_exclusion`, optional `ClaimHistoryStore` (`prior_utilized_sum_insured` + `duplicate_claim_attempt`), and `unreadable_amounts` guard in `FraudScoreExecutor`.
   - Confirm preference for `icu_limit_exceeded` & `disease_sublimit_capped` (**recommended: Option 1** — render `"ICU Room Limit"` & `"Disease Sub-Limit"` into expanded PDFs so OCR extraction works end-to-end, plus fix `insufficient_sum_insured`'s `12` >`2.1x` benchmark outliers in `build_expanded_dataset.py`).
2. **Approve Phase B (Re-run Validation & `2,500`-Claim Benchmark):**
   - Run all offline tests + all 4 dataset validators + `evaluate_expanded_dataset.py --workers 8` cleanly and verify metrics across all `2,500` claims (`0%` held-out test training leakage).
3. **Approve Phase C (Training Setup & First Model Runs):**
   - Add optional `[ml]` dependency extra (`scikit-learn`, `lightgbm`; optional `mlx-lm` for Apple Silicon) and export clean leakage-free training/validation JSONL/Parquet artifacts from `development` (`1,750`) & `validation` (`375`) while keeping `held_out_test` (`375`) locked until final evaluation.
