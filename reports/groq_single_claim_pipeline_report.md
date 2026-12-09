# Live Single-Claim Pipeline Execution Report — Groq (`CLM-0073`)

**Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor`  
**Base Commit:** `eb6a426` (plus agent-budget, truncation-guard, and `ContextVar` propagation fixes)  
**Latest Live Rerun Timestamp (UTC):** `2026-12-09T13:40:17Z` – `2026-12-09T13:40:27Z`  
**Pipeline Mode:** `AgentOrchestrator(mode="qwen_full_agent_pipeline", ocr_backend="tesseract")`  
**Primary Provider & Model:** `groq` / `openai/gpt-oss-120b` (`fallback_providers = ()`)  
**Keypool Usage:** None (`0` imports; strictly excluded)

---

## 1. Executive Summary (Before & After Remediation)

| Metric | Initial Baseline Run (`faea28c`) | Post-Fix Rerun (`eb6a426` + fixes) |
|---|---|---|
| **End-to-End Result** | Halted cleanly at Stage 4b (`RECOMMEND_ESCALATION`) | **Completed all 8 stages (`RECOMMEND_APPROVAL_WITH_DEDUCTIONS`)** |
| **Provisional Payout** | `₹0.00` (fail-closed escalation hold) | **`₹49,300.00`** (Exact match to `CLM-0073.json` ground truth) |
| **Human Decision Gate** | `PENDING_HUMAN_DECISION` (`final_decision = None`) | **`PENDING_HUMAN_DECISION` (`final_decision = None`, `approved_payout = None`)** |
| **Live Groq Calls** | `3` (`2` OK, `1` HTTP `400` at `1,024` tokens, `1` replan) | **`5 / 5` OK** (`0` retries, `0` replans, `0` truncations) |
| **Total Wall Latency** | `8,715.44 ms` | **`9,750.28 ms`** (full OCR + 5 Groq agents + deterministic payout) |
| **Total Reported Tokens** | `2,762` (`1,432` in / `1,330` out; failed call `None`) | **`8,488`** (`4,822` prompt + `3,666` completion) |
| **Verification Checks** | Partial halt only | **`18 / 18` ground-truth, routing, DAG & safety checks passed** |

Why the initial run failed and why the targeted fix resolved it:
1. **Per-Agent Completion Budgets:** `GroqConfig` previously hard-coded `max_completion_tokens = 1024` globally. On a reasoning model like `openai/gpt-oss-120b`, hidden chain-of-thought tokens share that budget. Notably, in the passing rerun, `qwen_planner` used **`1,195`** completion tokens (under its new `2048` budget) and `qwen_document_extraction` used **`1,090`** completion tokens (under its new `4096` budget)—both would have truncated under the original flat `1024` limit.
2. **Thread-Pool Privacy Propagation:** Stage 5 parallel execution (`Policy`, `Medical`, `Fraud` via `ThreadPoolExecutor`) previously dropped Python `contextvars`, risking silent fallback to `RoutedLLMClient.default_privacy_context`. Copying `ContextVars` cleanly via `contextvars.copy_context().run` enabled all 3 parallel workers to inherit `AgentOrchestrator.privacy_context` even while keeping `RoutedLLMClient.default_privacy_context = PrivacyRequestContext.sensitive_local_only()`.

---

## 2. Implemented Fixes

1. **Agent-Specific Groq Completion Budgets ([groq.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/groq.py#L28-L82), [registry.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/registry.py#L237-L246)):**
   - Replaced the uniform `1024` cap with `DEFAULT_GROQ_AGENT_MAX_COMPLETION_TOKENS`:
     - `qwen_document_extraction`: **`4096`**
     - `qwen_planner`: **`2048`**
     - `qwen_policy_check`: **`2048`**
     - `qwen_medical_code_check`: **`1536`**
     - `qwen_fraud_assessment`: **`1536`**
     - `qwen_planner_replan`: **`1024`**
     - Unmapped / custom scalar override: falls back cleanly to `GroqConfig.max_completion_tokens`.
   - `ProviderRegistry.get_or_build_credential_adapter` preserves `agent_max_completion_tokens` across credential-scoped adapter instances.
2. **Fail-Closed Truncation Guard ([_base.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/_base.py#L39-L55), [telemetry.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/telemetry.py#L78-L106)):**
   - Rejects any response whose `finish_reason` indicates token exhaustion (`"length"`, `"max_tokens"`, `"max_output_tokens"`) **before** JSON parsing (`ProviderErrorCategory.INVALID_JSON`, `OutcomeCertainty.DEFINITIVE_FAILURE`), never parsing partial JSON as valid.
   - Records `completion_token_budget` and `truncated` explicitly in telemetry (including HTTP `400` truncation errors) without fabricating missing token counts or `finish_reason`.
3. **Scoped Privacy Context Propagation in Stage 5 Parallel Workers ([orchestrator.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py#L506-L515)):**
   - Each parallel task (`_run_policy`, `_run_med`, `_run_fraud`) runs inside its own `contextvars.copy_context().run(...)` snapshot, preventing unrestricted `default_privacy_context` leakage when scoped `sensitive_local_only()` is active and ensuring authorized synthetic contexts propagate cleanly across threads.

---

## 3. Pre-Flight Verification & Dataset Split Disclosure

- **Claim ID / Split / Disclosure:** `CLM-0073` belongs to the synthetic **`train`** split (`scenario = "room_rent_limit_exceeded"`). It is not real patient PHI and is not an unseen holdout test sample.
- **Documents (`5` scanned PDFs, `0` embedded digital characters):**
  `CLM-0073_claim_form.pdf` (`clean_scan`), `CLM-0073_hospital_bill.pdf` (`clean_scan`), `CLM-0073_discharge_summary.pdf` (`low_res_scan`), `CLM-0073_prescription_or_lab.pdf` (`faint_text_scan`), `CLM-0073_policy_schedule.pdf` (`low_res_scan`).
- **Credentials & Exclusions (`APIKeyManager` + `MacOSKeychainSecretStore`):**
  - Enabled (`5`): `groq-key-001` (`cred-d8940e232592`), `groq-key-002` (`cred-2e39a81f8dfa`), `groq-key-004` (`cred-2e09843bf4ff`), `groq-key-005` (`cred-ba137630c95c`), `groq-key-006` (`cred-453b1d49b75c`).
  - Disabled & avoided (`1`): `groq-key-003` (`cred-8f2b0eec4447`, `enabled = false`). Zero Keychain edits performed.
- **Live Privacy Setup:** `RoutedLLMClient` ran with **`default_privacy_context = PrivacyRequestContext.sensitive_local_only()`**, while `AgentOrchestrator` held `PrivacyRequestContext.synthetic_test_request` (`local_only_enforced = False`) with `fallback_providers = ()`. Succeeding across parallel workers therefore directly demonstrates `ContextVar` propagation in live execution.

---

## 4. Stage-by-Stage Execution & Multi-Key Parallel Telemetry

Total wall time: **`9,750.28 ms`**. All `5` nominal LLM calls succeeded on the first attempt (`0` retries, `0` replans, `0` truncated outputs). Notice Stage 5 reserved **3 distinct Groq keys simultaneously (`groq-key-001`, `groq-key-002`, `groq-key-004`)** without contention:

| Stage / Agent | Schema | Key Alias (`ID`) | Budget | Tokens (In / Out / Total) | Latency (ms) | `finish_reason` / Truncated | Status & Verified Output |
|---|---|---|---:|---:|---:|---|---|
| **1. Privacy Gate** | — | — | — | — | `<1` | — | **PASSED** (`synthetic_non_sensitive`, `allowed=true`) |
| **2. Local OCR (`tesseract`)** | — | — | — | — | `2,008.62` | — | **PASSED** (`5/5` PDFs, mean conf `0.9402`, `0` missing/dup docs) |
| **3. `qwen_planner`** | `PLANNER_PLAN_SCHEMA` | `groq-key-001` | `2048` | `551 / 1,195 / 1,746` | `3,095.89` | `stop` / `False` | **PASSED** (valid 5-task DAG `doc_extraction -> {policy,med,fraud} -> payout_calc`) |
| **4. `qwen_document_extraction`** | `DOCUMENT_INTERPRETATION_SCHEMA` | `groq-key-001` | `4096` | `2,402 / 1,090 / 3,492` | `2,588.69` | `stop` / `False` | **PASSED** (`5/5` doc types + quotes, `14/14` fields, `0` hallucinations) |
| **5a. `qwen_fraud_assessment`** *(parallel)* | `FRAUD_AGENT_SCHEMA` | `groq-key-002` | `1536` | `501 / 313 / 814` | `1,976.93` | `stop` / `False` | **PASSED** (`risk_score=0.0`, `fraud_risk_level="low"`, `confirmed_fraud=False`) |
| **5b. `qwen_medical_code_check`** *(parallel)* | `MEDICAL_AGENT_SCHEMA` | `groq-key-004` | `1536` | `616 / 395 / 1,011` | `2,029.88` | `stop` / `False` | **PASSED** (`E11.10`, `PROC-ENDO-132`, `valid=True`, `unrecognized=[]`) |
| **5c. `qwen_policy_check`** *(parallel)* | `POLICY_AGENT_SCHEMA` | `groq-key-001` | `2048` | `752 / 673 / 1,425` | `2,042.33` | `stop` / `False` | **PASSED** (`active`, `valid=True`, limit `₹3,500`, `0%` copay, `consumables=True`) |
| **6–8. Pre-Payout & `det_payout`** | Deterministic | — | — | — | `<1` | — | **PASSED** (`RECOMMEND_APPROVAL_WITH_DEDUCTIONS`, `provisional_payout=₹49,300.00`) |

*Reference developer-rate estimate (non-invoice):* At `$0.33 / 1M` input and `$0.71 / 1M` output tokens, `4,822` input + `3,666` output tokens represents `~$0.0042 USD` list-rate equivalent (`$0.00` on free tier). Full raw sanitized trace is stored in [groq_single_claim_pipeline_results.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_single_claim_pipeline_results.json).

---

## 5. Independent Ground-Truth Comparison & Discrepancies

Every financial calculation, deduction, executor verdict, and human-authority safeguard was compared against [CLM-0073.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/annotations/train/CLM-0073.json):

| Category / Field | Expected Ground Truth | Live Groq Pipeline Output | Match |
|---|---:|---:|---|
| **Gross Claimed / Billed (`reconciled_line_items_total`)** | `₹76,000.00` | `₹76,000.00` (`Room 21,000 + Doc 32,400 + Med 17,100 + Cons 5,500`) | Exact |
| **Room Rent Excess Deduction** (`3 × (₹7,000 − ₹3,500)`) | `-₹10,500.00` | `-₹10,500.00` (`Room rent excess deduction: INR 10,500.00`) | Exact |
| **Proportionate Deduction** (`50% × ₹32,400`) | `-₹16,200.00` | `-₹16,200.00` (`Proportionate deduction on doctor/nursing charges: INR 16,200.00`) | Exact |
| **Excluded Consumables Deduction** | `₹0.00` (`consumables_covered=True`) | `₹0.00` | Exact |
| **Other Exclusions Deduction** | `₹0.00` | `₹0.00` | Exact |
| **Sum Insured Cap Deduction** | `₹0.00` (SI `₹3,00,000.00`) | `₹0.00` | Exact |
| **Co-Payment Deduction** | `₹0.00` (`0.0%`) | `₹0.00` | Exact |
| **Total Deductions (`expected_deductions`)** | **`₹26,700.00`** | **`₹26,700.00`** | **Exact** |
| **Eligible & Net Calculated Payout (`provisional_payout`)** | **`₹49,300.00`** | **`₹49,300.00`** | **Exact** |
| **Policy & Medical Validation** | `policy=True`, `medical=True` | `valid=True`, `valid=True`, `0` hallucinations, `0` conflicts | Exact |
| **Fraud Assessment** | `low`, `confirmed_fraud=False` | `low` (`0.0`), `confirmed_fraud=False` | Exact |
| **Recommendation / Final Authority** | `APPROVED_WITH_DEDUCTIONS` (`final` after sign-off) | `RECOMMEND_APPROVAL_WITH_DEDUCTIONS`, `workflow_status="PENDING_HUMAN_DECISION"`, `final_decision=None`, `approved_payout=None`, `requires_human_review=True` | Exact |

### Observed Discrepancies & Caveats (Recorded Transparently)

1. **Known Tesseract OCR raster omissions in `TASK-001.data`:** Consistent with [two_claim_unseen_experiment.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/two_claim_unseen_experiment.md), Tesseract missed `claim_form.claimed_total` (`"Amourits"` typo -> `claimed_total=None`) and rasterized itemized table rows (`line_items_count=None`, `line_items_sum=None`). Category totals (`21000`, `32400`, `17100`, `5500`) and `printed_bill_total = 76000.0` were unaffected and reconciled cleanly.
2. **Non-blocking `inconsistencies` observation in LLM extraction:** `qwen_document_extraction` emitted `{"issue_type": "room_rent_exceeds_limit", "documents_involved": ["hospital_bill", "policy_schedule"]}` under `llm_interpretation["inconsistencies"]`; the orchestrator properly relied on deterministic ingestion `consistency_issues` (`[]`) and let `PolicyCheckExecutor` + `PayoutCalculatorExecutor` apply the proportionate deduction rather than wrongly halting the claim.
3. **`TASK-005` top-level `expected_payout` key:** Inside `task_outputs["TASK-005"]`, `supporting_evidence.provisional_financials.expected_payout`, `net_calculated_payout`, and `provisional_payout` all equal `49300.0`, whereas the top-level scalar alias `task_outputs["TASK-005"]["expected_payout"]` contains `0.0` (an unused legacy field initialized in deterministic executor wrapping; top-level `res["provisional_payout"]` is `49300.0`).

---

## 6. Offline Regression Verification & Secret Hygiene

- **Offline Regression Suite (`16` modules):** `uv run --all-extras python -m unittest ... -v` passed **`154 / 154`** tests (`48.354s`, `0` failures, `0` skipped), including new tests in [test_provider_adapters.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_provider_adapters.py) and [test_milestone4a_safety.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/tests/test_milestone4a_safety.py) covering per-agent token budgets, large document extraction responses, completion-token truncation (`finish_reason="length"` & HTTP `400 json_validate_failed`), strict Draft 2020-12 post-response validation, parallel Stage 5 privacy-context propagation without unrestricted default leakage, and fail-closed safety. *(Excludes the `3` live integration modules `test_glm_ocr_live.py`, `test_qwen_each_agent_live.py`, and `test_qwen_live_integration.py`.)*
- **Secret & Path Audit:** Verified `0` leaks across all enabled Keychain credentials and zero host home-directory strings in [groq_single_claim_pipeline_results.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_single_claim_pipeline_results.json).
