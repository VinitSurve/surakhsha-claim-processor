# Evaluation, OCR Benchmarks, Phase 3 Semantics & Cost Comparison

Central source-of-truth ledger: [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md).

---

## 1. Synthetic Datasets vs Auxiliary Real/Reference Inventories

- **Expanded Synthetic Suite (`2,500` claims / `15,985` PDFs / `41` scenarios, [expanded_dataset_summary.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/manifests/expanded_dataset_summary.json)):**
  - Combines `250` preserved primary claims (`CLM-0001`–`CLM-0250`, `1,250` PDFs) + `2,250` expanded claims (`CLM-0251`–`CLM-2500`, `11,135` canonical + `3,600` supplemental PDFs = `14,735` new PDFs).
  - Leakage-free `70% / 15% / 15%` family-grouped splits: **`development = 1,750`**, **`validation = 375`**, **`held_out_test = 375`**.
  - `validate_expanded_dataset.py` passes cleanly (`0` schema, `Decimal`, PDF, or split-leakage errors).
- **Primary Legacy Synthetic Corpus (`250` claims / `1,250` PDFs / `21` scenarios + `C-7781`, [dataset_summary.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/dataset_summary.json)):** `175` train, `37` validation, `38` test (`585` digital / `665` scanned PDFs); `validate_dataset.py` passes (`0` errors).
- **Genuine US CMS Medicare PUF (`1,000` structured rows, `data/real/`):** Selected from `588,415` 2008 BSA Inpatient PUF rows (`700` dev / `150` val / `150` test), **`0` PDFs**, **`0` Indian policy rules** (`NOT EVALUABLE` for 5-PDF adjudication).
- **Indian Reference & Audit Suite (`17` files, `449` Ombudsman narratives, `data/real_indian/`):** Public statutory/FHIR compatibility reference ONLY (`0` genuine itemized Indian 5-PDF cashless packets).

---

## 2. Expanded `2,500`-Claim Full Pipeline Evaluation (`executor_evaluation.json`, Post-Fix)

Evaluated via `scripts/evaluate_expanded_dataset.py` (`ClaimPipelineRunner` + PyMuPDF + Tesseract `5.5.4`, `0` cloud LLM calls) against independent `Decimal` `expanded_oracle.py` ([before_after_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/before_after_evaluation_report.md)):

| Metric | Overall (`2,500`) | Existing Primary (`250`) | Core-Compatible (`1,880`) | Extended-Policy Gap (`370`) | `dev` / `val` / `test` (`1,750 / 375 / 375`) |
|---|---:|---:|---:|---:|---|
| **Policy Validation Acc.** | **`99.68%`** | `99.55%` | `99.70%` | `99.69%` | `99.68%` / `99.39%` / `100.00%` |
| **Medical Validation Acc.** | `99.68%` | `100.00%` | `99.58%` | `100.00%` | `99.68%` / `100.00%` / `99.39%` |
| **Fraud 3-Class Macro-F1** | **`0.8682`** | `0.8487` | `0.8485` | `0.6415` | `0.8691` / `0.8650` / `0.8674` |
| **Fraud Binary F1 (`M+H`)** | **`0.9669`** | `0.9810` | `0.9684` | `0.8750` | `0.9713` / `0.9555` / `0.9583` |
| **Exact Payout Match (`±₹1`)** | **`96.24%`** | **`97.60%`** | `98.19%` | `85.41%` | `96.40%` / `95.73%` / `96.00%` |
| **Payout MAE (`INR`)** | **`₹3,110.10`** | `₹3,557.60` | `₹1,530.34` | `₹10,834.59` | `₹2,996.95` / `₹4,178.07` / `₹2,570.13` |
| **End-to-End Outcome Acc.** | **`94.72%`** | **`97.60%`** | `98.09%` | `75.68%` | `94.80%` / `94.67%` / `94.40%` |

- **Honest Remaining Mismatches (`132 / 2,500 = 5.28%`):** `disease_sublimit_capped` (`36/40` outcome-label mismatches despite `100.0%` exact payout), `operational_failure_simulation` (`29/45` uninjected runs vs **`9/9` pass** with simulated faults in `planner_replanning_evaluation.json`), `duplicate_claim_attempt` (`24/45`: `21` initial primaries arriving first + `3` unpaired repeat claims), and `~43` multi-page / degraded scan OCR variance claims.
- **Preserved Legacy `75`-Claim `val+test` Snapshot ([evaluation_report.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/evaluation_report.json)):** `100.0%` classification/payout, `99.79%` `9`-field accuracy, `₹0.00` MAE across the `37 val + 38 test` legacy subset only.

---

## 3. Separate Groq `openai/gpt-oss-120b` Validation Extraction Benchmark (`299` Claims)

Benchmark ([summary_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_eval_299/summary_metrics.json), [groq_extraction_299_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_299_report.md)) evaluated frozen `openai/gpt-oss-120b` (`strict=True` JSON Schema) strictly on **`299` scanned & multi-page claims from `validation`** (**`held_out_test` `375` claims untouched**):

| Metric (`n=299` `validation` Claims) | Deterministic Tesseract | Groq `openai/gpt-oss-120b` | Notes |
|---|---:|---:|---|
| Schema Valid / Doc Class / Missing / Dup | `100.0%` | `100.0%` | Identical OCR inputs & Draft 2020-12 contract |
| Readable `14`-Field Acc. (`n=236`) | **`99.70%`** | `99.27%` | Deterministic leads on readable scans |
| `14`-Field Whole-Claim Exact (`n=236`) | **`95.76%`** | `89.83%` | `120B` truncated `hospital_name` (`0.9492`) & `I21.4` (`0.9661`) |
| Obscured Null Preservation (`59` slots) | `20.34%` (`12/59`) | **`91.53%` (`54/59`)** | `120B` committed `5` fill violations (`47` deterministic) |
| Cross-Doc Inconsistency Accuracy | **`91.97%`** | `71.57%` | `120B` over-flagged OCR glitches |
| Latency / Tokens / Est. Cost | `0` API calls | `3,691.29 ms` mean (`6,482.52 ms` p95) / `1,314,713` tok / `$0.579246` | Not integrated as blanket deterministic replacement |

---

## 4. Separate OCR Benchmark (`189` Pages) & Phase 3 Stress-Test (`56` Cases)

- **OCR (`189` scanned pages/engine, [ocr_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/glm_ocr/ocr_metrics.json)):** `Tesseract 5.5.4` (`0.2646` CER, `0.3346` WER, `0.9706` key recall, `~445.51 ms/page`, `10/10` obscured null) vs selective `GLM-OCR` (`0.2242` CER, `0.2955` WER, `0.9037` key recall, `~19,614.61 ms/page`, `10/10` obscured null). Strictly separate from Groq `120B`.
- **Phase 3 (`56` cases = `16` PDF + `40` structured, `qwen3:8b`, [track_b_full_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/phase3_semantic_evaluation/track_b_full_evaluation_report.md)):**

| Track | Clean E2E Match (`56` cases) | Payout Exact (`<= ₹1`) | MAE (`INR`) | Auto Rejections | Scope Disclosure |
|---|---:|---:|---:|---:|---|
| Track A (`Det. Baseline`) | `38 / 56` (`67.86%`) | `42 / 56` (`75.00%`) | `₹12,821.43` | `0` | Real deterministic run |
| Track B (`Qwen Planner + Det.`) | `38 / 56` (`67.86%`) | `42 / 56` (`75.00%`) | `₹12,821.43` | `0` | Local `qwen3:8b` (`76` calls, `39,692` tokens) |
| Track B-full (`Qwen Diag.`) | `36 / 56` (`64.29%`) | `40 / 56` (`71.43%`) | `₹14,880.65` | `0` | Local `qwen3:8b` (`315` calls, `35` timeouts on `10` claims) |
| Counterfactual Track C (`Oracle Replay`) | `54 / 56` (`96.43%`) | `56 / 56` (`100.0%`) | `₹0.00` | `0` | **Replays Track B checkpoints using same `phase3_oracle.py`; NOT real-world generalization** |

---

## 5. ReAct vs Planner–Executor Cost Model ([cost_analysis.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/cost_analysis.py))

Under hypothetical assignment rates (`₹250`/`₹1,000` large, `₹30`/`₹120` small per 1M tokens, `3,500` in / `350` out): ReAct (`14` large = `₹17.15/claim`, `₹5,14,500/30d`) vs Planner–Executor (`1` large + `0.12` replan + `6` small = **`₹2.254/claim`**, `₹67,620/30d`, **`86.86%` assumed savings** at `1,000` claims/day). Measured Phase 3 local Ollama spend was `$0.00`.
