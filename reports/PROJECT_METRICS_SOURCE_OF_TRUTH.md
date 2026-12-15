# Suraksha Claim Processor — Project Metrics Source of Truth

**Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor` *(local folder & package: `suraksha-claim-processor` / `suraksha_claim_processor`)*  
**Purpose:** Single authoritative metrics reference anchored directly to validated repository JSON manifests and machine-readable evaluation artifacts. The Streamlit workbench ([dashboard_data.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/dashboard_data.py) and [streamlit_app.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/streamlit_app.py)) reads directly from these same validated JSON sources.

---

## Mandatory Disclosures & Governance Boundaries

1. **Synthetic Claim Data:** All full 5-PDF cashless hospitalization claim packages (`2,500` expanded claims, `250` primary legacy claims, case study `C-7781`, and `56` Phase 3 evaluation cases) are **100% synthetic Indian-style claim scenarios**. The project does **not** possess a public collection of complete real-world Indian cashless claim packets.
2. **Legacy US CMS Dataset Scope:** `data/real/` (`1,000` records) is de-identified **structured US Medicare** data (`2008 BSA Inpatient Claims PUF`), **not** Indian health-insurance claim PDFs (`0` PDFs, `0` Indian policy rules; schema/provenance validation only).
3. **Indian Reference Artifacts Scope:** `data/real_indian/` (`17` SHA-256 verified files; `449` local Ombudsman award narratives) are **regulatory, FHIR schema, and dispute reference artifacts** used for compatibility auditing, **not** a training or evaluation claim-packet dataset (`0` itemized 5-PDF Indian packets acquired publicly).
4. **Inference vs Training (`Groq` & `[ml]`):** `Groq` (`openai/gpt-oss-120b`, `openai/gpt-oss-20b`) is used strictly for **hosted structured-JSON inference**, **not** model training or fine-tuning. Optional `[ml]` packages (`lightgbm`, `scikit-learn`, `mlx-lm`) are installed for readiness baselines only (`0` trained model weights or fine-tuned adapters exist).
5. **Deterministic Adjudication & Math (`Decimal`):** Downstream policy verification (`PolicyCheckExecutor`), medical-code checks (`MedicalCodeCheckExecutor`), fraud risk heuristics (`FraudScoreExecutor`), and rupee deductions/payouts (`PayoutCalculatorExecutor` + `financials.py`) remain **100% deterministic** across every execution mode (including interactive `groq` / `hybrid` Streamlit modes and Phase 3 `Track B` / `B-full`).
6. **Heuristic Fraud Signal:** `FraudScoreExecutor` outputs an additive deterministic risk heuristic (`[0.0, 1.0]`), **not** a calibrated ML probability, and permanently enforces `confirmed_fraud = False`.
7. **Human Authority Ceiling:** Every automated run leaves `workflow_status = "PENDING_HUMAN_DECISION"`, `final_decision = None`, and `approved_payout = None`. Only allowlisted human claims officers can finalize claims via `HumanDecisionAuditLog` (`0o600`), with non-human actors (`AUTO`, `SYSTEM`, `BOT`, `LLM`, `AI`, etc.) blocked deterministically.
8. **Provisional vs Approved Payout & `TASK-005.expected_payout`:** `provisional_payout` holds the deterministic pre-signoff calculation (`₹63,000.00` on `C-7781`), whereas `task_outputs["TASK-005"]["expected_payout"]` is deliberately zeroed (`0.0`) pending human sign-off (`approved_payout` remains `None` until an officer decides).
9. **Research Prototype Status:** Suraksha is an MCA academic prototype, **not** production-ready (`PrivacyRequestContext.authorized_by` and `officer_id` are caller-asserted strings; no OIDC/IdP, RBAC, KMS encryption at rest, database ledger, or hospital billing tariff feed).
10. **No Overclaiming:** Schema constraints + grounding checks reduce specific errors on synthetic bills, **not** universal hallucination prevention; synthetic evaluation does **not** prove real-world generalization.

---

## 1. Datasets & Splits Inventory

| Dataset Suite | Origin / Classification | Timestamp (UTC) | Records | PDFs | Scenarios | Split Sizes & Leakage | Source Manifest |
|---|---|---|---|---:|---:|---|---|
| **Expanded Synthetic Benchmark** | `100% SYNTHETIC` (`CLM-0001`–`CLM-2500`, preserves `250` legacy + `2,250` new) | `2026-12-14T16:39:48Z` | **`2,500`** unique claims (`250` legacy + `2,250` new) | **`15,985`** (`1,250` legacy + `11,135` canonical + `3,600` supplemental `extras/`) | **`41`** combined (`40` new + legacy `complete_valid`) | `development: 1,750` (`70%`), `validation: 375` (`15%`), `held_out_test: 375` (`15%`); family-grouped (`0` cross-split leaks) | [expanded_dataset_summary.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/manifests/expanded_dataset_summary.json) |
| **Primary Legacy Synthetic Corpus** | `100% SYNTHETIC` (`CLM-0001`–`CLM-0250`, preserved untouched) | `2026-12-06T07:31:23Z` | **`250`** primary claims | **`1,250`** (`585` digital, `665` scanned) | **`21`** scenarios | `train: 175` (`875` PDFs), `validation: 37` (`185` PDFs), `test: 38` (`190` PDFs); `0` errors / `0` leaks | [dataset_summary.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/dataset_summary.json), [validation_report.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/validation_report.json) |
| **Featured Reference Case Study `C-7781`** | `100% SYNTHETIC` (`room_rent_limit_exceeded`, preserved separately) | `2026-12-06T07:31:23Z` | **`1`** reference case | **`5`** (`3` digital, `2` scanned) | `1` (`room_rent_limit_exceeded`) | Standalone `case_study` (`₹1,03,000 -> ₹63,000.00` provisional) | [dataset_summary.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/dataset_summary.json) |
| **Genuine US CMS Medicare PUF** | `REAL_DEIDENTIFIED` (US CMS 2008 BSA Inpatient Claims PUF) | `2026-12-14T14:59:59Z` | **`1,000`** selected from `588,415` rows | **`0`** (`NOT EVALUABLE` for PDF flow) | Structured US inpatient DRG/ICD-9-CM | `development: 700`, `validation: 150`, `held_out_test: 150` (`0` overlap w/ synthetic) | [real_dataset_manifest.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real/manifests/real_dataset_manifest.json) |
| **Indian Regulatory & Audit Reference** | Public statutory / FHIR reference artifacts (`data/real_indian/`) | `2026-12-14T15:23:38Z` | **`0`** itemized cashless packets; **`449`** Ombudsman prose cases audited locally | **`17`** official reference files (`38,085,637` B) | Public microdata gap audit (`IIB/IRDAI/NHCX/CIO`) | Reference-only audit (`0` synthetic records mixed) | [real_indian_dataset_manifest.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/real_indian/manifests/real_indian_dataset_manifest.json) |

---

## 2. Expanded `2,500`-Claim Full Pipeline Benchmark (Post-Fix Truth)

**Source:** [executor_evaluation.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/executor_evaluation.json) & [before_after_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/before_after_evaluation_report.md)  
**Generated (UTC):** `2026-12-14T17:10:08.179079+00:00` (`duration_sec = 651.28 s`, `8` workers, `ClaimPipelineRunner` + PyMuPDF + Tesseract `5.5.4`, `0` cloud API calls, graded against independent `Decimal` `ROUND_HALF_EVEN` `expanded_oracle.py`).

| Metric | Definition / Threshold & Denominator | `overall_2500` (`n=2,500`) | `existing_250` (`n=250`) | `expanded_core_compatible` (`n=1,880`) | `expanded_extended_policy_gap` (`n=370`) |
|---|---|---:|---:|---:|---:|
| **Claims Completed / Errors** | Claims completing without uncaught runtime exceptions | `2,500 / 0` (`100%`) | `250 / 0` (`100%`) | `1,880 / 0` (`100%`) | `370 / 0` (`100%`) |
| **Planner Valid DAG Rate** | Kahn acyclic 5-task `ExecutionPlan` validity | `100.00%` | `100.00%` | `100.00%` | `100.00%` |
| **Document Classification Acc.** | Exact classified document type across ingested PDFs | `100.00%` | `100.00%` | `100.00%` | `100.00%` |
| **Field Extraction Acc. (`13` fields)** | Exact match across `13` monitored claim/policy fields (excl. obscured slots) | `99.70%` | `99.79%` | `99.90%` | `98.85%` *(40 blank `missing_policy_information` slots)* |
| **Missing Document Detection Acc.** | Exact match on mandatory missing documents list | `100.00%` | `100.00%` | `100.00%` | `100.00%` |
| **Policy Validation Accuracy** | `PolicyCheckExecutor` `valid` match against oracle | **`99.68%`** | `99.55%` | `99.70%` | `99.69%` |
| **Medical Code Validation Acc.** | `MedicalCodeCheckExecutor` `valid` match against oracle | `99.68%` | `100.00%` | `99.58%` | `100.00%` |
| **Fraud Exact Level Accuracy** | Exact 3-class match (`low`, `medium`, `high`) | `96.12%` | `94.80%` | `95.85%` | `98.38%` |
| **Fraud Binary F1 (`medium+high`)** | Binary elevated-risk (`P / R / F1`; `tp=584, fp=36, fn=4`) | **`0.9669`** (`0.9419 / 0.9932`) | `0.9810` | `0.9684` | `0.8750` *(up from `0.0000`)* |
| **Fraud 3-Class Macro-F1** | Unweighted mean F1 across `{low=0.9895, medium=0.9076, high=0.7075}` | **`0.8682`** | `0.8487` | `0.8485` | `0.6415` *(0 GT `medium` cases in subset)* |
| **Fraud PR-AUC / Brier Score** | Non-low PR-AUC (`0.958097`) / Brier (`0.106997`, lower better) | `0.9581 / 0.1070` | `0.9638 / 0.1926` | `0.9603 / 0.1136` | `0.8831 / 0.0156` |
| **Exact Payout Match (`±₹1.00`)** | `abs(provisional_payout - gt_expected_payout) <= 1.00` INR | **`96.24%`** | **`97.60%`** | `98.19%` | `85.41%` |
| **Payout MAE (`INR`)** | Mean absolute error in INR against `Decimal` oracle | **`₹3,110.10`** | `₹3,557.60` | `₹1,530.34` | `₹10,834.59` |
| **Human Escalation Acc. (`P / R`)** | Escalation flag agreement (`overall P=0.9656, R=0.9456`) | `96.24%` | `97.60%` | `98.19%` | `85.41%` |
| **End-to-End Outcome Accuracy** | Simultaneous outcome-category match (`APPROVED`, `APPROVED_WITH_DEDUCTIONS`, `ESCALATE_HUMAN_REVIEW`, `HOLD_MISSING_DOCUMENTS`, `REJECTED` via `RECOMMEND_REJECTION`) | **`94.72%`** | **`97.60%`** | `98.09%` | `75.68%` |

### Split Breakdown (`2,500` Claims — Leakage-Free `70% / 15% / 15%`)

| Split Key | Claims (`n`) | Policy Acc. | Medical Acc. | Fraud Macro-F1 | Fraud Binary F1 | Payout Exact (`±₹1`) | Payout MAE (`INR`) | End-to-End Outcome Acc. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `split_development` | `1,750` | `99.68%` | `99.68%` | `0.8691` | `0.9713` | `96.40%` | `₹2,996.95` | `94.80%` |
| `split_validation` | `375` | `99.39%` | `100.00%` | `0.8650` | `0.9555` | `95.73%` | `₹4,178.07` | `94.67%` |
| `split_held_out_test` | `375` | `100.00%` | `99.39%` | `0.8674` | `0.9583` | `96.00%` | `₹2,570.13` | `94.40%` |

### Honest Remaining Mismatches (`132 / 2,500` = `5.28%` Outcome Disagreements)

1. **`disease_sublimit_capped` (`36 / 40` outcome mismatches; `100.00%` / `40/40` exact payout, `₹0.00` MAE):** In `36` cases the eligible claim amount is already below the sub-limit (`deduction = ₹0.00`), so `PayoutCalculatorExecutor` emits `RECOMMEND_APPROVAL` while frozen GT labeled all `40` claims `APPROVED_WITH_DEDUCTIONS`.
2. **`operational_failure_simulation` (`29 / 45` outcome mismatches; `35.56%` in uninjected happy-path runs, `₹47,626.67` MAE):** Fault injection (`timeout`, `HTTP 503`, `corrupt JSON`, `ocr failure`) is tested separately in [planner_replanning_evaluation.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/planner_replanning_evaluation.json) (**`9 / 9` operational & replanning tests passed**, plus **`6 / 6` negative DAG tests** and **`2,500 / 2,500` valid DAGs**).
3. **`duplicate_claim_attempt` (`24 / 45` outcome mismatches; `46.67%` match, `₹40,997.78` MAE):** Contains `21` initial claims (`dup_primary`, no prior submission -> `APPROVED`) and `24` repeats (`21` caught at `high` risk via `ClaimHistoryStore`, `3` unpaired repeat claims lacking a prior matching `patient_id` in the cohort).
4. **Scan & Multi-Page OCR Variance (`~43` remaining mismatches across `expanded_core_compatible`, `existing_250`, and `deductible_applicable`):** Concentrated in multi-page itemized tables (`multi_diagnosis_multi_procedure` `88.75%`, `complete_valid_long_stay` `90.00%`, `surgical_complication_stay` `92.50%`, `human_review_required` `93.22%`, `package_based_billing` `95.56%`, `degraded_scan_ocr_challenge` `96.00%`) and `existing_250` legacy `train`-split OCR sensitivity (`244/250 = 97.60%` vs `75/75 = 100.0%` on legacy `validation + test` in [evaluation_report.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/evaluation_report.json)).

---

## 3. Separate Groq `openai/gpt-oss-120b` `299`-Claim Validation Extraction Benchmark

**Sources:** [summary_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_eval_299/summary_metrics.json), [groq_extraction_299_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_299_report.md), [validation_299_results.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_eval_299/validation_299_results.json) (local raw dump).  
**Generated (UTC):** `2026-12-15T04:41:30.294619Z` | **Scope:** Scanned & multi-page subset (`n = 299`) drawn strictly from the **`validation` split (`375` claims)**; **`held_out_test` (`375` claims) strictly untouched (`0` claims)**. **Frozen inference benchmark only** — separate from both the `2,500`-claim pipeline run and the `189`-page `GLM-OCR` comparison.

| Metric (`n = 299` `validation` claims) | Deterministic Tesseract (`299`) | Groq `openai/gpt-oss-120b` (`strict=True`, `299`) | Scope / Notes |
|---|---:|---:|---|
| Schema-Valid Predictions | `299 / 299` (`100.00%`) | `299 / 299` (`100.00%`) | `DOCUMENT_INTERPRETATION_SCHEMA` Draft 2020-12 (`maxItems` stripped on wire, checked locally) |
| Doc Classification Acc. | `100.00%` (`1.0000`) | `100.00%` (`1.0000`) | All submitted PDFs classified |
| Missing / Duplicate Doc Exact Acc. | `100.00%` / `100.00%` | `100.00%` / `100.00%` | Mandatory doc & duplicate list exact match |
| Cross-Doc Inconsistency Detection | **`91.97%` (`0.9197`)** | `71.57%` (`0.7157`) | `120B` over-flagged minor OCR character glitches |
| Readable `14`-Field Accuracy (`n = 236` claims) | **`99.70%` (`0.9970`)** | `99.27%` (`0.9927`) | `14` schema fields (`missing` slots: `2` det vs `7` Groq; `invalid`: `8` det vs `17` Groq) |
| `14`-Field Whole-Claim Exact Match (`n = 236`) | **`95.76%` (`0.9576`)** | `89.83%` (`0.8983`) | Lowered by truncated `hospital_name` (`0.9492`) and `I21.4`->`121.4` (`diagnosis_codes=0.9661`) |
| Obscured / Missing-Bill Null Preservation (`59` slots) | `12 / 59` (`20.34%`) | **`54 / 59` (`91.53%`)** | Deterministic regex had `47` obscured fill violations vs **`5`** for `120B` (`CLM-0176,1992,2061,2095,2231`) |
| Ungrounded Hallucinations | `0` | `0` | Zero out-of-context numeric inventions on readable claims |
| API Latency (Mean / Median / p95) | `—` | `3,691.29 / 3,402.65 / 6,482.52 ms` | Sequential execution; consolidated report hit `299` cached entries (`0` API errors/retries) |
| Token Usage & Est. Developer Cost | `0` tokens / `$0.00` | `1,314,713` (`932,106` in + `382,607` out) / `$0.579246` | Developer list-rate estimate (`$0.00` on free tier) |

- **Pilot Context (`reports/groq_extraction_pilot_report.md`, `15` validation claims):** `openai/gpt-oss-20b` scored `12/15` (`80.0%`) schema valid (`3` `json_validate_failed` errors, `1` ungrounded hallucination) vs `openai/gpt-oss-120b` `15/15` (`100.0%`, `0` ungrounded).
- **Integration Boundary:** While interactive Live Groq Stage-1 extraction (`groq` / `hybrid` modes) is wired into `groq_service.py` -> `AgentOrchestrator` -> Streamlit demo workbench with deterministic reconciliation and explicit fallback, `openai/gpt-oss-120b` is **NOT enabled as a blanket automatic replacement** for deterministic `2,500`-claim adjudication (because it trails readable exact match `0.8983` vs `0.9576`, committed `5` obscured-fill violations, lacks `deductible`/`icu_limit_per_day`/`disease_sublimit` schema fields, and fails closed on sensitive real PHI).

---

## 4. OCR Backend Benchmark (`189` Scanned Pages)

**Source:** [ocr_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/glm_ocr/ocr_metrics.json) (`187` readable scans for CER/WER + `2` obscured scans for null preservation = `189` pages per engine). Strictly distinct from Groq LLM benchmarks.

| OCR Backend | Scanned Pages | Readable Mean CER | Readable Mean WER | Mean Key-Token Recall | Monitored Field Acc. | Financial Field Acc. | Mean Latency / Page | Obscured Null Detection |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Tesseract `5.5.4` (Default)** | `189` | `0.2646` | `0.3346` | **`0.9706`** | **`0.9907`** | `0.9816` | **`445.51 ms`** | `10 / 10` (`0` guesses) |
| **GLM-OCR (`glm-ocr:latest`, Selective)** | `189` | **`0.2242`** | **`0.2955`** | `0.9037` | `0.9294` | `1.0000` | `19,614.61 ms` (`~44x` slower) | `10 / 10` (`0` guesses) |

---

## 5. Phase 3 Semantic Stress-Test (`56` Cases, Local `qwen3:8b`)

**Sources:** [comparison_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/phase3_semantic_evaluation/comparison_metrics.json) (`2026-12-09T10:49:42Z`), [track_c_counterfactual_metrics.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/phase3_semantic_evaluation/track_c_counterfactual_metrics.json) (`2026-12-09T08:00:13Z`), [track_b_full_evaluation_report.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/phase3_semantic_evaluation/track_b_full_evaluation_report.md).  
**Scope:** `56` historical adversarial synthetic cases (`16` re-audited PDF-backed claims + `40` structured edge cases `EVAL-P3-001`..`040`), kept separate from the `2,500`-claim expanded benchmark.

| Evaluation Track | Cases | Clean E2E Match | Exact Payout (`<=₹1`) | Payout MAE (`INR`) | Escalation P / R | Runtime Crashes / Rejections | Token Telemetry (`$0` Local Ollama) |
|---|---:|---:|---:|---:|---:|---:|---|
| **Track A (`Deterministic Baseline`)** | `56` | `38 / 56` (`67.86%`) | `42 / 56` (`75.00%`) | `₹12,821.43` | `88.24% / 60.00%` | `2` / `0` auto | `0` LLM calls |
| **Track B (`Qwen Planner + Det.`)** | `56` | `38 / 56` (`67.86%`) | `42 / 56` (`75.00%`) | `₹12,821.43` | `88.24% / 60.00%` | `2` / `0` auto | `76` calls (`17,814` in / `21,878` out = `39,692`) |
| **Track B-full (`Qwen Multi-Agent Diag.`)** | `56` | `36 / 56` (`64.29%`) | `40 / 56` (`71.43%`) | `₹14,880.65` | `75.00% / 60.00%` | `2` (+`35` timeouts on `10` claims) / `0` auto | `315` calls (`153,781` in / `65,513` out = `219,294`) |
| **Counterfactual Track C (`Same-Oracle Replay`)** | `56` | `54 / 56` (`96.43%`) | `56 / 56` (`100.00%`) | `₹0.00` | `100.00% / 100.00%` | `2` rescued (`is_correct=False`) / `0` auto | `0` new LLM calls; offline replay of `track_b_checkpoint.jsonl` |

> [!CAUTION]
> **Mandatory Counterfactual Track C Disclosure:** Track C replays `track_b_checkpoint.jsonl` offline through `validate_and_enforce_semantics()` using `evaluate_case_oracle(case_spec)` — the **exact same synthetic oracle** used to generate `ground_truth_calculations.json` — while retaining Track B's existing PDF OCR outputs. It measures internal consistency and authority enforcement against encoded synthetic specifications, **not** independent real-world clinical generalization.

---

## 6. Legacy `250`-Claim Evaluation vs Post-Fix `existing_250` & Phase 2 Summary

- **Legacy Primary `val+test` Snapshot ([evaluation_report.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/manifests/evaluation_report.json), `75` claims `validation=37 + test=38`, `9` fields):** `100.00%` doc cls, `99.79%` 9-field acc, `100.00%` missing-doc, `100.00%` payout exact (`₹0.00` MAE), `97.33%` fraud risk level, `100.00%` E2E outcome.
- **Post-Fix `existing_250` Partition ([executor_evaluation.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/executor_evaluation.json), all `250` primary claims incl. `175` `train` split, `13` fields):** `97.60%` (`244/250`) outcome and payout exact match (`₹3,557.60` MAE); the `6` mismatches occur within `train`-split OCR table/field variance (`complete_valid`, `human_review_required`, `excluded_consumables`, `co_payment_applicable`, `room_rent_limit_exceeded`, `unusually_high_billing`).
- **Phase 2 Structural Grammar Benchmark (`76` claims, Mac M5 Ollama `qwen3:8b` `Q4_K_M` vs Colab T4 `NF4+XGrammar`):** Both environments achieved **`100%` first-attempt schema validity** (`22.277 s` Mac mean latency vs `35.683 s` Colab T4 mean latency).

---

## 7. Architectural Facts Verified Directly in Source Code

- **DAG Dependencies & Cycle Check (`models.py:70-100`, `planner.py:99`, `qwen_agents.py:80`):** `ExecutionPlan._validate_acyclic_dependencies()` validates via Kahn BFS. Both `Planner.create_plan` and `QwenPlannerAgent.create_plan` define `TASK-005.depends_on = ("TASK-002", "TASK-003")` (omitting `"TASK-004"`). Runtime safety still completes `TASK-004` before `TASK-005` because `ClaimPipelineRunner` pops FIFO `deque` items sequentially (`TASK-002, 003, 004` enqueue together after `TASK-001`) and `AgentOrchestrator` awaits `f_pol`, `f_med`, `f_frd` in Stage 5 before Stage 6/7.
- **Stage 5 Concurrency (`orchestrator.py:657-666, 1543-1550`):** `ClaimPipelineRunner` is sequential (Kahn BFS `deque`), whereas `AgentOrchestrator` executes Stage 5 (`TASK-002`, `TASK-003`, `TASK-004`) concurrently via `ThreadPoolExecutor(max_workers=3)` wrapped in `contextvars.copy_context().run(...)` so scoped privacy context propagates cleanly into worker threads.
- **Bounded Replanning Reality (`orchestrator.py:490-523, 916-974`):** `max_replans = 2`. Only Stage 1 (`TASK-001` in `qwen_full_agent_pipeline` when no docs are missing and Ollama is available) re-runs an executor (`TASK-001-REPLAN-N`); Stages 5, 6, and 8 record diagnostic `replan_events` and escalate/halt without re-executing downstream tasks. `groq` / `hybrid` mode uses deterministic planning with no LLM replanning loop.
- **`ClaimHistoryStore` Integration Asymmetry (`history.py`, `runner.py:254-324`, `orchestrator.py:582-647, 1505-1539, 1704-1723`):** Thread-safe (`RLock`) in-memory ledger (zero SQL/NoSQL/vector DB). `ClaimPipelineRunner` both queries and calls `history_store.record_claim(...)`. `AgentOrchestrator` queries `history_store` in Stage 5 (and passes it to `det_runner`), but LLM/`groq`/`hybrid` stages and `AgentOrchestrator.record_human_decision()` do not call `history_store.record_claim()`.
- **Groq & Hybrid Failure / Fallback (`groq_service.py`, `orchestrator.py:1067-1495`):** `groq` mode runs live Groq extraction on `TASK-001` (`DOCUMENT_INTERPRETATION_SCHEMA`) with deterministic downstream `TASK-002..005` and **zero silent fallback** (`failed` escalates at `₹0.00`). `hybrid` mode runs live Groq `TASK-001`, validates fields deterministically (`_is_valid_groq_field`), and falls back to deterministic OCR only explicitly with `fallback_used=True`, `fallback_reason`, and per-field `field_provenance`. Both preserve `AMBIGUOUS_OUTCOME` `STOP` semantics and Keychain secrets without exposing keys, aliases, `cred-*` IDs, or `org_*` IDs in sanitized UI output.
- **Assignment Cost Model (`cost_analysis.py`):** Under hypothetical project pricing (`₹250/₹1,000` large, `₹30/₹120` small per 1M tokens, `12%` replan rate), ReAct (`14` large calls = `₹17.15/claim`) vs Planner–Executor (`1.12` large + `6` small calls = `₹2.254/claim`, `86.86%` assumed savings -> `₹5,14,500` -> `₹67,620` per 30d at `1,000` claims/day). Measured Phase 3 local Ollama spend is `$0.00`.

---

## 8. Offline Verification Suite Scope

- **Test Modules (`tests/`):** **`26` total test files** (`23` deterministic offline unit/integration modules including `tests/test_streamlit_dashboard.py`, `tests/test_groq_live_pipeline.py`, & `tests/test_metrics_consistency.py` using fake clocks/transports, plus `3` live local Ollama modules `test_glm_ocr_live.py`, `test_qwen_each_agent_live.py`, and `test_qwen_live_integration.py`).
- **Dataset Validators (`4` scripts):** `scripts/validate_dataset.py`, `scripts/validate_expanded_dataset.py`, `scripts/validate_real_dataset.py`, `scripts/validate_real_indian_audit.py`.
