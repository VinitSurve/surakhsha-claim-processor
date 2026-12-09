# Suraksha Claim Processor — Persistent AI Architecture & State Context

**Last Verified Sync (UTC):** `2026-12-09T14:29Z` (`2026-12-09 19:59 +0530`)  
**Repository URL:** `https://github.com/VinitSurve/surakhsha-claim-processor` *(note repo spelling `surakhsha` vs local folder `suraksha-claim-processor`)*  
**Git Baseline:** Branch `main`, `HEAD` & `origin/main` at `843860e` *(with approved local uncommitted edits across `5` files: `qwen_agents.py`, `routed_client.py`, `tests/test_qwen_pipeline_mocked.py`, `tests/test_provider_routing.py`, `tests/test_register_provider_keys.py`, plus untracked `docs/*.md`)*

---

## 1. Evidence Status Legend
- **VERIFIED**: Directly observed from repository files, command outputs, Git history, or live API checks on `2026-12-09`.
- **REPORTED BUT NOT VERIFIED**: Recorded in historical evaluation reports outside this pre-demo verification run.
- **BLOCKED / PAUSED**: Gated on Groq Free Tier quota limits (full 250-claim run) or pending Git commit/push approval.
- **CLOSED FALSE POSITIVES**: Manually dismissed in GitHub UI by the user (`7f9f0462` secret-scanning alerts).

---

## 2. Project Architecture & Verified Capabilities (**VERIFIED**)

Suraksha Health Insurance processes **100% synthetic** cashless claims using an **explicit DAG Planner–Executor pattern** decoupled from **deterministic INR financial math** and **mandatory human claims-officer approval (`PENDING_HUMAN_DECISION`)**:

1. **Orchestration & Modes (`src/suraksha_claim_processor/orchestrator.py`, `runner.py`):**
   - `AgentOrchestrator` supports `deterministic_baseline`, `qwen_planner_deterministic_executors`, and `qwen_full_agent_pipeline`.
   - Wraps LLM stages in `RoutedLLMClient.scoped_privacy_context(...)` and Stage 5 parallel execution (`Policy`, `Medical`, `Fraud`) via `contextvars.copy_context().run(...)` (`c8ec0fd`).
   - Enforces fail-closed stops, pre-payout contradiction/missing-policy gating, bounded replanning (`max_replans = 2`), and `workflow_status = "PENDING_HUMAN_DECISION"` (`final_decision = None`, `approved_payout = None`).

2. **Planner, Models & Schemas (`planner.py`, `models.py`, `agent_schemas.py`, `qwen_agents.py`):**
   - `ExecutionPlan` + `PlanTask` (`__post_init__`) enforce unique `task_id`s, valid `ExecutorName` values, and acyclic dependencies (Kahn cycle rejection verified).
   - **Updated Prompt (`qwen_agents.py:72-84`):** Requires exact `TASK-001`..`TASK-005` IDs and `task_id` strings inside `depends_on` (`never executor names`), resolving the `CLM-0005` executor-name failure.
   - Six Draft 2020-12 JSON schemas validated (`Draft202012Validator.check_schema`) and `6/6` passed live on Groq `openai/gpt-oss-120b`.
   - Grounding & safety overrides detect ungrounded numbers (`CLM-0014` live catch: `Model guessed room_rent_per_day=3500 despite obscured scan`) and enforce `confirmed_fraud = False`.

3. **Dataset, OCR, Financial Engine & Human Authority (`financials.py`, `executors.py`, `human_review.py`):**
   - `250` claims (`175` train / `37` val / `38` test), `1,250` unique valid PDFs (`585` digital / `665` scanned), `0` training/fine-tuning loops, `0` split leakage, `75`-claim `validation+test` deterministic eval (`100%` outcome, `0.9979` field acc, `₹0.00` MAE).
   - `Decimal` (`ROUND_HALF_EVEN`) math verified across `250 / 250` cases, `C-7781 = ₹63,000.00`, `CLM-0073 = ₹49,300.00`, `CLM-0005 = ₹80,400.00`, shared-policy exhaustion (`₹80k -> ₹60k/₹20k`, `₹0` remaining), and `100%` copay (`₹0`).
   - `PayoutCalculatorExecutor` intentionally holds `TASK-005["expected_payout"] = 0.0` until human sign-off while publishing `provisional_payout` and `supporting_evidence.provisional_financials.expected_payout`.
   - `HumanDecisionAuditLog` blocks automated actor tokens (`AUTO`/`SYSTEM`/`BOT`/`LLM`/`AI`) with `PermissionError` and appends `0o600` records.

4. **Native Multi-Provider Routing, Clean Fixtures & Demo Interfaces (`llm/`, `cli.py`, `web_demo.py`, `scripts/streamlit_app.py`):**
   - **Zero Keypool** (`0` imports anywhere).
   - **`GroqJsonAdapter` (`groq==1.7.0`):** `openai/gpt-oss-120b`, `temperature=0.0`, `top_p=0.9`, `strict_schema=True`, `max_retries=0`, `timeout_seconds=45.0`; per-agent completion budgets (`4096` doc, `2048` planner/policy, `1536` medical/fraud, `1024` replan/default).
   - **Updated Error Preservation (`routed_client.py`):** Tracks `provider_error_type` / `provider_error_message` separately from subsequent `reservation_error_type` / `reservation_error_message`.
   - **Test Fixture Cleanup (`tests/test_register_provider_keys.py`):** Replaced all `11` API-key-shaped dummy strings with unambiguous synthetic placeholders (`0` production-length `AIza`/`gsk_` literals remain in `src/`, `scripts/`, or `tests/`).
   - **Demo UI/CLI:** `cli.main(["scenarios"])` and `cli.main(["process", "--claim-id", "C-7781"])` exit `0`; `web_demo.build_claim_catalog()` returns `10` synthetic claims; `scripts/streamlit_app.py` compiles cleanly and `dashboard_data` serves `250` claims & `C-7781 = ₹63,000.00`. Use **Brave Browser** only.

---

## 3. Providers, Credentials & Verified Status (`2026-12-09`)

| Provider / Engine | Model / Binary | Credentials | Verified Operational Status |
|---|---|---|---|
| **Groq Cloud (Demo Active)** | `openai/gpt-oss-120b` (`groq==1.7.0`) | `5` enabled (`001, 002, 004, 005, 006`) + `1` disabled (`groq-key-003`, 401) in Keychain (`groq:default`) | **`CLM-0073` Final Rehearsal PASSED (`18/18` checks, `5/5` calls, `10.36s`, `8,740` tok, `₹49,300.00`, `$0.004346`)**, plus `6/6` schemas & `CLM-0005/0008/0014` (`14/14` calls paced). |
| **Google Gemini (Paused)** | `gemini-3.8-flash` (`google-genai==3.8.0`) | `10` enabled (`001..010`, `gemini:default`) | Untouched in Groq-only verification; `gemini-3.8-flash` historically `503/504/429`. |
| **Local Ollama (Unloaded / Off)** | `qwen3:8b`, `glm-ocr:latest`, `qwen3:4b`, `llama3.2:latest` | Local install | Verified idle (`ollama ps` empty); zero fallback substitutions. |
| **OCR Engine** | `tesseract 5.5.4` | `/opt/homebrew/bin/tesseract` | Verified (`CLM-0073` `5` docs, `0.9402` mean conf). |

---

## 4. Remaining Limitations & Blockers
1. **Groq Free-Tier Quota vs Unpaced Burst / 250-Claim Sweep:** Sequential burst claims (`~8.5K–10.3K` tok / `10s`) exceed `8,000 TPM` if unpaced; a full 250-claim sweep (`~2.25M` tok, `~$1.13 USD`) exceeds Free Tier `200K TPD` and requires Developer Plan (`250K TPM`, `1K RPM`).
2. **Legacy Non-Secret Test Fixtures (`tests/`):** `test_credential_manager.py`, `test_provider_adapters.py`, and `test_provider_routing.py` still contain short (`19–28`-char) `AIzaFake...` / `gsk_Fake...` strings specifically for prefix redaction regex tests; zero `39`-char Google keys or `>=30`-char Groq key strings remain in code.
3. **Git Working Tree:** `5` tracked files (`+156/-18`) + `5` untracked `docs/*.md` files await commit/push approval.
