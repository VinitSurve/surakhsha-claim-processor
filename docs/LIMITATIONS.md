# Known Limitations, Boundaries & Disclosures — Suraksha Claim Processor

All limitations below reflect verified behavior across source code, manifests, and evaluation reports ([PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md)).

---

## 1. Dataset & Domain Boundaries

1. **Synthetic Cashless Claims Only (`2,500` Expanded + `250` Primary):** All full 5-PDF hospitalization packages (`15,985` PDFs across `CLM-0001`–`CLM-2500` plus `C-7781`) are **100% synthetic Indian-style claims**. No public dataset of genuine Indian itemized 5-PDF cashless hospital claims was obtainable cleanly (`0` Indian PDF packets in `data/real_indian/`).
2. **US CMS (`1,000` Records) != Indian Cashless Claim Processing:** `data/real/` holds de-identified structured **US Medicare** rows (`2008 BSA Inpatient Claims PUF`, `0` PDFs, `0` Indian TPA tariff fields) usable only for schema/provenance checks (`NOT EVALUABLE` for the 5-PDF workflow).
3. **Indian Regulatory Reference Artifacts (`17` Files) != Training/Evaluation Dataset:** `data/real_indian/` contains official IRDAI/NHCX/FHIR/CIO circulars and `449` Ombudsman award prose descriptions for domain alignment checks only.

---

## 2. LLM Extraction, Provider & Inference Boundaries

4. **Inference vs Training (`Groq` & `[ml]`):** `Groq` (`openai/gpt-oss-120b`, `openai/gpt-oss-20b`) runs **hosted API inference**, not model fine-tuning. Optional `[ml]` packages (`lightgbm`, `scikit-learn`, `mlx-lm`) are installed solely for readiness baselines (`0` trained model weights/adapters exist).
5. **Blanket Groq Extraction Not Adopted for Batch Adjudication:** Even though interactive `groq` / `hybrid` Stage-1 live inference is wired into `streamlit_app.py` via [groq_service.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/groq_service.py), the `299`-claim validation evaluation showed `openai/gpt-oss-120b` trailed deterministic regex on 14-field exact match (`89.83%` vs `95.76%`) and cross-doc inconsistency detection (`71.57%` vs `91.97%`), lacked newer extended policy fields (`deductible`, `icu_limit_per_day`, `disease_sublimit`), and committed `5` obscured-slot fill violations (though far fewer than deterministic regex's `47/59`).
6. **Gemini Live API Quota Exhaustion & Provider Failure Behavior:** All `10` registered `suraksha.llm.gemini` credentials returned HTTP `429` (`RESOURCE_EXHAUSTED`, free-tier quota `0`) during Dec 2026 live testing, and `groq-key-003` remains disabled after HTTP `401`. Live external cloud execution depends on external quota and network stability.
7. **Schema Constraints Are Not Universal Hallucination Prevention:** Draft 2020-12 strict JSON schemas and grounding guards catch specific structural/obscured-guess failures (`299/299` schema valid, `0` ungrounded numeric inventions in `299` validation runs), but semantic OCR misreads (`hospital_name` truncation, `I21.4` vs `121.4`) still occur.

---

## 3. Pipeline Architecture & Benchmark Methodological Boundaries

8. **Deterministic Downstream Adjudication & Heuristic Fraud Scoring:** Policy rules, ICD/CPT code checks, additive fraud risk heuristics (`[0.0, 1.0]`, `confirmed_fraud=False`), and `Decimal` payout math remain deterministic in **all** execution modes. `FraudScoreExecutor` is a rule-based risk score, **not** a calibrated ML probability.
9. **`TASK-005` Zeroed Expected Payout & Human Sign-Off Enforcement:** `provisional_payout` holds the computed rupee recommendation (`₹63,000.00` for `C-7781`), while `task_outputs["TASK-005"]["expected_payout"]` stays `0.0` until a human claims officer sets `final_decision` and `approved_payout` (`workflow_status="PENDING_HUMAN_DECISION"`).
10. **Remaining `132 / 2,500` Pipeline Outcome Disagreements:** Even post-remediation (`94.72%` E2E), `132` outcome mismatches remain: `36` `disease_sublimit_capped` claims where eligible bill < cap (`₹0.00` deduction -> `RECOMMEND_APPROVAL` vs frozen GT label `APPROVED_WITH_DEDUCTIONS`), `29` uninjected `operational_failure_simulation` claims (covered instead by `9/9` replan tests), `24` `duplicate_claim_attempt` cases (`21` primary + `3` unpaired repeat IDs), and `~43` dense multi-page scan OCR variances.
11. **`ClaimHistoryStore` Integration Asymmetry:** [ClaimHistoryStore](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/src/suraksha_claim_processor/history.py) is an in-memory `RLock` store (no persistent database). `ClaimPipelineRunner` reads and writes completed claims to it; `AgentOrchestrator` reads it during Stage 5 and delegates in `det_runner`, but orchestrated LLM/`groq`/`hybrid` flows and `record_human_decision()` do not automatically write newly processed claims back into `history_store`.
12. **Bounded Replanning Scope (`max_replans = 2`):** Only `qwen_full_agent_pipeline` Stage 1 (`TASK-001`) re-executes (`TASK-001-REPLAN-N`); Stages 5, 6, and 8 log diagnostic `replan_events` and escalate safely without re-running downstream tasks. `DAG` definitions (`planner.py`, `qwen_agents.py`) list `("TASK-002", "TASK-003")` on `TASK-005.depends_on` (relying on executor scheduling order to ensure `TASK-004` completes beforehand).
13. **Counterfactual Track C Same-Oracle Disclosure:** Track C's `96.43%` (`54/56`) E2E / `100%` payout score replays `track_b_checkpoint.jsonl` against `evaluate_case_oracle(case_spec)` — the same oracle behind `ground_truth_calculations.json` — proving internal guardrail enforcement rather than independent clinical accuracy.
14. **Academic Prototype Security Boundaries:** `PrivacyRequestContext.authorized_by` and `officer_id` are caller-supplied strings; production hospital/TPA rollout would require OIDC/IdP auth, RBAC, patient consent tracking, KMS encryption at rest, tamper-evident persistence, and hospital tariff feeds.
