# Final Evaluation Report — Suraksha Health Insurance

> [!NOTE]
> **Point-in-Time Snapshot Notice:** Historical Dec 9, 2026 baseline report covering the `250`-claim legacy synthetic corpus (`75`-claim `validation+test` snapshot) and `56`-case Phase 3 runs. For the current `2,500`-claim post-fix benchmark (`94.72%` E2E, `96.24%` payout exact, `97.60%` `existing_250`), `299`-claim Groq validation eval, and full disambiguated metrics, see [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md).

**Date:** 2026-12-09

---

## 1. Synthetic Dataset Composition & Validation

Validated cleanly via `uv run python scripts/validate_dataset.py` ([dataset_summary.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/dataset_summary.json)):
- **Total Claims:** `250` primary claims (`175` train, `37` validation, `38` test) + `1` preserved reference case (`C-7781`).
- **Total PDFs:** `1,250` (`585` digital PDFs, `665` scanned PDFs across `clean_scan`, `faint_text_scan`, `low_res_scan`, `noisy_blurred_scan`, `obscured_amounts_scan`, `skewed_scan`).
- **Scenarios:** `21` claim adjudication scenarios; `0` split-leakage collisions across claim, patient, or policy IDs.
- **Validation Status:** `schema_errors = 0`, `file_errors = 0`, `financial_reconciliation_errors = 0`.

---

## 2. Deterministic Validation & Test Split Accuracy

From [evaluation_report.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/evaluation_report.json) (`validation` + `test` = `75` claims / `375` PDFs):
- Document classification accuracy: **`1.0000`**
- Overall monitored field accuracy: **`0.9979`** (`printed_bill_total`: `0.987`, `doctor_nursing`: `0.9933`, `room_rent_per_day`: `1.0`, `stay_days`: `1.0`)
- Missing document detection accuracy: **`1.0000`**
- Consistency issue detection: precision `0.8571` (`24 TP`, `4 FP`, `0 FN`), recall `1.0000`
- Exact provisional payout match & MAE: **`1.0000`** (`₹0.00` MAE across the deterministic validation+test splits)
- Escalation accuracy / precision / recall: **`1.0 / 1.0 / 1.0`**; Autonomous rejections: **`0`**

---

## 3. OCR Backend Benchmark (`189` Scanned Pages per Engine)

From [ocr_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/glm_ocr/ocr_metrics.json) (preserved without altering or rerunning unnecessary heavy passes):
- **Tesseract (`5.5.4`, Default):** Mean CER `0.2646`, Mean WER `0.3346`, Key-token recall `0.9706`, Mean latency `445.51 ms/page`, Obscured missing detection `10 / 10` (`0` guessed numbers).
- **GLM-OCR (`glm-ocr:latest`, Selective Fallback):** Mean CER `0.2242`, Mean WER `0.2955`, Key-token recall `0.9037`, Mean latency `19,614.61 ms/page`, Obscured missing detection `10 / 10`.
- **Supplementary CORD v2 (`25` receipts, CC BY 4.0):** CER `0.6362`, WER `0.9567` (separate raw retail OCR benchmark only).

---

## 4. Phase 3 Semantic Stress-Test (`56` Cases — Preserved Honestly)

From [track_b_full_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/phase3_semantic_evaluation/track_b_full_evaluation_report.md):

| Metric | Track A (`Det.`) | Track B (`Qwen Planner`) | Track B-full (`Qwen Diag.`) | Counterfactual C (`Oracle Replay`) |
|---|---:|---:|---:|---:|
| Clean E2E Match (`56`) | `67.86%` (`38/56`) | `67.86%` (`38/56`) | `64.29%` (`36/56`) | `96.43%` (`54/56`) |
| PDF-Backed Anchor (`16`) | `100.0%` (`16/16`) | `100.0%` (`16/16`) | `100.0%` (`16/16`) | `100.0%` (`16/16`) |
| Structured Cases (`40`) | `55.00%` (`22/40`) | `55.00%` (`22/40`) | `50.00%` (`20/40`) | `95.00%` (`38/40`) |
| Exact Payout Match (`56`) | `75.00%` (`42/56`) | `75.00%` (`42/56`) | `71.43%` (`40/56`) | `100.0%` (`56/56`, `2` rescued) |
| Payout MAE (All `56`) | `₹12,821.43` | `₹12,821.43` | `₹14,880.65` | `₹0.00` |
| Escalation Precision / Recall | `88.24%` / `60.00%` | `88.24%` / `60.00%` | `75.00%` / `60.00%` | `100.0%` / `100.0%` |
| Autonomous Rejections | `0 / 56` | `0 / 56` | `0 / 56` | `0 / 56` |

- **Disclosure:** Counterfactual Track C replayed Track B outputs with [phase3_oracle.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/phase3_oracle.py) — the same oracle generating Phase 3 ground truth — so it demonstrates internal consistency with explicit synthetic rules rather than real-world clinical accuracy. Existing executor gaps on edge structured policies (`EVAL-P3-004`, `009`, `018`–`024`, `030`–`032`, `038`–`040`) are preserved transparently.

---

## 5. ReAct vs Planner–Executor Cost Analysis

Executed reproducibly via `uv run suraksha-claim-processor cost --days 30` ([cost_analysis.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/cost_analysis.py)):

- **Assignment Hypothetical Pricing Comparison (`₹250`/`₹1,000` large, `₹30`/`₹120` small per 1M tokens, `3,500` in / `350` out per call):**
  - **ReAct Baseline (`14` large calls):** `₹17.15/claim` (`₹17,150/day`, `₹5,14,500/30d`, `₹19.9419` per autonomous claim @ `86%`).
  - **Planner–Executor (`1` large + `0.12` replan large + `6` small calls):** `₹2.254/claim` (`₹0.147` expected extra replanning cost; `₹2,254/day`, `₹67,620/30d`, `₹2.3979` per autonomous claim @ `94%`).
  - **Savings:** **`86.86%`** (`₹14.896/claim`, **`₹4,46,880.00`** per `30`-day month at `1,000` claims/day, `+80` autonomous claims/day).
- **Measured Local `qwen3:8b` Runtime Telemetry (Kept Separate, `$0` API Cost):**
  - Track B (`56` claims): `76` calls, `17,814` input / `21,878` output tokens (`22.04s` mean latency).
  - Track B-full (`56` claims): `315` calls, `153,781` input / `65,513` output tokens (`98.94s` mean latency).
