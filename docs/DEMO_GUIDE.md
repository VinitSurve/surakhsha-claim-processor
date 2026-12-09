# Demonstration Guide — CLI & Local Web Workbench

All demonstrations run strictly on **local synthetic claim packages** on `127.0.0.1` without external servers or cloud transmission.

> **Browser Policy:** Open the local web UI using **Brave Browser** (do not use Chrome or Chromium).

---

## 1. Option A — Interactive Local Web Workbench

Start the local web application:

```bash
uv run python scripts/demo_ui.py --port 8765
# Or via package console script:
uv run suraksha-claim-processor serve --port 8765
```

Open **`http://127.0.0.1:8765`** in **Brave Browser**:

1. **Valid Claim With Deductions (`C-7781`):**
   - Select `C-7781 — room_rent_limit_exceeded` and click **Process Selected Claim**.
   - Inspect:
     - **Workflow Status:** `PENDING_HUMAN_DECISION`, `final_decision = None`, `recommended_action = RECOMMEND_APPROVAL_WITH_DEDUCTIONS`.
     - **Planner DAG:** `TASK-001`..`TASK-005` with dependencies (`TASK-005` depends on `TASK-002` and `TASK-003`).
     - **Payout Breakdown:** Billed `INR 1,03,000.00` -> Room excess `-INR 12,000.00`, Proportionate deduction `-INR 15,000.00`, Excluded consumables `-INR 6,000.00`, Eligible `INR 70,000.00`, Co-pay `-INR 7,000.00`, **Provisional Payout `INR 63,000.00`**.
   - Attempt recording an automated rejection (`AUTO-1`) -> blocked with `HTTP 403`.
   - Record final decision as `OFFICER-101` (`APPROVED_WITH_DEDUCTIONS`) -> `final_decision` updates and `audit_history` appends immutably.

2. **Escalated Missing-Document Claim (`CLM-0218`):**
   - Select `CLM-0218 — missing_hospital_bill` and click **Process Selected Claim**.
   - Verify `TASK-001` reports `missing_documents: ["hospital_bill"]`, dependent `TASK-002`..`TASK-005` skip cleanly, `recommended_action = RECOMMEND_REQUEST_DOCUMENTS`, and `provisional_payout = INR 0.00`.

3. **Custom Synthetic Upload:**
   - Upload PDFs from `data/case_studies/C-7781/documents/` under ID `SYNTH-DEMO-01` using **Upload & Run Ingestion + DAG**.

4. **Cost Analysis Panel:**
   - View ReAct (`INR 17.15/claim`, `INR 5,14,500/month`) vs Planner–Executor (`INR 2.254/claim`, `INR 67,620/month`, `86.86%` savings) plus measured local Phase 3 Ollama token counts (`$0` API spend).

---

## 2. Option B — Repeatable CLI Walkthrough

```bash
# List featured built-in synthetic claims
uv run suraksha-claim-processor scenarios

# Run valid C-7781 assessment (PENDING_HUMAN_DECISION, INR 63,000.00)
uv run suraksha-claim-processor process --claim-id C-7781

# Run escalated missing-bill claim CLM-0218 (HOLD / RECOMMEND_REQUEST_DOCUMENTS, INR 0.00)
uv run python scripts/process_claim.py --claim-id CLM-0218

# Finalize C-7781 as authorized human claims officer OFFICER-101
uv run suraksha-claim-processor process --claim-id C-7781 --officer-id OFFICER-101 --decision APPROVED_WITH_DEDUCTIONS --reason "Verified deductions"

# Reproducible cost table
uv run suraksha-claim-processor cost --days 30
```
