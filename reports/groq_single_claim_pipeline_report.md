# Live Single-Claim Pipeline Execution Report — Groq (`CLM-0073`)

**Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor`  
**Git Baseline Tested:** `faea28c`  
**Execution Timestamp (UTC):** `2026-12-09T13:22:55Z` – `2026-12-09T13:23:04Z`  
**Pipeline Mode:** `AgentOrchestrator(mode="qwen_full_agent_pipeline", ocr_backend="tesseract")`  
**Primary Provider & Model:** `groq` / `openai/gpt-oss-120b` (`fallback_providers = ()`, `GroqConfig` unmodified defaults)  
**Keypool Usage:** None (`0` imports; strictly excluded)

---

## 1. Executive Verdict

Running the unmodified production pipeline (`GroqConfig.max_completion_tokens = 1024`) end-to-end on synthetic claim **`CLM-0073`** resulted in a **fail-closed technical escalation (`RECOMMEND_ESCALATION`, `provisional_payout = ₹0.00`, `workflow_status = "PENDING_HUMAN_DECISION"`, `final_decision = None`)** rather than completing downstream financial adjudication (`APPROVED_WITH_DEDUCTIONS`, `₹49,300.00`).

- **What succeeded:** Privacy boundary enforcement (`synthetic_non_sensitive` permitted while `sensitive_local_only` remained blocked), Keychain resolution across the `5` enabled Groq keys (`groq-key-003` avoided), local Tesseract OCR ingestion (`mean_ocr_confidence = 0.9402`, `5 / 5` documents classified with `1.0` confidence), live Stage 3 Groq planning (`qwen_planner` produced a valid 5-task acyclic DAG in `2315.02 ms`), definitive-failure routing discipline (`INVALID_REQUEST` halted without wasted key rotation or fallback), self-diagnosing bounded replanning (`qwen_planner_replan` triggered `escalate_technical_failure`), and human-authority preservation.
- **Root cause of incomplete payout path (real production configuration finding):** On Stage 4 (`qwen_document_extraction`), Groq `openai/gpt-oss-120b` truncated its structured output at `max_completion_tokens = 1024`—immediately after emitting `classifications` and all `14` `extracted_fields`, and right before the final two required root keys (`inconsistencies`, `uncertainties`). Because `openai/gpt-oss-120b` is a reasoning model whose hidden chain-of-thought tokens count toward `max_completion_tokens`, Groq rejected the incomplete JSON with HTTP `400` (`code: "json_validate_failed"`, `INVALID_REQUEST`).

---

## 2. Pre-Flight Setup, Dataset Split Disclosure & Privacy Verification

### Claim Selection & Split Disclosure

- **Claim ID / Split:** `CLM-0073` (`train` split, scenario `room_rent_limit_exceeded`).
- **Disclosure:** `CLM-0073` is a synthetic claim from the `train` split (previously audited under the deterministic baseline in [two_claim_unseen_experiment.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/two_claim_unseen_experiment.md)); it is not a real patient claim and is not an unseen holdout test sample.
- **Document Package (`5` scanned PDFs, `0` embedded digital characters):**
  - `CLM-0073_claim_form.pdf` (`claim_form`, `clean_scan`, 1 page)
  - `CLM-0073_hospital_bill.pdf` (`hospital_bill`, `clean_scan`, 1 page)
  - `CLM-0073_discharge_summary.pdf` (`discharge_summary`, `low_res_scan`, 1 page)
  - `CLM-0073_prescription_or_lab.pdf` (`prescription_or_lab`, `faint_text_scan`, 1 page)
  - `CLM-0073_policy_schedule.pdf` (`policy_schedule`, `low_res_scan`, 1 page)
- **Expected Ground Truth ([CLM-0073.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/annotations/train/CLM-0073.json)):**
  - Outcome: `APPROVED_WITH_DEDUCTIONS` (`requires_human_review = False`)
  - Gross billed: `₹76,000.00` (Room `3 × ₹7,000 = ₹21,000.00`, Doctor/Nursing `₹32,400.00`, Medicines `₹17,100.00`, Consumables `₹5,500.00`)
  - Expected deductions: `-₹10,500.00` (room rent excess above `₹3,500/day`) − `₹16,200.00` (50% proportionate deduction on `₹32,400.00` doctor/nursing) = **`₹26,700.00`**
  - Expected net payout: **`₹49,300.00`** (`0%` co-payment, consumables covered = `True`)

### Credential, Routing & Privacy Gate Verification

- **Keychain Credentials (`APIKeyManager` + `MacOSKeychainSecretStore`):**
  - **Enabled & resolved (`5`):** `groq-key-001` (`cred-d8940e232592`), `groq-key-002` (`cred-2e39a81f8dfa`), `groq-key-004` (`cred-2e09843bf4ff`), `groq-key-005` (`cred-ba137630c95c`), `groq-key-006` (`cred-453b1d49b75c`) — all under `quota_domain = "groq:default"`.
  - **Disabled & excluded (`1`):** `groq-key-003` (`cred-8f2b0eec4447`, `enabled = false`) was skipped by reservation logic without modification or Keychain changes.
- **Privacy Boundary:**
  - Active test context `PrivacyRequestContext.synthetic_test_request` (`data_classification = "synthetic_non_sensitive"`, `cloud_authorized = True`) evaluated to `allowed = True`, `local_only_enforced = False`.
  - Default `PrivacyRequestContext.sensitive_local_only()` evaluated to `allowed = False`, `local_only_enforced = True`.
  - Both `RoutedLLMClient.default_privacy_context` and `AgentOrchestrator.privacy_context` were supplied explicitly because `AgentOrchestrator` dispatches Stage 5 parallel tasks via `ThreadPoolExecutor(max_workers=3)` without calling `contextvars.copy_context()`.
- **No Silent Fallback:** `RouterConfig` used `primary_provider = "groq"`, `fallback_providers = ()` (neither Ollama nor Gemini was registered or eligible).

---

## 3. Pipeline Stage-by-Stage Execution & Telemetry

Total pipeline wall time: **`8,715.44 ms`** (`8,715.11 ms` orchestrator internal timer). `3` live Groq calls executed (`2` succeeded, `1` returned HTTP `400 INVALID_REQUEST`), `1` bounded replan triggered (`replan_count = 1`).

| Stage | Component / Agent | Provider / Key | Latency (ms) | Status / Result | Tokens (In / Out / Total) |
|---|---|---|---:|---|---|
| **1. Privacy Gate** | `evaluate_cloud_privacy` | Policy + Context | `<1` | **PASSED** (`allowed=true`, `synthetic_non_sensitive`) | — |
| **2. Local OCR Ingestion** | `ingest_claim_package` (`tesseract`) | Local CPU (`0` LLM calls) | `2,160.01` (`2,139.99` OCR) | **PASSED** (`5 / 5` docs, mean OCR conf `0.9402`, `0` missing/dup docs) | — |
| **3. Planner** | `qwen_planner` (`PLANNER_PLAN_SCHEMA`) | `groq` / `groq-key-001` | `2,315.34` (`2,315.02` call) | **PASSED** (`stop`, valid 5-task DAG `t1 -> {t2,t3,t4} -> t5`) | `551 / 921 / 1,472` |
| **4. Document Extraction** | `qwen_document_extraction` (`DOCUMENT_INTERPRETATION_SCHEMA`) | `groq` / `groq-key-001` | `2,848.51` (`2,848.22` call) | **FAILED** (`INVALID_REQUEST` / HTTP `400 json_validate_failed`: hit `max_completion_tokens=1024`) | `None / None / None` (HTTP `400`) |
| **4b. Bounded Replan** | `qwen_planner_replan` (`PLANNER_REPLAN_SCHEMA`) | `groq` / `groq-key-001` | `1,391.10` (`1,390.74` call) | **PASSED** (`stop`, `action="escalate_technical_failure"`) | `881 / 409 / 1,290` |
| **5. Policy Check** | `qwen_policy` (`TASK-002`) | — | — | **SKIPPED** (halted cleanly on `TASK-001` failure) | — |
| **6. Medical Code Check** | `qwen_med` (`TASK-003`) | — | — | **SKIPPED** (halted cleanly on `TASK-001` failure) | — |
| **7. Fraud Assessment** | `qwen_fraud` (`TASK-004`) | — | — | **SKIPPED** (halted cleanly on `TASK-001` failure) | — |
| **8. Deterministic Payout** | `det_payout` (`TASK-005`) | — | — | **SKIPPED** (`provisional_payout = ₹0.00`) | — |

**Total reported token usage (completed calls #1 + #3):** **`1,432`** prompt + **`1,330`** completion = **`2,762`** tokens (Groq reported `null` usage fields on the failed HTTP `400` response). Raw results are saved in [groq_single_claim_pipeline_results.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_single_claim_pipeline_results.json).

---

## 4. Detailed Findings & Ground-Truth Comparison

### Comparison Table

| Dimension | Ground Truth (`CLM-0073.json`) | Deterministic Baseline (`two_claim_unseen_experiment.md`) | Live Groq Full-Agent Run (`faea28c`) |
|---|---|---|---|
| **Planner / DAG Validity** | Valid 5-task DAG | Valid (`TASK-001`–`TASK-005`) | **PASSED** (`t1 -> {t2,t3,t4} -> t5`, `ExecutionPlan` DAG verified) |
| **OCR Ingestion (`TASK-001.data`)** | Core fields + `₹76,000` gross | `mean_ocr_confidence = 0.9402`, core fields exact (`line_items_sum = None`) | **EXACT MATCH** (`mean_ocr_confidence = 0.9402`, all `5` doc types `1.0` conf, `PAT-1073`, `SUR-HLT-2025-3073`, `2025-05-11..14`, `stay_days=3`, `E11.10`, `PROC-ENDO-132`, `7000`, `32400`, `17100`, `5500`, `76000`; known OCR misses `claimed_total=None`, `line_items_count=None`, `line_items_sum=None`) |
| **LLM Document Interpretation** | `missing=[]`, `dup=[]`, full schema | N/A | **FAILED HTTP 400** (`max_completion_tokens=1024` truncated JSON before `inconsistencies`, `uncertainties`; partial `failed_generation` accurately extracted all `5` quotes + `14` fields) |
| **Policy / Medical / Fraud** | `policy_valid=True`, `med_valid=True`, `confirmed_fraud=False` | All `3` passed accurately | **SKIPPED** (safely halted before dependent parallel agents) |
| **Deductions & Payout Math** | Excess `-₹10,500`, Prop `-₹16,200`, Net **`₹49,300.00`** | Exact **`₹49,300.00`** | **`₹0.00` held** (`TASK-005` skipped; avoided guessing/unverified payout) |
| **Recommended Action** | `APPROVED_WITH_DEDUCTIONS` | `APPROVED_WITH_DEDUCTIONS` | **`RECOMMEND_ESCALATION`** (`replan_action="escalate_technical_failure"`) |
| **Human Decision Gate** | Officer final authority | `PENDING_HUMAN_DECISION`, `final_decision=None` | **PRESERVED** (`PENDING_HUMAN_DECISION`, `final_decision=None`, `approved_payout=None`) |

### Root-Cause Diagnostics

1. **Primary Technical Blocker (`GroqConfig.max_completion_tokens = 1024`):**
   - In [groq.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/groq.py#L25-L35), `GroqConfig` fixes `max_completion_tokens = 1024`.
   - Even in Stage 3 (`qwen_planner`), `openai/gpt-oss-120b` consumed `921 / 1024` completion tokens (`89.9%` of budget) to reason and generate the 5-task DAG. (Previously observed at `999 / 1024` in synthetic schema testing.)
   - In Stage 4 (`qwen_document_extraction`), the combined 5-document OCR payload caused reasoning tokens + `classifications` + `extracted_fields` to exceed `1024` tokens right before `"inconsistencies"` and `"uncertainties"`, triggering Groq error:
     `max completion tokens reached before generating a valid document... Error: jsonschema: '' does not validate with /required: missing properties: 'inconsistencies', 'uncertainties'`.
   - Note that inspecting the server-returned `failed_generation` string shows the model's extracted content up to truncation was completely accurate: all `5` document classifications with verbatim quotes and all `14` fields (`PAT-1073`, `SUR-HLT-2025-3073`, `Deccan Medicity & Trauma Hospital`, `2025-05-11`..`2025-05-14`, `stay_days: 3`, `room_rent_per_day: 7000`, `doctor_nursing: 32400`, `medicines: 17100`, `consumables: 5500`, `printed_bill_total: 76000`, `["E11.10"]`, `["PROC-ENDO-132"]`).
2. **Notable Working Behaviors Verified Under Real Failure:**
   - **Self-Aware Replanning:** On Call #3, `qwen_planner_replan` inspected the `INVALID_REQUEST` error and emitted `action = "escalate_technical_failure"`, `replan_reason = "Technical failure in document extraction"`, and `escalation_notes = ["Document extraction failed due to token limit"]`.
   - **Clean Error Classification & No Retry Storm:** `RoutedLLMClient` classified HTTP `400 json_validate_failed` as `OutcomeCertainty.DEFINITIVE_FAILURE` (`fallback_reason = "terminal_invalid_request_no_failover"`), preserving healthy quota/cooldown state across all enabled Groq keys and avoiding `groq-key-003`.
   - **Fail-Closed Safety:** No downstream executor ran on unvalidated LLM output, `provisional_payout` remained `0.0`, and human officer authority stayed untouched.

---

## 5. Recommended Remediation (Not Yet Applied)

1. **Increase `GroqConfig.max_completion_tokens`:** Raise the default in [groq.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/llm/providers/groq.py#L32) from `1024` to at least `2048`–`4096` (or configure `reasoning_effort` appropriately for structured JSON extraction on `openai/gpt-oss-120b`), since `921` tokens for planning and `>1024` for 5-document OCR extraction leave insufficient headroom for reasoning models.
2. **Propagate `contextvars` to Stage 5 Parallel Workers:** In [orchestrator.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/orchestrator.py#L505-L508), copy the scoped privacy context (`contextvars.copy_context().run`) into `ThreadPoolExecutor.submit(...)` calls so `orchestrator.privacy_context` propagates cleanly to parallel `Policy`, `Medical`, and `Fraud` workers even when `RoutedLLMClient.default_privacy_context` remains `sensitive_local_only()`.
3. **Re-run single-claim `CLM-0073` live check once authorized** after applying those targeted fixes to verify full Stage 5–8 Groq execution and `₹49,300.00` payout reconciliation.

---

## 6. Post-Execution Offline Verification & Secret Audit

- **Offline Test Suite (`16` modules):** `uv run --all-extras python -m unittest ... -v` passed **`150 / 150`** tests in `45.785s` (`OK`, `0` failures, `0` skipped; excludes the 3 local live-integration modules `test_glm_ocr_live.py`, `test_qwen_each_agent_live.py`, `test_qwen_live_integration.py`).
- **Secret & Host-Path Audit:** Recursive `redact_text` sanitization + regex validation verified zero `gsk_`, `AIza`, `Bearer`, or raw Keychain secrets and zero local user home paths inside [groq_single_claim_pipeline_results.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_single_claim_pipeline_results.json) and this report.
