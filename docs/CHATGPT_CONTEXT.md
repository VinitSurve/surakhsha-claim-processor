# Suraksha Claim Processor — Self-Contained ChatGPT Project Context

**Verified Date (UTC):** `2026-12-09T14:29Z` (`2026-12-09 19:59 +0530`)  
**GitHub Repo:** `https://github.com/VinitSurve/surakhsha-claim-processor` (`main` @ `843860e` + 5 clean uncommitted files)  
**Local Workspace:** `/Users/vinit/Vinit/ITM/Agent AI Foundations/Major Project/suraksha-claim-processor`

---

## 1. Architecture & Core Controls (**VERIFIED**)
- **Suraksha Health Insurance — Intelligent Cashless Claim Processing Using the Planner–Executor Pattern** (`250` synthetic claims / `1,250` PDFs + preserved case study `C-7781`; strictly inference-only).
- **Mandatory Safeguards:** Explicit 5-task acyclic DAG (`Kahn` + `max_replans=2`) -> `Decimal` financial math (`financials.py`) -> mandatory `PENDING_HUMAN_DECISION` (`final_decision=None`, `approved_payout=None`, `TASK-005["expected_payout"]=0.0` hold, `confirmed_fraud=False`, `HumanDecisionAuditLog` blocking `AUTO`/`BOT` at `0o600`) -> fail-closed `sensitive_local_only()` privacy gate + Stage 5 `contextvars` propagation -> `AMBIGUOUS_OUTCOME` `STOP` (`HTTP 500/502/503/408/504`/timeouts) -> native Keychain credential subsystem (zero Keypool). Use **Brave Browser** only.

---

## 2. Final Verification Results (`2026-12-09` — **VERIFIED**)
- **GitHub Secret Alerts Closed + Fixture Cleanup:** Alerts on `7f9f0462` dismissed by user; all `11` dummy strings in `tests/test_register_provider_keys.py` replaced with `synthetic-*` placeholders (`3/3` tests OK, `0` production-length API-key patterns anywhere in `src/`, `scripts/`, `tests/`).
- **Complete Offline Regression Suite (`16` modules):** **`156 / 156` passed in `48.569s`** (`OK`, `0` failed, `0` skipped).
- **Final Groq-Only `CLM-0073` Live Rehearsal (`openai/gpt-oss-120b`, `fallback_providers=()`, Tesseract OCR, `ollama ps` idle):**
  - **`5 / 5` calls passed** (`groq-key-001/002/004`, `groq-key-003` disabled/excluded, `0` replans, `0` truncations).
  - **`10.36s`** wall time, **`8,740` tokens** (`4,892` in + `3,848` out, `$0.004346` USD), gross **`₹76,000.00`** -> **`₹49,300.00`** provisional payout (`-₹10,500` excess, `-₹16,200` proportionate), **`18 / 18` checks PASSED**, `PENDING_HUMAN_DECISION`.
- **Paced Multi-Claim & Schema Coverage:** `6 / 6` Draft 2020-12 schemas live-verified; paced `CLM-0005` (`₹80,400.00`), `CLM-0008` (`₹0.00`), `CLM-0014` (`₹0.00`, grounding catch) passed `3 / 3` (`14/14` calls OK).
- **Demonstration Surfaces Ready:** CLI (`scenarios`, `process C-7781`), HTTP workbench (`web_demo` `10` synthetic claims), and Streamlit app (`scripts/streamlit_app.py` compiled, `dashboard_data` `250` claims & `C-7781 = ₹63,000.00`) all verified.

---

## 3. Pending Approvals / Open Items
- Commit & push approval for the `5` modified tracked files (`qwen_agents.py`, `routed_client.py`, `test_qwen_pipeline_mocked.py`, `test_provider_routing.py`, `test_register_provider_keys.py`) and optional `docs/*.md`.
- Groq Free Tier `8,000 TPM` / `200K TPD` limits remain the sole blocker for unpaced multi-claim bursts or a full `250`-claim sweep (`~$1.13 USD`, paused pending Developer Tier confirmation).
