"""Suraksha | Intelligent Claims Workbench (Optional Streamlit Demonstration UI).

Thin presentation layer over the existing Suraksha Planner-Executor backend.
Uses local synthetic claims only, performs no cloud calls, enforces
PENDING_HUMAN_DECISION human review authority, and contains zero duplicated
payout, policy, or planning business logic.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suraksha_claim_processor.dashboard_data import (
    build_execution_trace_view,
    build_financial_analysis_view,
    list_available_synthetic_claims,
    load_overview_metrics,
    run_synthetic_claim_pipeline,
)


def _fmt_inr(value: Any) -> str:
    """Format an INR numeric value consistently, or N/A if unavailable."""
    if value is None:
        return "N/A"
    return f"₹{float(value):,.2f}"


def _fmt_pct(value: Any) -> str:
    """Format a [0, 1] ratio as a percentage string."""
    if value is None:
        return "N/A"
    return f"{float(value) * 100:.2f}%"


@st.cache_data(show_spinner=False)
def _cached_overview_metrics(repo_root_str: str) -> dict[str, Any]:
    """Cache read-only manifest and evaluation summaries; never claim runs."""
    return load_overview_metrics(Path(repo_root_str))


@st.cache_data(show_spinner=False)
def _cached_claim_catalog(repo_root_str: str) -> list[dict[str, Any]]:
    """Cache read-only discovery of available local synthetic claims."""
    return list_available_synthetic_claims(Path(repo_root_str))


def _render_overview_page(overview: dict[str, Any]) -> None:
    """Render Page 1: Dataset, split evaluation, OCR, and Phase 3 benchmarks."""
    st.title("Overview Dashboard")
    st.caption(
        "Read-only telemetry loaded from `data/manifests/` and `reports/`. "
        "All dataset and benchmark values below are historical synthetic measurements — never fabricated."
    )

    for warn in overview.get("warnings") or []:
        st.warning(f"Artifact notice: {warn}")

    ds = overview.get("dataset") or {}
    ev = overview.get("evaluation") or {}

    st.subheader("Synthetic Dataset & Integrity Status")
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Total Synthetic Claims", ds.get("primary_claims_total") or "N/A")
    k2.metric("Total PDF Documents", f"{ds['primary_documents_total']:,}" if ds.get("primary_documents_total") else "N/A")
    k3.metric("Insurance Scenarios", ds.get("scenario_count") or "N/A")
    val_ok = ds.get("validation_passed")
    err_sum = sum(int(ds.get(k) or 0) for k in ("schema_errors", "file_errors", "financial_reconciliation_errors"))
    k4.metric("Dataset Validation", f"PASSED ({err_sum} err)" if val_ok else ("FAILED" if val_ok is False else "N/A"))
    k5.metric("C-7781 Case Study", "Valid" if ds.get("case_study_c7781_valid") else "Unverified")

    split_info = ", ".join(str(s) for s in (ev.get("evaluated_splits") or [])) or "validation + test"
    st.subheader(f"Pipeline Evaluation Metrics ({split_info})")
    e1, e2, e3, e4, e5 = st.columns(5)
    e1.metric("Doc Classification Acc.", _fmt_pct(ev.get("document_classification_accuracy")))
    e2.metric("Field Extraction Acc.", _fmt_pct(ev.get("overall_field_extraction_accuracy")))
    e3.metric("Payout Exact Match", _fmt_pct(ev.get("payout_exact_match_accuracy")))
    e4.metric("Escalation Prec. / Recall", f"{_fmt_pct(ev.get('escalation_precision'))} / {_fmt_pct(ev.get('escalation_recall'))}")
    e5.metric("Autonomous Rejections", ev.get("automated_rejections_count") if ev.get("automated_rejections_count") is not None else "N/A")

    col_left, col_right = st.columns(2)
    with col_left:
        st.markdown("**Dataset Split Distribution (Claims & PDFs)**")
        splits = ds.get("splits") or []
        if splits:
            df_splits = pd.DataFrame(splits).set_index("split")
            st.bar_chart(df_splits[["claims", "documents"]])
            st.dataframe(df_splits.reset_index(), width="stretch", hide_index=True)
        else:
            st.info("Split manifest summary unavailable.")

    with col_right:
        st.markdown("**Digital vs Scanned Document Counts**")
        modes = ds.get("render_modes") or []
        if modes:
            df_modes = pd.DataFrame(modes).set_index("render_mode")
            st.bar_chart(df_modes[["documents"]])
            st.dataframe(df_modes.reset_index(), width="stretch", hide_index=True)
        else:
            st.info("Rendering mode breakdown unavailable.")

    st.subheader("Core Pipeline Accuracy Summary")
    eval_chart_rows = [
        {"Metric": "Doc Classification", "Score": ev.get("document_classification_accuracy")},
        {"Metric": "Field Extraction", "Score": ev.get("overall_field_extraction_accuracy")},
        {"Metric": "Missing Doc Detection", "Score": ev.get("missing_document_detection_accuracy")},
        {"Metric": "Payout Exact Match", "Score": ev.get("payout_exact_match_accuracy")},
        {"Metric": "Escalation Precision", "Score": ev.get("escalation_precision")},
        {"Metric": "Escalation Recall", "Score": ev.get("escalation_recall")},
        {"Metric": "End-to-End Outcome", "Score": ev.get("end_to_end_outcome_accuracy")},
    ]
    eval_chart_rows = [r for r in eval_chart_rows if r["Score"] is not None]
    if eval_chart_rows:
        df_eval = pd.DataFrame(eval_chart_rows).set_index("Metric")
        st.bar_chart(df_eval[["Score"]])

    st.subheader("OCR Benchmark Comparison (Tesseract vs GLM-OCR)")
    ocr_rows = overview.get("ocr_comparison") or []
    if ocr_rows:
        df_ocr = pd.DataFrame(ocr_rows)
        st.dataframe(df_ocr, width="stretch", hide_index=True)
        st.bar_chart(df_ocr.set_index("engine")[["financial_field_accuracy", "key_token_recall"]])
    else:
        st.info("OCR benchmark comparison artifact unavailable.")

    st.subheader("Phase 3 Semantic Evaluation (Tracks A, B, B-full, Counterfactual C)")
    st.info(
        "Scope disclosure: Phase 3 evaluates 56 synthetic cases (16 re-audited PDF-backed claims + 40 independent structured claims). "
        "Track B-full is a diagnostic multi-agent run, and Counterfactual Track C replays Track B checkpoints offline against the same synthetic oracle "
        "(it does not claim real-world claims generalization)."
    )
    p3_rows = overview.get("phase3_comparison") or []
    if p3_rows:
        df_p3 = pd.DataFrame(p3_rows)
        st.dataframe(df_p3, width="stretch", hide_index=True)
        st.bar_chart(
            df_p3.set_index("track")[
                ["clean_e2e_rate", "exact_payout_rate", "escalation_precision", "escalation_recall"]
            ]
        )
    else:
        st.info("Phase 3 evaluation artifacts unavailable.")

    with st.expander("Scenario & Expected Outcome Counts (250 Primary Synthetic Claims)"):
        c_s, c_o = st.columns(2)
        sc_map = ds.get("scenario_counts") or {}
        oc_map = ds.get("expected_outcomes") or {}
        c_s.dataframe(
            pd.DataFrame([{"scenario": k, "claims": v} for k, v in sc_map.items()]),
            width="stretch",
            hide_index=True,
        )
        c_o.dataframe(
            pd.DataFrame([{"expected_outcome": k, "claims": v} for k, v in oc_map.items()]),
            width="stretch",
            hide_index=True,
        )


def _render_run_claim_page(claims_catalog: list[dict[str, Any]]) -> None:
    """Render Page 2: Synthetic claim runner with human-authority guardrails."""
    st.title("Run a Synthetic Claim")
    st.info(
        "Privacy & Safety Guard: Only curated local synthetic claims from this repository can be selected "
        "(no arbitrary file uploads, host paths, or cloud LLM calls). All executions enforce "
        "workflow_status = PENDING_HUMAN_DECISION and final_decision = None."
    )

    if not claims_catalog:
        st.error("No synthetic claims found under `data/case_studies` or `data/generated`.")
        return

    labels: list[str] = []
    id_by_label: dict[str, str] = {}
    for row in claims_catalog:
        exp_pay = row.get("expected_payout")
        pay_str = _fmt_inr(exp_pay) if exp_pay is not None else "N/A"
        label = (
            f"{row['claim_id']} | {row['split']} | {row['scenario']} "
            f"| Docs: {row['document_count']} | Synth Ref: {row['expected_outcome']} ({pay_str})"
        )
        labels.append(label)
        id_by_label[label] = row["claim_id"]

    c_sel, c_ocr = st.columns([3, 1])
    selected_label = c_sel.selectbox("Select Synthetic Claim Package", labels, index=0)
    selected_claim_id = id_by_label[selected_label]
    ocr_backend = c_ocr.selectbox("OCR Backend (Local Only)", ["tesseract", "auto"], index=0)

    # First button on page: runs fresh un-cached execution via existing AgentOrchestrator
    if st.button("Run Claim", type="primary"):
        with st.spinner(f"Executing Suraksha deterministic planner-executor pipeline on {selected_claim_id}..."):
            result = run_synthetic_claim_pipeline(
                selected_claim_id,
                repo_root=REPO_ROOT,
                ocr_backend=ocr_backend,
            )
            st.session_state["last_assessment"] = result

    assessment = st.session_state.get("last_assessment")
    if not assessment:
        st.caption("Select a synthetic claim above and click **Run Claim** to inspect planner, executors, payout, and human-review outputs.")
        return

    if not assessment.get("ok"):
        st.error(f"Failed executing claim `{assessment.get('claim_id')}`: {assessment.get('error')}")
        return

    st.warning(
        f"Human Decision Authority Active — Workflow Status: `{assessment.get('workflow_status')}` | "
        f"`final_decision`: `{assessment.get('final_decision')}` | "
        f"`approved_payout`: `{assessment.get('approved_payout')}`. "
        "An authorized human claims officer must approve, modify, or reject this recommendation."
    )

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Claim ID", assessment.get("claim_id") or "N/A")
    m2.metric("Recommended Action", assessment.get("recommended_action") or "N/A")
    m3.metric("Provisional Payout", _fmt_inr(assessment.get("provisional_payout")))
    m4.metric(
        "Mean OCR Confidence",
        f"{assessment['mean_ocr_confidence']:.3f}" if assessment.get("mean_ocr_confidence") is not None else "N/A",
    )

    gt_ref = assessment.get("ground_truth_reference")
    if gt_ref:
        st.caption(
            f"Synthetic Ground-Truth Reference (`{assessment.get('claim_id')}`, scenario `{gt_ref.get('scenario')}`): "
            f"Expected Outcome = `{gt_ref.get('expected_outcome')}`, Expected Payout = `{_fmt_inr(gt_ref.get('expected_payout'))}`"
        )

    plan_tasks = ((assessment.get("plan") or {}).get("tasks")) or []
    st.subheader("Planner DAG Plan")
    if plan_tasks:
        plan_rows = [
            {
                "task_id": t.get("task_id"),
                "executor": str(getattr(t.get("executor"), "value", t.get("executor")) or ""),
                "depends_on": ", ".join(t.get("depends_on") or []) or "ROOT (none)",
                "description": t.get("description") or "",
            }
            for t in plan_tasks
        ]
        st.dataframe(pd.DataFrame(plan_rows), width="stretch", hide_index=True)

    task_outputs = assessment.get("task_outputs") or {}
    t1 = task_outputs.get("TASK-001") or {}
    t2 = task_outputs.get("TASK-002") or {}
    t3 = task_outputs.get("TASK-003") or {}
    t4 = task_outputs.get("TASK-004") or {}
    t5 = task_outputs.get("TASK-005") or {}

    col_a, col_b = st.columns(2)
    with col_a:
        st.subheader("Document Extraction & Issues (TASK-001)")
        ing_docs = ((t1.get("ingestion") or {}).get("documents")) or []
        st.write(f"- Classified / ingested files: **{len(ing_docs)}**")
        st.write(f"- Missing mandatory documents: `{assessment.get('missing_documents') or []}`")
        st.write(f"- Duplicate documents: `{assessment.get('duplicate_documents') or []}`")
        st.write(f"- Consistency issues: `{assessment.get('consistency_issues') or []}`")

        st.subheader("Policy Verification (TASK-002)")
        st.write(f"- Policy Valid: **{t2.get('valid')}** (`{t2.get('policy_status')}` / `{t2.get('policy_id')}`)")
        st.write(
            f"- Sum Insured: **{_fmt_inr(t2.get('sum_insured'))}** | Room Rent Limit: **{_fmt_inr(t2.get('room_rent_limit'))}/day** | "
            f"Co-pay: **{t2.get('co_payment_pct')}%** | Consumables Covered: **{t2.get('consumables_covered')}**"
        )
        if t2.get("reasons"):
            st.write(f"- Policy reasons: {t2.get('reasons')}")

    with col_b:
        st.subheader("Medical Code Check (TASK-003)")
        st.write(f"- Valid codes & diagnosis consistency: **{t3.get('valid')}**")
        st.write(f"- Unrecognized codes: `{t3.get('unrecognized_codes') or []}` | Inconsistent diagnosis: `{t3.get('inconsistent_diagnosis')}`")
        if t3.get("reasons"):
            st.write(f"- Clinical check reasons: {t3.get('reasons')}")

        st.subheader("Fraud Risk Assessment (TASK-004)")
        st.write(
            f"- Risk Score: **{t4.get('risk_score')}** | Level: **{t4.get('fraud_risk_level')}** | "
            f"`confirmed_fraud`: **`{t4.get('confirmed_fraud')}`** (non-conclusive signal only)"
        )
        indicators = t4.get("indicators") or []
        if indicators:
            for ind in indicators:
                st.write(f"  - `{ind}`")
        else:
            st.write("- Fraud indicators: None detected")

    st.subheader("Provisional Payout, Deductions & Human Escalation (TASK-005)")
    st.write(f"- Issue Categories: `{assessment.get('issue_categories') or []}`")
    if assessment.get("validation_failures"):
        st.error(f"Validation failures holding payout: {assessment.get('validation_failures')}")
    if assessment.get("deduction_explanations"):
        for exp in assessment.get("deduction_explanations") or []:
            st.write(f"- Deduction explanation: {exp}")
    if assessment.get("human_review_reasons"):
        for reason in assessment.get("human_review_reasons") or []:
            st.write(f"- Human escalation reason: {reason}")
    with st.expander("Supporting Evidence & Reconciled Task-005 Output"):
        st.json(
            {
                "supporting_evidence": assessment.get("supporting_evidence") or {},
                "task_005_payout_fields": {
                    k: t5.get(k)
                    for k in (
                        "reconciled_line_items_total",
                        "room_rent_total",
                        "room_rent_excess_deduction",
                        "proportionate_deduction",
                        "excluded_consumables_deduction",
                        "other_exclusions_deduction",
                        "sum_insured_cap_deduction",
                        "expected_eligible_amount",
                        "co_payment_deduction",
                        "provisional_payout",
                    )
                    if k in t5
                },
            }
        )


def _render_trace_page() -> None:
    """Render Page 3: Ordered DAG execution trace, replanning, escalations, and executor roles."""
    st.title("Execution Trace")
    trace_view = build_execution_trace_view(st.session_state.get("last_assessment"))

    st.subheader("Suraksha Specialized Executors Reference")
    st.dataframe(pd.DataFrame(trace_view["executors_overview"]), width="stretch", hide_index=True)

    if not trace_view["available"]:
        st.info(
            "No active claim execution trace in this session yet. Open **Run a Synthetic Claim** and execute a claim "
            "(for example `C-7781`) to inspect its DAG execution order, dependencies, timings, and audit events."
        )
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Traced Claim", trace_view.get("claim_id") or "N/A")
    c2.metric("Mode", trace_view.get("mode") or "N/A")
    c3.metric("Replan Events", trace_view.get("replan_count", 0))
    total_ms = trace_view.get("total_pipeline_ms")
    c4.metric("Total Pipeline Runtime", f"{float(total_ms):.2f} ms" if total_ms is not None else "Not recorded")

    st.subheader("Ordered DAG Step Trace")
    st.caption("Only durations actually recorded by the runtime engine are shown; missing per-task timers remain blank (`None`).")
    rows = trace_view.get("rows") or []
    if rows:
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

        st.markdown("**DAG Dependency Graph (from Executed Plan)**")
        edge_lines = []
        for r in rows:
            deps = r["depends_on"]
            edge_lines.append(f"- `{r['task_id']}` (**{r['executor']}**, `{r['status']}`) <- depends on: `{deps}`")
        st.markdown("\n".join(edge_lines))

    if trace_view.get("errors"):
        st.error("Execution Errors / Skips Recorded:\n" + "\n".join(f"- {e}" for e in trace_view["errors"]))

    c_rep, c_esc = st.columns(2)
    with c_rep:
        st.subheader("Replanning Events")
        if trace_view.get("replan_events"):
            st.json(trace_view["replan_events"])
        else:
            st.caption("No dynamic replanning triggered for this execution.")
    with c_esc:
        st.subheader("Escalation Events")
        if trace_view.get("escalation_events"):
            st.json(trace_view["escalation_events"])
        else:
            st.caption("No escalation events recorded.")

    with st.expander("Sanitized Audit Events"):
        st.json(trace_view.get("audit_events") or [])


def _render_financial_page() -> None:
    """Render Page 4: Deterministic C-7781 breakdown, active claim math, and 12% replan cost model."""
    st.title("Financial Analysis")
    c_si, c_days = st.columns(2)
    prior_utilized = c_si.number_input(
        "Simulate Previously Utilized Sum Insured on C-7781 (INR)",
        min_value=0.0,
        max_value=500000.0,
        value=0.0,
        step=25000.0,
    )
    operating_days = int(
        c_days.number_input(
            "Operating Days per Month (Cost Projection)",
            min_value=1,
            max_value=31,
            value=30,
            step=1,
        )
    )

    fin_view = build_financial_analysis_view(
        REPO_ROOT,
        assessment=st.session_state.get("last_assessment"),
        prior_utilized_sum_insured=float(prior_utilized),
        operating_days_per_month=operating_days,
    )

    ref = fin_view["c7781_reference"]
    st.subheader("C-7781 Deterministic Payout Calculation (via `financials.calculate_payout`)")
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Sum Insured", _fmt_inr(ref["sum_insured_inr"]))
    k2.metric("Remaining Sum Insured", _fmt_inr(ref["remaining_sum_insured_inr"]))
    k3.metric("Gross Billed Total", _fmt_inr(ref["gross_billed_inr"]))
    k4.metric("Proportionate + Excluded", _fmt_inr(ref["proportionate_deduction_inr"] + ref["excluded_expenses_total_inr"]))
    k5.metric("Final Provisional Payable", _fmt_inr(ref["final_provisional_payable_inr"]))

    c7781_steps = [
        {"Line Item": "Sum Insured / Previously Utilized", "Amount / Value": f"{_fmt_inr(ref['sum_insured_inr'])} / {_fmt_inr(ref['previously_utilized_sum_insured_inr'])}"},
        {"Line Item": "Remaining Sum Insured", "Amount / Value": _fmt_inr(ref["remaining_sum_insured_inr"])},
        {"Line Item": "Actual Room Rent (4 days @ ₹8,000/day)", "Amount / Value": _fmt_inr(ref["actual_room_rent_total_inr"])},
        {"Line Item": "Allowed Room Rent (4 days @ ₹5,000/day)", "Amount / Value": _fmt_inr(ref["allowed_room_rent_total_inr"])},
        {"Line Item": "Room Rent Excess Deduction", "Amount / Value": _fmt_inr(ref["room_rent_excess_deduction_inr"])},
        {"Line Item": "Proportionate Deduction (₹40k doctor × 37.5%)", "Amount / Value": _fmt_inr(ref["proportionate_deduction_inr"])},
        {"Line Item": "Non-Payable Consumables Excluded", "Amount / Value": _fmt_inr(ref["excluded_consumables_inr"])},
        {"Line Item": "Eligible Expenses Before Co-Pay", "Amount / Value": _fmt_inr(ref["eligible_expenses_inr"])},
        {"Line Item": f"Co-Payment ({ref['co_payment_pct']:.0f}%)", "Amount / Value": _fmt_inr(ref["co_pay_inr"])},
        {"Line Item": "Final Provisional Payable Amount", "Amount / Value": _fmt_inr(ref["final_provisional_payable_inr"])},
    ]
    st.dataframe(pd.DataFrame(c7781_steps), width="stretch", hide_index=True)

    active = fin_view.get("active_claim_financials")
    if active:
        st.subheader(f"Active Claim Financial Breakdown: {active['claim_id']}")
        a1, a2, a3, a4 = st.columns(4)
        a1.metric("Active Recommended Action", active.get("recommended_action") or "N/A")
        a2.metric("Active Sum Insured", _fmt_inr(active.get("sum_insured_inr")))
        a3.metric("Active Eligible Expenses", _fmt_inr(active.get("eligible_expenses_inr")))
        a4.metric("Active Provisional Payable", _fmt_inr(active.get("final_provisional_payable_inr")))
        if active.get("deduction_explanations"):
            st.write("Deductions:", active["deduction_explanations"])
        if active.get("validation_failures"):
            st.warning(f"Hold reasons: {active['validation_failures']}")

    st.subheader("Architecture Cost Model: ReAct vs Planner-Executor (with 12% Extra Replan Call)")
    ac = fin_view["assignment_cost_comparison"]
    rb = ac["react_baseline"]
    pe = ac["planner_executor"]
    sav = ac["savings"]

    st.info(
        "Cost Transparency Disclosure: Assignment rates (₹250 / ₹1,000 per 1M large tokens; ₹30 / ₹120 per 1M small tokens) "
        "are hypothetical project assumptions — NOT live provider API pricing. Planner-Executor explicitly accounts for "
        f"the 12% replanning overhead (`1.00 + 0.12 = {pe['expected_large_calls_per_claim']:.2f}` large calls/claim, "
        f"+{_fmt_inr(pe['expected_extra_replan_cost_per_claim_inr'])}/claim)."
    )

    c_m1, c_m2, c_m3, c_m4 = st.columns(4)
    c_m1.metric("ReAct Cost / Claim", _fmt_inr(rb["total_cost_per_claim_inr"]))
    c_m2.metric("Planner-Executor / Claim", _fmt_inr(pe["total_cost_per_claim_inr"]))
    c_m3.metric("Cost Reduction", f"{sav['percentage_savings']:.2f}%")
    c_m4.metric(f"Monthly Savings ({operating_days}d)", _fmt_inr(sav["monthly_savings_inr"]))

    cost_rows = [
        {
            "Architecture": "ReAct Baseline",
            "Large Calls/Claim": rb["expected_large_calls_per_claim"],
            "Small Calls/Claim": rb["expected_small_calls_per_claim"],
            "Cost/Claim (INR)": rb["total_cost_per_claim_inr"],
            "Daily Cost (1k claims, INR)": rb["daily_cost_inr"],
            "Monthly Cost (INR)": rb["monthly_cost_inr"],
            "Autonomous Rate": rb["autonomous_completion_rate"],
        },
        {
            "Architecture": "Planner-Executor (incl. 12% Replan)",
            "Large Calls/Claim": pe["expected_large_calls_per_claim"],
            "Small Calls/Claim": pe["expected_small_calls_per_claim"],
            "Cost/Claim (INR)": pe["total_cost_per_claim_inr"],
            "Daily Cost (1k claims, INR)": pe["daily_cost_inr"],
            "Monthly Cost (INR)": pe["monthly_cost_inr"],
            "Autonomous Rate": pe["autonomous_completion_rate"],
        },
    ]
    df_cost = pd.DataFrame(cost_rows)
    st.dataframe(df_cost, width="stretch", hide_index=True)
    st.bar_chart(df_cost.set_index("Architecture")[["Cost/Claim (INR)"]])

    measured = (fin_view.get("measured_phase3_tokens") or {}).get("tracks") or {}
    if measured:
        st.subheader("Measured Local Ollama (`qwen3:8b`) Token Telemetry (Actual API Spend = ₹0.00)")
        st.dataframe(
            pd.DataFrame([{"track": k, **v} for k, v in measured.items()]),
            width="stretch",
            hide_index=True,
        )


def main() -> None:
    """Configure Streamlit workbench and dispatch selected page cleanly."""
    st.set_page_config(
        page_title="Suraksha | Intelligent Claims Workbench",
        page_icon="🩺",
        layout="wide",
    )

    st.sidebar.title("Suraksha | Intelligent Claims Workbench")
    st.sidebar.caption("Planner-Executor Architecture Demo")
    page = st.sidebar.radio(
        "Navigation",
        [
            "Overview Dashboard",
            "Run a Synthetic Claim",
            "Execution Trace",
            "Financial Analysis",
        ],
    )
    st.sidebar.divider()
    st.sidebar.markdown(
        "**Governance & Privacy**\n"
        "- Synthetic claims only (zero real PHI)\n"
        "- Local execution (zero cloud LLM calls)\n"
        "- `PENDING_HUMAN_DECISION` always enforced"
    )

    overview = _cached_overview_metrics(str(REPO_ROOT))
    if page == "Overview Dashboard":
        _render_overview_page(overview)
    elif page == "Run a Synthetic Claim":
        _render_run_claim_page(_cached_claim_catalog(str(REPO_ROOT)))
    elif page == "Execution Trace":
        _render_trace_page()
    elif page == "Financial Analysis":
        _render_financial_page()


if __name__ == "__main__":
    main()
