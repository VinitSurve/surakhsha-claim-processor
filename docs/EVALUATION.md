# Evaluation, OCR Benchmarks, Phase 3 Semantics & Cost Comparison

## 1. Synthetic Dataset Integrity (`250` Claims / `1,250` PDFs)

Reproducible dataset validation command:

```bash
uv run python scripts/validate_dataset.py
```

Verified dataset composition ([dataset_summary.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/dataset_summary.json), [validation_report.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/validation_report.json)):
- **Primary synthetic claims:** `250` (`175` train, `37` validation, `38` test), `1,250` PDFs (`585` digital PDFs, `665` scanned PDFs), `21` scenarios.
- **Preserved case study:** `C-7781` (`₹63,000.00` expected payout, `5` PDFs).
- **Integrity checks:** `0` schema errors, `0` file errors, `0` financial reconciliation errors, and `split_leakage_detected: false` (no claim, patient, or policy ID overlap across splits).

---

## 2. OCR Backend Benchmark (`189` Scanned Pages per Backend)

Historical evidence preserved in [ocr_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/glm_ocr/ocr_metrics.json):

| Metric (`189` scanned pages) | Tesseract (`5.5.4`, Default) | GLM-OCR (`glm-ocr:latest`, Selective Fallback) |
|---|---:|---:|
| Mean CER (readable docs) | `0.2646` | `0.2242` |
| Mean WER (readable docs) | `0.3346` | `0.2955` |
| Mean Key-Token Recall | `0.9706` | `0.9037` |
| Mean Latency / Page | `~445.51 ms/page` | `~19,614.61 ms/page` |
| Obscured Missing Detection | `10 / 10` (`0` hallucinated guesses) | `10 / 10` (`0` hallucinated guesses) |

Tesseract remains the default OCR engine due to ~44x lower latency and higher key-token recall (`0.9706` vs `0.9037`), while GLM-OCR is retained as an optional recovery backend (unloaded before loading Qwen on 16 GB hosts).

---

## 3. Deterministic Pipeline & Phase 3 Semantic Evaluation

Reproducible deterministic pipeline evaluation across `validation` + `test` splits (`75` claims / `375` PDFs) is preserved in [evaluation_report.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/evaluation_report.json):
- Classification accuracy: `100.0%` (`1.0`); Overall field accuracy: `0.9979`; Missing-document detection: `1.0`.
- Payout exact match (`validation` + `test` deterministic synthetic split): `1.0`, MAE: `₹0.00`, Escalation precision/recall: `1.0 / 1.0`, Autonomous rejections: `0`.

Reproducible command:

```bash
uv run python scripts/evaluate_pipeline.py --splits validation test
```

### Honest Phase 3 Independent Stress-Test Results (`56` Claims)

From [track_b_full_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/phase3_semantic_evaluation/track_b_full_evaluation_report.md):

| Track | Clean E2E Match (`56` cases) | Payout Exact Match (`<= ₹1`) | Autonomous Rejections | Evaluation Scope Disclosure |
|---|---:|---:|---:|---|
| Track A (`Det. Baseline`) | `38 / 56` (`67.86%`) | `42 / 56` (`75.00%`) | `0` | Real execution across 16 PDF + 40 new structured cases |
| Track B (`Qwen Planner + Det.`) | `38 / 56` (`67.86%`) | `42 / 56` (`75.00%`) | `0` | Live local `qwen3:8b` planner + deterministic executors |
| Track B-full (`Qwen Multi-Agent Diag.`) | `36 / 56` (`64.29%`) | `40 / 56` (`71.43%`) | `0` | Live local `qwen3:8b` (`35` extraction timeouts on `10` claims) |
| Counterfactual Track C (`Oracle Replay`) | `54 / 56` (`96.43%`) | `56 / 56` (`100.0%`) | `0` | **Same synthetic oracle** used to generate ground truth — not proof of real-world generalization |

---

## 4. ReAct vs Planner–Executor Cost Analysis

Computed deterministically in [cost_analysis.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/cost_analysis.py) using assignment-assumed token counts (`3,500` input / `350` output per call) and hypothetical INR rates (`₹250`/`₹1,000` per 1M large tokens; `₹30`/`₹120` per 1M small tokens — **not verified live provider prices**):

```bash
uv run suraksha-claim-processor cost --days 30
```

| Metric | Original ReAct | Planner–Executor (`1` large + `6` small + `12%` replan) | Savings / Gain |
|---|---:|---:|---:|
| Calls / Claim | `14` large | `1.12` expected large + `6` small | `12.88` fewer large calls |
| Input / Output Tokens / Claim | `49,000` / `4,900` | `24,920` / `2,492` expected | `49.1%` fewer tokens |
| Extra Replan Cost (`12%`) | — | `₹0.1470 / claim` (`₹4,410 / 30d`) | Explicitly accounted |
| **Total Cost / Claim** | **`₹17.1500`** | **`₹2.2540`** | **`₹14.8960` (`86.86%` saved)** |
| Daily Cost (`1,000 claims/day`) | `₹17,150.00` | `₹2,254.00` | `₹14,896.00 / day` |
| Monthly Cost (`30 operating days`) | `₹5,14,500.00` | `₹67,620.00` | `₹4,46,880.00 / month` |
| Autonomous Completion Rate | `86%` | `94%` (target) | `+80 autonomous claims/day` |
| Incorrect Payout Target | `3.5%` | `1.0%` (target) | `-2.5` pp target reduction |
| Cost / Successful Autonomous Claim | `₹19.9419` | `₹2.3979` | `87.98%` lower unit cost |

Separately measured Phase 3 local Ollama `qwen3:8b` token consumption (`$0` local API spend):
- **Track B (`56` claims):** `76` calls, `17,814` prompt tokens, `21,878` completion tokens (`318.11` in / `390.68` out per claim).
- **Track B-full (`56` claims):** `315` calls, `153,781` prompt tokens, `65,513` completion tokens (`2,746.09` in / `1,169.88` out per claim).
