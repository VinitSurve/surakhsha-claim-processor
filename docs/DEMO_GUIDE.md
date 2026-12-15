# Demonstration Guide — Suraksha Health Insurance Claim Processor

> [!NOTE]
> All demonstrated claims (`C-7781`, `CLM-0001`–`CLM-2500`) are **100% synthetic Indian-style insurance claim packages**. Every automated workflow halts at `PENDING_HUMAN_DECISION` (`final_decision=None`, `approved_payout=None`) until an authorized human claims officer records a decision.

---

## 1. Option A — Streamlit Demonstration Workbench (Recommended)

Launch from the repository root using `--all-extras` (or `--extra dashboard --extra cloud`):

```bash
uv run --all-extras streamlit run scripts/streamlit_app.py
```

The workbench provides four pages plus a sidebar `Presentation / Demo Mode` toggle:

1. **`Overview Dashboard`** — Renders validated figures directly from JSON manifests:
   - Expanded **`2,500`-claim** deterministic benchmark (`15,985` PDFs, `41` scenarios, `1,750/375/375` splits, `99.68%` policy accuracy, `0.8682` Fraud Macro-F1 / `0.9669` binary F1, `96.24%` payout exact match, `₹3,110.10` MAE, `94.72%` E2E outcome match, `97.60%` primary-250 match, cohort/split tables, and all `132` honest disagreements).
   - Separate Groq **`299`-claim** `validation` extraction benchmark (`held_out_test` = `0` untouched; `100%` schema valid, `99.27%` readable 14-field accuracy vs `99.70%` deterministic, `91.53%` null preservation vs `20.34%` deterministic).
   - Separate **`189`-page** `Tesseract` vs `GLM-OCR` comparison, **`56`-case** Phase 3 stress test (with mandatory same-oracle counterfactual replay disclosure), and Auxiliary Reference Datasets (`1,000` US CMS records, `0` PDFs; `17` Indian reference files, `0` packets).
2. **`Run a Synthetic Claim`** — Curated scenarios starting with `C-7781` (`₹1,03,000 -> ₹63,000.00` provisional):
   - **Execution Engine Modes:**
     - `Deterministic Baseline (Local, 0 LLM)` (`deterministic`)
     - `Groq Live LLM Mode (No Fallback)` (`groq` — live Stage-1 `TASK-001` inference via Keychain `suraksha.llm.groq`; selectable `openai/gpt-oss-120b` or `openai/gpt-oss-20b`; deterministic `TASK-002..005`; zero silent fallback)
     - `Hybrid Mode (Groq + Recorded Fallback)` (`hybrid` — validates Groq fields deterministically and records explicit `fallback_used`, `fallback_reason`, and `field_provenance`)
     - `Orchestrated Local Ollama (qwen3:8b)` (`orchestrated_local`)
   - Live step progress, SVG DAG diagram (`Planner -> TASK-001 -> Parallel Stage 5 -> TASK-005`), document inventory, policy/medical/fraud cards, itemized payout waterfall, downloadable provisional PDF report, and Human Officer sign-off form (`HumanDecisionAuditLog`, `0o600`, non-human actor IDs blocked).
3. **`Execution Trace`** — Deep inspection of task DAG steps, JSON outputs, bounded replan telemetry, and raw artifacts.
4. **`Financial Analysis`** — Rupee deduction waterfall on the active claim + project assumed `12%` replan cost model (`₹17.15/claim` ReAct vs `₹2.254/claim` Planner–Executor = `86.86%` assumed token-cost savings; distinct from measured zero-cost local Phase 3 runs).

---

## 2. Option B — Built-in HTTP Workbench & CLI

```bash
# Built-in HTTP workbench on loopback 127.0.0.1:8765 (0 external web dependencies)
uv run --all-extras python scripts/demo_ui.py --host 127.0.0.1 --port 8765

# CLI execution of C-7781 through ClaimPipelineRunner
uv run --all-extras python scripts/process_claim.py --claim-id C-7781

# Unified package CLI subcommands: process | cost | scenarios | serve
uv run --all-extras suraksha-claim-processor scenarios
uv run --all-extras suraksha-claim-processor process --claim-id C-7781
```

## 3. Recommended 5-Minute Live Demo Script

1. Open **`Overview Dashboard`** -> highlight `2,500` synthetic claims (`94.72%` E2E, `0.9669` binary F1, `96.24%` payout exact), strict `held_out_test` (`0` used in Groq `299` tuning/benchmarking), and the domain boundaries (`1,000` US CMS != Indian PDFs; `17` Indian ref != training packets).
2. Switch to **`Run a Synthetic Claim`** -> choose **`C-7781`** -> run **`Deterministic Baseline (Local, 0 LLM)`** (`₹63,000.00` provisional via room-rent cap `₹5,000 -> 100% -> 50% -> 60%` proportionate deduction).
3. Switch mode to **`Groq Live LLM Mode (No Fallback)`** (with Keychain `suraksha.llm.groq` enabled and synthetic privacy gate active) -> run **`C-7781`** -> show live `openai/gpt-oss-120b` Stage-1 latency/tokens alongside redacted diagnostics (no keys, aliases, `cred-*`, or `org_*` exposed) and deterministic `₹63,000.00` payout.
4. Show **`CLM-0218`** (missing hospital bill -> safe escalation at `₹0.00`) and attempt to submit `AUTO-1` in Human Sign-Off -> demonstrate deterministic block, then finalize cleanly as `OFFICER_PRIYA`.
5. Open **`Financial Analysis`** -> show `C-7781` rupee deduction waterfall (`₹1,03,000` -> `₹75,000` -> `₹63,000.00`).
