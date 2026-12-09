# Suraksha Claim Processor — Exact Operational Handoff

**Updated (UTC):** `2026-12-09T14:29Z` (`2026-12-09 19:59 +0530`)  
**Status Classification:** Demonstration Ready for Deterministic CLI/UI & Single-Claim Live Groq (`CLM-0073` **`18/18` PASSED**, **`156/156` Offline Tests PASSED**, GitHub Secret Alerts Closed)

---

## 1. Exact Git & Working-Tree State (**VERIFIED**)
- **Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor` (`main` @ `843860e`, `0` ahead / `0` behind `origin/main`).
- **Uncommitted Modified Tracked Files (`git diff --stat`: `5` files, `+156/-18` lines):**
  - `src/suraksha_claim_processor/qwen_agents.py`
  - `src/suraksha_claim_processor/llm/routed_client.py`
  - `tests/test_qwen_pipeline_mocked.py`
  - `tests/test_provider_routing.py`
  - `tests/test_register_provider_keys.py`
- **Untracked Local Docs Only:** `docs/{AI_CONTEXT,CHATGPT_CONTEXT,DECISIONS,HANDOFF,SESSION_LOG}.md`.
- **Untouched:** Production routing defaults (`RouterConfig`), `reports/*`, `data/*`, `docs/DECISIONS.md`, Keychain credentials (`10` Gemini enabled, `5` Groq enabled + `groq-key-003` disabled), and local Ollama (`0` loaded models).

## 2. Latest Verification Summary (`2026-12-09`)
- **Stage 1 (Fixture Cleanup):** `11` dummy API-key-shaped strings cleaned in `tests/test_register_provider_keys.py`; `0` production-length `AIza`/`gsk_` literals in codebase; registration tests `3 / 3` passed (`0.006s`).
- **Stage 2 (Offline Suite):** All `16` modules passed **`156 / 156` in `48.569s`** (`OK`, `0` failed, `0` skipped).
- **Stage 3 (`CLM-0073` Live Groq Rehearsal):** **`18 / 18` checks PASS**, **`5 / 5` calls** (`groq-key-001/002/004`), **`10.36s` wall**, **`8,740` tokens** (`4,892 in + 3,848 out`, `$0.004346`), gross `₹76,000.00` -> **`₹49,300.00`** provisional payout, `PENDING_HUMAN_DECISION` (`final_decision=None`). *(Difference vs historical `9.75s` / `8,488` tok explained cleanly by `+70` prompt tokens from `qwen_planner` prompt fix + `+182` normal completion variance.)*
- **Stage 4 (Demo Interfaces & Safety):** CLI (`process`, `scenarios`), `web_demo` (`10` claims), `streamlit_app.py` / `dashboard_data`, `Decimal` math, `HumanDecisionAuditLog` (`AUTO` blocked, `0o600`), and fail-closed privacy/ambiguous stops all verified passing.

## 3. Live Demonstration Commands (Brave Browser + `uv run --extra cloud`)
```bash
cd "/Users/vinit/Vinit/ITM/Agent AI Foundations/Major Project/suraksha-claim-processor"

# Deterministic CLI C-7781 walkthrough
uv run suraksha-claim-processor process --claim-id C-7781

# Web Workbench / Streamlit Dashboard (open in Brave Browser only)
uv run suraksha-claim-processor serve --port 8765 --no-open
uv run --extra dashboard streamlit run scripts/streamlit_app.py --server.headless true
```

## 4. Remaining Approvals / Blockers
1. **Git Commit & Push:** Approve staging/committing the `5` modified code/test files (and `docs/*.md` if desired).
2. **Groq Tier Capacity:** Keep `~65s` spacing between sequential live Groq claims on Free Tier (`8,000 TPM`), or confirm Developer Tier (`250K TPM`) before any multi-claim or full 250-claim run (`~$1.13 USD`).
