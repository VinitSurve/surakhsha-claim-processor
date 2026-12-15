# Persistent ChatGPT / Reviewer Context Card — Suraksha Claim Processor

**GitHub:** `https://github.com/VinitSurve/surakhsha-claim-processor` (`main`)  
**Canonical Truth Ledger:** [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md)

---

## Quick Verified Facts (Never Contradict or Conflate)

- **Project Identity:** MCA Major Project (Case Study 51, CO4 Session 16) — Suraksha Health Insurance Cashless Claim Processing via Planner–Executor Pattern (`Planner` -> 5 specialized executors `TASK-001`..`TASK-005`, Stage 5 parallel `Policy` + `Medical` + `Fraud` in `AgentOrchestrator`).
- **Datasets & Domain Isolation:**
  - `2,500` **Expanded Synthetic Indian-Style Claims** (`15,985` PDFs, `41` scenarios, splits `1,750/375/375`, preserving `250` legacy claims / `1,250` PDFs + `C-7781` `₹1,03,000 -> ₹63,000.00`).
  - `1,000` **US CMS Medicare PUF records** (`data/real/`, `700/150/150`, `0` PDFs — schema/provenance only, not Indian cashless PDFs).
  - `17` **Indian Statutory/FHIR/Ombudsman files** (`data/real_indian/`, `449` Ombudsman narratives, `0` itemized hospital PDF packets).
- **Verified Post-Fix `2,500`-Claim Pipeline Metrics:**
  - `2,500/2,500` completed (`0` exceptions, `100%` valid DAGs, `9/9` replan tests pass): **`99.68%`** policy, **`99.68%`** medical, **`0.8682`** Fraud Macro-F1, **`0.9669`** Fraud Binary F1 (`0.6415`/`0.8750` on extended-policy slice), **`96.24%`** exact payout (`₹3,110.10` MAE), **`94.72%`** E2E (`97.60%` `existing_250`; `94.80% / 94.67% / 94.40%` `dev/val/held_out`), with `132` honest remaining disagreements explicitly broken down (`36` disease sub-limit < cap, `29` uninjected fault-sim, `24` duplicate-claim pairings, `~43` dense scan variance).
- **Separate Groq `299`-Claim Validation Benchmark (`held_out_test` = `0` untouched):**
  - `openai/gpt-oss-120b` (`strict=True` + Keychain): `100%` schema valid, `100%` classification/missing/dup, `71.57%` inconsistency (vs `91.97%` det.), `99.27%` 14-field accuracy (vs `99.70%`), `89.83%` whole-claim exact (vs `95.76%`), **`91.53%` (`54/59`) null preservation** (vs `20.34%`), `0` ungrounded hallucinations, `$0.579246` est. cost (`3,691.29 ms` mean latency).
  - *Boundary:* Hosted **inference**, NOT training (`0` fine-tuned weights). Evaluated & NOT enabled as a blanket deterministic replacement.
- **Interactive Streamlit Workbench (`scripts/streamlit_app.py`):**
  - Wires `groq_service.py` into `AgentOrchestrator` for Stage-1 live `groq` / `hybrid` extraction on `openai/gpt-oss-120b` & `openai/gpt-oss-20b` using macOS Keychain (`suraksha.llm.groq`), keeping `TASK-002..005` deterministic, secrets redacted, and Overview metrics synced to validated JSONs.
- **Other Separate Benchmarks:** `189`-page OCR (`Tesseract 445.51 ms/pg` / `0.9706` recall vs `GLM-OCR 19,614.61 ms/pg` / `0.2242` CER) and `56`-case Phase 3 (`Track A 38/56`, `Track B 38/56`, `B-full 36/56`, `Counterfactual Track C 54/56` w/ **same-oracle replay** disclaimer).
- **Governance:** Always `PENDING_HUMAN_DECISION` (`final_decision=None`, `approved_payout=None`, `TASK-005.expected_payout=0.0`, `confirmed_fraud=False`); fail-closed privacy default; Keypool strictly excluded; academic prototype only.
