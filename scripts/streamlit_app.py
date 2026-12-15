"""Suraksha | Intelligent Claims Workbench (Optional Streamlit Demonstration UI).

Thin presentation layer over the existing Suraksha Planner-Executor backend.
Uses curated synthetic claims only, authorizes Groq Stage-1 inference strictly
for synthetic demos in ``groq`` / ``hybrid`` modes (downstream rules & math remain
100% deterministic), enforces PENDING_HUMAN_DECISION authority, and contains
zero duplicated payout, policy, or planning business logic.
"""

from __future__ import annotations

import base64
import html
import importlib
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

# Auto-reload backend modules in leaf-first order only if disk mtimes advanced since import
_HOT_RELOAD_MODULES: tuple[tuple[str, Path], ...] = (
    ("suraksha_claim_processor.groq_service", SRC_DIR / "suraksha_claim_processor" / "groq_service.py"),
    ("suraksha_claim_processor.runner", SRC_DIR / "suraksha_claim_processor" / "runner.py"),
    ("suraksha_claim_processor.orchestrator", SRC_DIR / "suraksha_claim_processor" / "orchestrator.py"),
    ("suraksha_claim_processor.dashboard_data", SRC_DIR / "suraksha_claim_processor" / "dashboard_data.py"),
)
_CURRENT_MODULE_MTIMES: tuple[int, ...] = tuple(
    p.stat().st_mtime_ns if p.exists() else 0 for _, p in _HOT_RELOAD_MODULES
)
_cached_dd = sys.modules.get("suraksha_claim_processor.dashboard_data")
if _cached_dd is not None and getattr(_cached_dd, "_MODULE_LOADED_MTIME_NS", None) != _CURRENT_MODULE_MTIMES:
    for _mod_name, _ in _HOT_RELOAD_MODULES:
        _mod_obj = sys.modules.get(_mod_name)
        if _mod_obj is not None:
            importlib.reload(_mod_obj)

from suraksha_claim_processor.dashboard_data import (
    EXECUTION_MODES,
    GROQ_SELECTABLE_MODELS,
    build_claim_monitor_view,
    build_claim_timeline_svg,
    build_dag_svg,
    build_execution_trace_view,
    build_financial_analysis_view,
    build_provisional_claim_report_pdf,
    check_groq_service_readiness,
    check_local_orchestrator_readiness,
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


def _inject_theme_css(presentation_mode: bool) -> None:
    """Apply clean academic theme CSS with larger presentation KPIs when enabled."""
    metric_size = "2.0rem" if presentation_mode else "1.45rem"
    card_pad = "1.05rem" if presentation_mode else "0.75rem"
    st.markdown(
        f"""
        <style>
        .suraksha-stage-card {{
            border: 1px solid #CBD5E1;
            border-radius: 10px;
            padding: {card_pad};
            background: #FFFFFF;
            margin-bottom: 0.55rem;
        }}
        .suraksha-stage-card.ok {{ border-left: 5px solid #059669; background: #F0FDF4; }}
        .suraksha-stage-card.skip {{ border-left: 5px solid #D97706; background: #FFFBEB; }}
        .suraksha-stage-card.fail {{ border-left: 5px solid #DC2626; background: #FEF2F2; }}
        .suraksha-stage-title {{
            font-weight: 700;
            font-size: {"1.05rem" if presentation_mode else "0.95rem"};
            color: #0F172A;
            margin-bottom: 0.25rem;
        }}
        .suraksha-stage-meta {{
            font-size: 0.82rem;
            color: #475569;
            margin-bottom: 0.35rem;
        }}
        .suraksha-pill {{
            display: inline-block;
            padding: 2px 8px;
            border-radius: 999px;
            font-size: 0.74rem;
            font-weight: 700;
        }}
        .pill-ok {{ background: #DCFCE7; color: #166534; }}
        .pill-skip {{ background: #FEF3C7; color: #92400E; }}
        .pill-fail {{ background: #FEE2E2; color: #991B1B; }}
        .suraksha-demo-banner {{
            background: linear-gradient(90deg, #0F172A, #0F766E);
            color: #FFFFFF;
            padding: 0.75rem 1.05rem;
            border-radius: 10px;
            margin-bottom: 0.8rem;
            font-weight: 600;
        }}
        div[data-testid="stMetricValue"] {{
            font-size: {metric_size};
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_svg(svg_content: str, alt: str) -> None:
    """Render SVG reliably inside a responsive base64 image container."""
    if not svg_content:
        return
    b64 = base64.b64encode(svg_content.encode("utf-8")).decode("ascii")
    st.markdown(
        f'<img src="data:image/svg+xml;base64,{b64}" style="width:100%; height:auto; display:block;" alt="{html.escape(alt)}" />',
        unsafe_allow_html=True,
    )


def _status_class_and_pill(status: str) -> tuple[str, str]:
    st_low = (status or "").lower()
    if st_low == "success":
        return "ok", "pill-ok"
    if "skip" in st_low:
        return "skip", "pill-skip"
    return "fail", "pill-fail"


_OVERVIEW_STAMP_PATHS: tuple[str, ...] = (
    "src/suraksha_claim_processor/dashboard_data.py",
    "data/manifests/dataset_summary.json",
    "data/manifests/validation_report.json",
    "data/manifests/evaluation_report.json",
    "data/synthetic/expanded/manifests/expanded_dataset_summary.json",
    "data/synthetic/expanded/reports/executor_evaluation.json",
    "data/synthetic/expanded/reports/planner_replanning_evaluation.json",
    "reports/groq_extraction_eval_299/summary_metrics.json",
    "reports/groq_extraction_eval_299/validation_299_results.json",
    "reports/glm_ocr/ocr_metrics.json",
    "reports/phase3_semantic_evaluation/comparison_metrics.json",
    "reports/phase3_semantic_evaluation/track_c_counterfactual_metrics.json",
    "data/real/manifests/real_dataset_manifest.json",
    "data/real_indian/manifests/real_indian_dataset_manifest.json",
)


def _overview_cache_stamp(repo_root: Path) -> tuple[int, ...]:
    """Return mtime fingerprint so @st.cache_data invalidates automatically on code or manifest updates."""
    return tuple((repo_root / rel).stat().st_mtime_ns if (repo_root / rel).exists() else 0 for rel in _OVERVIEW_STAMP_PATHS)


@st.cache_data(show_spinner=False)
def _cached_overview_metrics(repo_root_str: str, cache_stamp: tuple[int, ...]) -> dict[str, Any]:
    """Cache read-only manifest and evaluation summaries keyed by artifact mtimes; never claim runs."""
    _ = cache_stamp
    return load_overview_metrics(Path(repo_root_str))


@st.cache_data(show_spinner=False)
def _cached_claim_catalog(repo_root_str: str) -> list[dict[str, Any]]:
    """Cache read-only discovery of available local synthetic claims."""
    return list_available_synthetic_claims(Path(repo_root_str))


def _render_overview_page(overview: dict[str, Any], *, presentation_mode: bool = False) -> None:
    """Render Page 1: Validated Expanded (2,500), Primary (250), Groq (299), OCR (189), Phase 3 (56), and Reference Inventories."""
    st.title("Overview Dashboard")
    st.info(
        "**Synthetic Benchmark & Prototype Disclosure:** All adjudicated claim workflows (`2,500` expanded synthetic claims, "
        "`250` preserved primary claims, `C-7781`, `56` Phase 3 cases) use synthetic Indian-style scenarios — this academic prototype "
        "does **not** possess real Indian cashless 5-PDF packets and does **not** represent real-world clinical claim performance. "
        "`data/real/` (`1,000` US CMS Medicare rows) and `data/real_indian/` (`17` regulatory/FHIR/Ombudsman refs) are non-synthetic auxiliary datasets."
    )

    for warn in overview.get("warnings") or []:
        st.warning(f"Artifact notice: {warn}")

    ds = overview.get("dataset") or {}
    ev = overview.get("evaluation") or {}
    eds = overview.get("expanded_dataset") or {}
    eev = overview.get("expanded_evaluation") or {}
    eov = eev.get("overall") or {}
    ex250 = eev.get("existing_250") or {}
    g299 = overview.get("groq_validation_299") or {}
    refs = overview.get("reference_datasets") or {}

    # ------------------------------------------------------------------
    # 1. Expanded 2,500-Claim Synthetic Dataset & Integrity Overview
    # ------------------------------------------------------------------
    st.subheader("1. Expanded Synthetic Dataset Inventory (2,500 Claims)")
    st.caption(
        f"Source: `{eds.get('source_file') or 'expanded_dataset_summary.json'}` | "
        f"Generated (UTC): `{eds.get('generated_at_utc') or 'N/A'}` | Origin: `100% SYNTHETIC` (preserves `250` primary + `C-7781`)."
    )
    ek1, ek2, ek3, ek4, ek5 = st.columns(5)
    ek1.metric(
        "Expanded Synthetic Claims",
        f"{eds['total_unique_claims']:,}" if eds.get("total_unique_claims") is not None else "Unavailable",
        help="250 preserved primary claims (CLM-0001..0250) + 2,250 expanded synthetic claims (CLM-0251..2500).",
    )
    ek2.metric(
        "Total Synthetic PDFs",
        f"{eds['total_synthetic_pdfs']:,}" if eds.get("total_synthetic_pdfs") is not None else "Unavailable",
        help="1,250 preserved primary PDFs + 11,135 canonical new PDFs + 3,600 supplemental extras/ PDFs.",
    )
    ek3.metric(
        "Adjudication Scenarios",
        eds.get("scenario_count") if eds.get("scenario_count") is not None else "Unavailable",
        help="Combined distinct scenarios across 2,500 synthetic claims (40 new + legacy complete_valid).",
    )
    val_ok = ds.get("validation_passed")
    err_sum = sum(int(ds.get(k) or 0) for k in ("schema_errors", "file_errors", "financial_reconciliation_errors"))
    ek4.metric(
        "Primary Integrity Check",
        f"PASSED ({err_sum} err)" if val_ok else ("FAILED" if val_ok is False else "Unavailable"),
        help="Legacy primary validator (data/manifests/validation_report.json): 250 claims, 1,250 PDFs, C-7781 valid.",
    )
    ek5.metric("C-7781 Case Study", "Valid" if ds.get("case_study_c7781_valid") else "Unavailable")

    col_sp, col_rm = st.columns(2)
    with col_sp:
        st.markdown("**Expanded 2,500-Claim Leakage-Free Splits (`70% / 15% / 15%`)**")
        exp_splits = eds.get("splits") or []
        if exp_splits:
            df_exp_splits = pd.DataFrame(exp_splits)
            st.bar_chart(df_exp_splits.set_index("split")[["claims"]])
            if not presentation_mode:
                st.dataframe(df_exp_splits, width="stretch", hide_index=True)
        else:
            st.info("Expanded 2,500 split manifest unavailable.")

    with col_rm:
        st.markdown("**Canonical Render Modes (`2,500` Claims: `12,385` Canonical PDFs)**")
        exp_modes = eds.get("render_modes") or []
        if exp_modes:
            df_exp_modes = pd.DataFrame(exp_modes).set_index("render_mode")
            st.bar_chart(df_exp_modes[["combined_canonical"]])
            if not presentation_mode:
                st.dataframe(df_exp_modes.reset_index(), width="stretch", hide_index=True)
        else:
            st.info("Render mode breakdown unavailable.")

    # ------------------------------------------------------------------
    # 2. Expanded 2,500-Claim Post-Fix 5-Executor Pipeline Evaluation
    # ------------------------------------------------------------------
    st.subheader("2. Full Pipeline Benchmark (`2,500` Claims, Post-Fix Deterministic Evaluation)")
    st.caption(
        f"Source: `{eev.get('source_file') or 'executor_evaluation.json'}` | "
        f"Evaluated (UTC): `{eev.get('generated_at_utc') or 'N/A'}` | "
        "Scope: All `2,500` synthetic claims via `ClaimPipelineRunner` + Tesseract OCR (`0` cloud LLM calls) vs independent `Decimal` oracle."
    )
    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Policy Accuracy (n=2,500)", _fmt_pct(eov.get("policy_accuracy")))
    m2.metric(
        "Fraud 3-Class Macro-F1",
        f"{float(eov['fraud_macro_f1']):.4f}" if eov.get("fraud_macro_f1") is not None else "Unavailable",
        help="Deterministic heuristic score across {low, medium, high}; NOT calibrated ML probability.",
    )
    m3.metric(
        "Fraud Binary F1 (M+H)",
        f"{float(eov['fraud_binary_f1']):.4f}" if eov.get("fraud_binary_f1") is not None else "Unavailable",
        help="Non-low (medium + high) binary F1 on n=2,500 synthetic claims.",
    )
    m4.metric("Exact Payout Match (±₹1)", _fmt_pct(eov.get("payout_exact_match_accuracy")))
    m5.metric("Payout MAE (INR)", _fmt_inr(eov.get("payout_mae_inr")))
    m6.metric("End-to-End Outcome Acc.", _fmt_pct(eov.get("end_to_end_outcome_accuracy")))

    p250_k1, p250_k2, p250_k3, p250_k4 = st.columns(4)
    p250_k1.metric(
        "Original 250 Outcome & Payout (n=250)",
        _fmt_pct(ex250.get("end_to_end_outcome_accuracy")),
        help="Post-fix full-corpus score on all 250 preserved primary claims (CLM-0001..0250) incl. train split.",
    )
    p250_k2.metric(
        "Legacy Primary Val+Test Baseline (n=75)",
        _fmt_pct(ev.get("end_to_end_outcome_accuracy")),
        help="Historical validation+test subset (37 val + 38 test) from data/manifests/evaluation_report.json.",
    )
    replan_sum = eev.get("replanning_summary") or {}
    dag_ok = replan_sum.get("valid_dag_2500_passed")
    dag_tot = replan_sum.get("valid_dag_2500_total")
    p250_k3.metric("Valid Planner DAGs", f"{dag_ok:,}/{dag_tot:,}" if dag_ok and dag_tot else "Unavailable")
    p250_k4.metric(
        "Operational Replanning Suite",
        f"{replan_sum.get('operational_tests_passed')}/{replan_sum.get('operational_tests_total')} Passed"
        if replan_sum.get("operational_tests_total") is not None
        else "Unavailable",
    )

    c_coh, c_spl = st.columns(2)
    with c_coh:
        st.markdown("**Cohort Partitions (`overall_2500` vs Subsets)**")
        cohorts = eev.get("cohorts") or []
        if cohorts:
            df_coh = pd.DataFrame(cohorts)
            st.dataframe(
                df_coh[
                    [
                        "cohort",
                        "claims_total",
                        "policy_accuracy",
                        "fraud_macro_f1",
                        "fraud_binary_f1",
                        "payout_exact_match_accuracy",
                        "payout_mae_inr",
                        "end_to_end_outcome_accuracy",
                    ]
                ],
                width="stretch",
                hide_index=True,
            )
            st.bar_chart(df_coh.set_index("cohort")[["payout_exact_match_accuracy", "end_to_end_outcome_accuracy"]])
        else:
            st.info("Expanded cohort evaluation unavailable.")

    with c_spl:
        st.markdown("**Leakage-Free Split Performance (`development / validation / held_out_test`)**")
        eval_splits = eev.get("splits") or []
        if eval_splits:
            df_ev_spl = pd.DataFrame(eval_splits)
            st.dataframe(
                df_ev_spl[
                    [
                        "cohort",
                        "claims_total",
                        "policy_accuracy",
                        "fraud_macro_f1",
                        "fraud_binary_f1",
                        "payout_exact_match_accuracy",
                        "payout_mae_inr",
                        "end_to_end_outcome_accuracy",
                    ]
                ],
                width="stretch",
                hide_index=True,
            )
            st.bar_chart(df_ev_spl.set_index("cohort")[["policy_accuracy", "payout_exact_match_accuracy", "end_to_end_outcome_accuracy"]])
        else:
            st.info("Split evaluation breakdown unavailable.")

    if not presentation_mode:
        st.warning(
            "**Honest Remaining Pipeline Mismatches (`132 / 2,500 = 5.28%`):** "
            "(1) `disease_sublimit_capped` (`36/40` outcome label mismatches despite `100.0%` exact payout — eligible bill `< sublimit` yields `APPROVED` vs GT `APPROVED_WITH_DEDUCTIONS`); "
            "(2) `operational_failure_simulation` (`29/45` uninjected mismatches; `9/9` pass under injected faults in `planner_replanning_evaluation.json`); "
            "(3) `duplicate_claim_attempt` (`24/45`: `21` initial claims have no prior stay yet + `3` unpaired repeat claims); "
            "(4) `~43` multi-page / degraded scan OCR variance claims (`multi_diagnosis_multi_procedure` `88.75%`, `complete_valid_long_stay` `90.00%`)."
        )
        with st.expander("Legacy Primary 250 Dataset & Scenario Distributions (Expanded 41 Scenarios)"):
            legacy_split_str = ", ".join(f"{r['split']}={r['claims']}" for r in (ds.get("splits") or []))
            st.caption(
                f"Preserved Primary Dataset (`{ds.get('source_file')}`, generated `{ds.get('generated_at_utc') or 'N/A'}`): "
                f"{ds.get('primary_claims_total')} claims ({legacy_split_str}), "
                f"{ds.get('primary_documents_total')} PDFs, {ds.get('scenario_count')} scenarios | "
                f"Legacy `val+test` snapshot (`{ev.get('claims_evaluated')}` claims): E2E `{_fmt_pct(ev.get('end_to_end_outcome_accuracy'))}`, MAE `{_fmt_inr(ev.get('payout_mae_inr'))}`."
            )
            c_s, c_o = st.columns(2)
            sc_map = eds.get("scenario_counts") or ds.get("scenario_counts") or {}
            oc_map = eds.get("expected_outcomes") or ds.get("expected_outcomes") or {}
            if sc_map:
                c_s.dataframe(
                    pd.DataFrame([{"scenario (combined 2,500)": k, "claims": v} for k, v in sc_map.items()]),
                    width="stretch",
                    hide_index=True,
                )
            if oc_map:
                c_o.dataframe(
                    pd.DataFrame([{"expected_outcome (2,500)": k, "claims": v} for k, v in oc_map.items()]),
                    width="stretch",
                    hide_index=True,
                )
            weak_sc = eev.get("weak_scenarios") or []
            if weak_sc:
                st.markdown("**Scenarios Below `100.0%` Outcome or Payout Match (`executor_evaluation.json`)**")
                st.dataframe(pd.DataFrame(weak_sc), width="stretch", hide_index=True)

    # ------------------------------------------------------------------
    # 3. Groq openai/gpt-oss-120b 299-Claim Validation Extraction Benchmark
    # ------------------------------------------------------------------
    st.subheader("3. Separate Document-Extraction Benchmark: Groq `openai/gpt-oss-120b` vs Deterministic Tesseract (`299` Validation Claims)")
    st.info(
        f"**Strict Separation Notice:** Cohort = `299` scanned & multi-page claims from **`{g299.get('split') or 'validation'}`** split ONLY "
        f"(`held_out_test` `375` claims untouched: `{g299.get('held_out_test_claims_evaluated', 0)}` evaluated). "
        "Frozen inference benchmark (NOT training/fine-tuning; NOT merged with GLM-OCR; NOT integrated as default pipeline extractor). "
        f"Source: `{g299.get('source_file') or 'Unavailable'}` | Evaluated (UTC): `{g299.get('generated_at_utc') or 'N/A'}`."
    )
    g_det = g299.get("deterministic_baseline") or {}
    g_llm = g299.get("groq_120b") or {}
    if g299.get("available") and g_llm:
        gm1, gm2, gm3, gm4, gm5 = st.columns(5)
        gm1.metric("Readable 14-Fld (n=236)", f"{_fmt_pct(g_llm.get('overall_14_field_accuracy'))}", delta=f"Det: {_fmt_pct(g_det.get('overall_14_field_accuracy'))}")
        gm2.metric("Whole-Claim Exact (n=236)", f"{_fmt_pct(g_llm.get('readable_claim_14_field_exact_match'))}", delta=f"Det: {_fmt_pct(g_det.get('readable_claim_14_field_exact_match'))}")
        gm3.metric("Obscured Null Pres. (59)", f"{_fmt_pct(g_llm.get('null_preservation_rate'))}", delta=f"Det: {_fmt_pct(g_det.get('null_preservation_rate'))}")
        gm4.metric("Inconsistency Acc. (299)", f"{_fmt_pct(g_llm.get('inconsistency_detection_accuracy'))}", delta=f"Det: {_fmt_pct(g_det.get('inconsistency_detection_accuracy'))}")
        gm5.metric(
            "Mean / p95 Latency (ms)",
            f"{float(g_llm.get('mean_latency_ms') or 0):.1f} / {float(g_llm.get('p95_latency_ms') or 0):.1f}",
            help=f"Tokens: {g_llm.get('total_tokens'):,} ({g_llm.get('prompt_tokens_total'):,} in + {g_llm.get('completion_tokens_total'):,} out) | Est. cost: ${float(g_llm.get('estimated_cost_usd') or 0):.6f}",
        )
        comp_rows = g299.get("comparison_rows") or []
        if comp_rows:
            df_g299 = pd.DataFrame(comp_rows)
            st.dataframe(df_g299, width="stretch", hide_index=True)
            st.bar_chart(
                df_g299.set_index("Metric")[["Deterministic Tesseract (299)", "Groq openai/gpt-oss-120b (299 Val)"]]
            )
    else:
        st.warning("Groq 299-claim validation benchmark summary unavailable.")

    # ------------------------------------------------------------------
    # 4. OCR Backend Benchmark (189 Scanned Pages)
    # ------------------------------------------------------------------
    st.subheader("4. Local OCR Backend Benchmark (Tesseract `5.5.4` vs `GLM-OCR` — `189` Scanned Pages)")
    st.caption(
        "Source: `reports/glm_ocr/ocr_metrics.json` | Separate scanned-page OCR evaluation (`187` readable CER/WER + `2` obscured scans); "
        "do NOT conflate with Groq LLM JSON extraction."
    )
    ocr_rows = overview.get("ocr_comparison") or []
    if ocr_rows:
        df_ocr = pd.DataFrame(ocr_rows)
        st.dataframe(df_ocr, width="stretch", hide_index=True)
        st.bar_chart(df_ocr.set_index("engine")[["financial_field_accuracy", "key_token_recall"]])
    else:
        st.info("OCR benchmark comparison artifact unavailable.")

    # ------------------------------------------------------------------
    # 5. Phase 3 Semantic Evaluation (56 Adversarial Cases)
    # ------------------------------------------------------------------
    st.subheader("5. Phase 3 Semantic Evaluation (`56` Cases — Tracks A, B, B-full, Counterfactual Track C)")
    st.info(
        "Scope disclosure: Evaluates `56` historical synthetic cases (`16` PDF-backed + `40` independent structured cases), distinct from the `2,500`-claim benchmark. "
        "**Counterfactual Track C replays Track B checkpoints offline against the exact same `phase3_oracle.py` used to build ground truth — it does NOT demonstrate real-world generalization.**"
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

    # ------------------------------------------------------------------
    # 6. Auxiliary Real / Reference Dataset Boundaries
    # ------------------------------------------------------------------
    st.subheader("6. Non-Synthetic Auxiliary & Reference Inventories (Strictly Separated)")
    cms = refs.get("us_cms") or {}
    ind = refs.get("indian_reference") or {}
    ref_rows = [
        {
            "Dataset": "US CMS 2008 BSA Inpatient PUF (`data/real/`)",
            "Records": f"{cms['total_verified_real_claims']:,} structured claims"
            if cms.get("available") and cms.get("total_verified_real_claims") is not None
            else "Unavailable",
            "PDFs": "0 PDFs",
            "Origin": "REAL_DEIDENTIFIED (US Medicare structured rows)",
            "Evaluated for Indian Cashless 5-PDF Pipeline?": "No (NOT EVALUABLE — 0 PDFs / 0 Indian policy rules)",
            "Source Manifest": str(cms.get("source_file") or "N/A"),
        },
        {
            "Dataset": "Indian Regulatory / FHIR / Ombudsman Audit (`data/real_indian/`)",
            "Records": f"{ind.get('official_reference_artifacts')} artifacts ({ind.get('ombudsman_cases_audited')} Ombudsman narratives audited)"
            if ind.get("available")
            else "Unavailable",
            "PDFs": f"{ind.get('genuine_cashless_packets', 0)} cashless 5-PDF packets",
            "Origin": "PUBLIC_STATUTORY_AND_SCHEMA_REFERENCE",
            "Evaluated for Indian Cashless 5-PDF Pipeline?": "Reference/schema compatibility audit ONLY (0 itemized claim packets)",
            "Source Manifest": str(ind.get("source_file") or "N/A"),
        },
    ]
    st.dataframe(pd.DataFrame(ref_rows), width="stretch", hide_index=True)


def _render_stage_timeline_cards(stages: list[dict[str, Any]], *, presentation_mode: bool) -> None:
    """Render visually organized 5-stage executor cards showing genuine outputs and evidence."""
    for idx in range(0, len(stages), 5 if presentation_mode else 3):
        chunk = stages[idx : idx + (5 if presentation_mode else 3)]
        cols = st.columns(len(chunk))
        for col, st_item in zip(cols, chunk):
            card_cls, pill_cls = _status_class_and_pill(st_item["status"])
            deps_esc = html.escape(str(st_item["depends_on_label"]))
            title_esc = html.escape(str(st_item["stage_label"]))
            status_esc = html.escape(str(st_item["status"]).upper())
            timing_esc = html.escape(str(st_item["timing_label"]))
            headline_esc = html.escape(str(st_item["headline"]))
            findings_html = "".join(
                f"<div style='font-size:0.83rem;color:#1E293B;margin-top:2px;'>• {html.escape(str(f))}</div>"
                for f in (st_item["findings"][:3] if presentation_mode else st_item["findings"])
            )
            with col:
                st.markdown(
                    f"""
                    <div class="suraksha-stage-card {card_cls}">
                        <div class="suraksha-stage-title">{title_esc}</div>
                        <div class="suraksha-stage-meta">
                            <span class="suraksha-pill {pill_cls}">{status_esc}</span>
                            &nbsp;|&nbsp; <code>{html.escape(str(st_item['task_id']))}</code>
                            <br/>Deps: <code>{deps_esc}</code> | Time: {timing_esc}
                        </div>
                        <div style="font-weight:600;font-size:0.88rem;color:#0F172A;margin-bottom:4px;">{headline_esc}</div>
                        {findings_html}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                if not presentation_mode and st_item.get("evidence"):
                    with st.expander(f"Evidence: {st_item['task_id']}"):
                        st.json(st_item["evidence"])


def _render_run_claim_page(claims_catalog: list[dict[str, Any]], *, presentation_mode: bool = False) -> None:
    """Render Page 2: Claim Processing Monitor (planning through human review)."""
    if presentation_mode:
        st.markdown(
            '<div class="suraksha-demo-banner">SURAKSHA LIVE PROJECT DEMONSTRATION — CLAIM PROCESSING MONITOR (LOCAL SYNTHETIC DEMO)</div>',
            unsafe_allow_html=True,
        )
    st.title("Claim Processing Monitor")

    if not presentation_mode:
        st.info(
            "Privacy & Safety Guard: Curated synthetic claim packages only (`C-7781` + `250` primary synthetic packages under "
            "`data/case_studies` and `data/generated`; zero arbitrary uploads, real PHI, host paths, or unredacted credentials). "
            "Groq (`groq`/`hybrid`) runs inference ONLY on Stage 1 extraction — downstream checks stay 100% deterministic, "
            "and every run enforces `workflow_status = PENDING_HUMAN_DECISION` and `final_decision = None`."
        )

    if not claims_catalog:
        st.error("No synthetic claims found under `data/case_studies` or `data/generated`.")
        return

    filter_mode = st.radio(
        "Claim Catalog Scope",
        ["Featured Demo Scenarios", "All Available Synthetic Claims"],
        index=0,
        horizontal=True,
    )
    if filter_mode == "Featured Demo Scenarios":
        filtered = [c for c in claims_catalog if c.get("featured")] or claims_catalog[:10]
        filtered = sorted(filtered, key=lambda c: int(c.get("featured_rank", 999)))
    else:
        filtered = claims_catalog

    labels: list[str] = []
    id_by_label: dict[str, str] = {}
    for row in filtered:
        exp_pay = row.get("expected_payout")
        pay_str = _fmt_inr(exp_pay) if exp_pay is not None else "N/A"
        star = "★ " if row["claim_id"] == "C-7781" else ""
        label = (
            f"{star}{row['claim_id']} | {row['split']} | {row['scenario']} "
            f"| Docs: {row['document_count']} | Synth Ref: {row['expected_outcome']} ({pay_str})"
        )
        labels.append(label)
        id_by_label[label] = row["claim_id"]

    c_sel, c_mode, c_model, c_ocr = st.columns([2.2, 1.4, 1.2, 0.85])
    selected_label = c_sel.selectbox("Select Synthetic Claim Package (C-7781 Featured)", labels, index=0)
    selected_claim_id = id_by_label[selected_label]

    mode_options = {
        "Deterministic Baseline (Local, 0 LLM)": "deterministic",
        "Groq Live LLM Mode (No Fallback)": "groq",
        "Hybrid Mode (Groq + Recorded Fallback)": "hybrid",
        "Orchestrated Local Ollama (qwen3:8b)": "orchestrated_local",
    }
    mode_label_sel = c_mode.selectbox(
        "Execution Engine Mode",
        list(mode_options.keys()),
        index=0,
        help=(
            "deterministic runs local ClaimPipelineRunner (0 LLM calls). groq requires live Groq API extraction "
            "with no silent fallback. hybrid validates Groq extraction deterministically with explicit fallback."
        ),
    )
    selected_exec_mode = mode_options[mode_label_sel]

    if selected_exec_mode in ("groq", "hybrid"):
        model_opts = [f"groq | {m}" for m in GROQ_SELECTABLE_MODELS]
        model_choice = c_model.selectbox("Provider / Model", model_opts, index=0)
        selected_groq_model = model_choice.split("|", 1)[1].strip()
    elif selected_exec_mode == "orchestrated_local":
        c_model.selectbox("Provider / Model", ["ollama | qwen3:8b (local)"], index=0, disabled=True)
        selected_groq_model = GROQ_SELECTABLE_MODELS[0]
    else:
        c_model.selectbox("Provider / Model", ["none | deterministic rules only"], index=0, disabled=True)
        selected_groq_model = GROQ_SELECTABLE_MODELS[0]

    ocr_backend = c_ocr.selectbox("OCR Backend", ["tesseract", "auto"], index=0)

    if selected_exec_mode in ("groq", "hybrid") and not presentation_mode:
        g_ready = check_groq_service_readiness(model=selected_groq_model)
        if g_ready["ready"]:
            st.success(
                f"Groq Keychain service ready for `{selected_groq_model}` "
                f"({g_ready['enabled_credential_count']} enabled credential(s); aliases, keys & org IDs redacted)."
            )
        else:
            st.warning("Groq Keychain preflight: " + "; ".join(g_ready["reasons"]))
    elif selected_exec_mode == "orchestrated_local" and not presentation_mode:
        readiness = check_local_orchestrator_readiness()
        if readiness["ready"]:
            st.success(f"Local Ollama (`{readiness['configured_model']}`) and memory safeguards ready.")
        else:
            st.warning("Local Ollama preflight check: " + "; ".join(readiness["reasons"]))

    # IMPORTANT: Keep "Run Claim" as the FIRST st.button on this page so AppTest / automation target stays deterministic.
    if st.button("Run Claim", type="primary"):
        with st.status(
            f"Executing Suraksha `{selected_exec_mode}` pipeline on `{selected_claim_id}`...",
            expanded=not presentation_mode,
        ) as status_box:
            def _live_step_callback(evt: dict[str, Any]) -> None:
                ename = evt.get("event")
                tid = evt.get("task_id") or ""
                ex = evt.get("executor") or ""
                if ename == "privacy_evaluated":
                    status_box.write(f"• **Privacy Gate**: allowed=`{evt.get('allowed')}` (`{evt.get('reason')}`)")
                elif ename == "ocr_ingestion_completed":
                    status_box.write(f"✓ **OCR Ingestion**: {evt.get('document_count')} files (`{evt.get('duration_ms')} ms`)")
                elif ename == "planner_started":
                    status_box.write(f"• **Planner**: Generating 5-task ExecutionPlan DAG (`{evt.get('mode')}`)...")
                elif ename == "planner_completed":
                    dur = f" ({evt.get('duration_ms')} ms)" if evt.get("duration_ms") is not None else ""
                    status_box.write(f"✓ **Planner**: Validated 5-task acyclic DAG{dur}")
                elif ename == "task_started":
                    status_box.write(f"• Running **{tid}** (`{ex}`)...")
                elif ename == "groq_api_completed":
                    tm = evt.get("telemetry") or {}
                    tok_str = f"{tm.get('total_tokens')} tok" if tm.get("total_tokens") is not None else "N/A tok"
                    lat_str = f"{tm.get('latency_ms')} ms" if tm.get("latency_ms") is not None else "N/A ms"
                    if evt.get("ok"):
                        status_box.write(f"✓ **Live Groq API** (`{evt.get('model')}`): OK ({lat_str}, {tok_str}, schema_valid=`{tm.get('schema_valid')}`)")
                    else:
                        status_box.write(f"✕ **Live Groq API** (`{evt.get('model')}`): FAILED (`{tm.get('error_category')}` — {tm.get('error_message')})")
                elif ename == "fallback_activated":
                    status_box.write(f"⚠ **Hybrid Fallback Activated**: {evt.get('reason')}")
                elif ename == "parallel_stage5_started":
                    status_box.write("• Running **Parallel Stage 5** (`TASK-002`, `TASK-003`, `TASK-004`) via `ThreadPoolExecutor(3)`...")
                elif ename == "parallel_stage5_completed":
                    tm = evt.get("timings_ms") or {}
                    status_box.write(f"✓ **Parallel Stage 5** finished: {tm}")
                elif ename == "task_completed":
                    dur = f" (`{evt.get('duration_ms')} ms`)" if evt.get("duration_ms") is not None else ""
                    status_box.write(f"✓ Completed **{tid}** (`{ex}`) -> `{evt.get('status')}`{dur}")
                elif ename == "task_skipped":
                    status_box.write(f"⊘ Skipped **{tid}** (`{ex}`): `{evt.get('reason')}`")

            result = run_synthetic_claim_pipeline(
                selected_claim_id,
                repo_root=REPO_ROOT,
                ocr_backend=ocr_backend,
                execution_mode=selected_exec_mode,
                groq_model=selected_groq_model,
                progress_callback=_live_step_callback,
            )
            st.session_state["last_assessment"] = result
            if result.get("ok"):
                status_box.update(
                    label=f"Completed {selected_claim_id} -> {result.get('recommended_action')} ({_fmt_inr(result.get('provisional_payout'))})",
                    state="complete",
                )
            else:
                status_box.update(label=f"Execution stopped: {result.get('error')}", state="error")

    assessment = st.session_state.get("last_assessment")
    if not assessment:
        st.caption(
            "Select a synthetic claim (e.g., **C-7781** featured above) and click **Run Claim** "
            "to demonstrate the end-to-end Planner-Executor pipeline."
        )
        return

    monitor = build_claim_monitor_view(assessment)
    if not monitor.get("available"):
        st.error(f"Failed executing claim `{assessment.get('claim_id')}`: {monitor.get('error')}")
        return

    # Top Human Decision Authority Banner (never bypassed)
    st.warning(
        f"Mandatory Human Authority Gate — Workflow Status: `{monitor.get('workflow_status')}` | "
        f"`final_decision`: `{monitor.get('final_decision')}` | "
        f"`approved_payout`: `{monitor.get('approved_payout')}` | "
        f"Mode: `{monitor.get('execution_mode_label')}`."
    )

    # Hero KPIs
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Claim ID", monitor.get("claim_id") or "N/A")
    m2.metric("Recommended Action", monitor.get("recommended_action") or "N/A")
    m3.metric("Provisional Payout", _fmt_inr(monitor.get("provisional_payout")))
    m4.metric(
        "Mean OCR Confidence",
        f"{monitor['mean_ocr_confidence']:.3f}" if monitor.get("mean_ocr_confidence") is not None else "N/A",
    )
    total_ms = monitor.get("total_pipeline_ms")
    m5.metric("Pipeline Runtime", f"{float(total_ms):.1f} ms" if total_ms is not None else "Not recorded")

    # Downloadable PDF + Ground Truth Reference bar
    c_gt, c_dl = st.columns([2.2, 1.0])
    with c_gt:
        gt_ref = monitor.get("ground_truth_reference")
        if gt_ref:
            st.caption(
                f"Synthetic Ground-Truth Reference (`{monitor.get('claim_id')}`, scenario `{gt_ref.get('scenario')}`): "
                f"Expected Outcome = `{gt_ref.get('expected_outcome')}`, Expected Payout = `{_fmt_inr(gt_ref.get('expected_payout'))}`"
            )
    with c_dl:
        pdf_bytes = build_provisional_claim_report_pdf(assessment)
        st.download_button(
            label="Download Provisional PDF Report",
            data=pdf_bytes,
            file_name=f"suraksha_{monitor['claim_id']}_provisional_assessment.pdf",
            mime="application/pdf",
            width="stretch",
        )

    # 1. Planner Stage & Visual Processing Timeline SVGs
    st.subheader("1. Planner 5-Task DAG & Processing Timeline")
    _render_svg(build_claim_timeline_svg(monitor), "Suraksha Claim Processing Timeline")
    col_dag_svg, col_dag_tbl = st.columns([1.25, 1.0])
    with col_dag_svg:
        _render_svg(build_dag_svg(monitor), "Suraksha Planner 5-Task DAG")
    with col_dag_tbl:
        plan_info = monitor["planner"]
        st.caption(plan_info["synchronization_note"])
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Task": t["task_id"],
                        "Executor": t["executor"],
                        "Depends On": t["depends_on"],
                        "Status": t["status"],
                        "Duration (ms)": t["task_duration_ms"],
                    }
                    for t in plan_info["tasks"]
                ]
            ),
            width="stretch",
            hide_index=True,
        )

    # 2. Five-Stage Executor Findings Cards
    st.subheader("2. Executor Pipeline Stages, Status, Findings & Evidence")
    _render_stage_timeline_cards(monitor["pipeline_stages"], presentation_mode=presentation_mode)

    # 3. Document Inventory & OCR Telemetry + Extracted Fields
    st.subheader("3. Document Inventory & Extraction Telemetry (`TASK-001`)")
    inv = monitor["documents_inventory"]
    d_cols = st.columns([1.8, 1.0])
    with d_cols[0]:
        if inv["documents"]:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Filename": d["filename"],
                            "Classified Type": d["classified_type"],
                            "Cls Conf.": d["classification_confidence"],
                            "Mode": d["detected_mode"],
                            "OCR Backend": d["ocr_backend"],
                            "OCR Conf.": d["ocr_confidence"],
                            "OCR Time (ms)": d["ocr_latency_ms"],
                            "Deskew (deg)": d["deskew_angle_deg"],
                        }
                        for d in inv["documents"]
                    ]
                ),
                width="stretch",
                hide_index=True,
            )
        else:
            st.info("No documents ingested for this claim.")
    with d_cols[1]:
        summary = inv["extracted_claim_summary"]
        st.markdown("**Extracted Structured Claim Summary**")
        st.write(f"- **Hospital:** `{summary.get('hospital_name') or 'N/A'}`")
        st.write(f"- **Patient ID:** `{summary.get('patient_id_redacted') or 'N/A'}`")
        st.write(f"- **Stay:** `{summary.get('stay_days') or 'N/A'}` days (`{summary.get('admission_date')}` to `{summary.get('discharge_date')}`)")
        st.write(f"- **Missing Docs:** `{inv['missing_documents'] or []}` | **Duplicates:** `{inv['duplicate_documents'] or []}`")
        st.write(f"- **Unreadable Amounts:** `{summary.get('unreadable_amounts')}` | **Consistency Issues:** `{len(inv['consistency_issues'])}`")
        if inv["consistency_issues"]:
            with st.expander(f"View {len(inv['consistency_issues'])} Consistency Issue(s)"):
                st.json(inv["consistency_issues"])

    gs = monitor.get("groq_summary") or {}
    st.subheader("3b. Groq LLM Telemetry & Field Provenance (OCR vs Groq vs Validated)")
    if gs.get("enabled_in_mode"):
        if gs.get("fallback_used"):
            st.warning(f"Explicit Hybrid Fallback Activated: {gs.get('fallback_reason')}")
        elif gs.get("llm_stage_status") == "failed":
            st.error(
                f"Groq LLM Extraction Stage Failed (No Silent Fallback): [{gs.get('error_category')}] {gs.get('error_message')}"
            )
        elif gs.get("api_called"):
            st.success(
                f"Live Groq API Request Succeeded (`{gs.get('model')}`): JSON Schema validated & grounded deterministically."
            )

        g1, g2, g3, g4, g5 = st.columns(5)
        g1.metric("Provider / Model", f"{gs.get('provider')} | {gs.get('model')}")
        g2.metric("API Request Status", "CALLED / OK" if (gs.get("api_called") and gs.get("schema_valid")) else ("FAILED" if gs.get("api_called") else "NOT CALLED"))
        g3.metric("API Latency", f"{float(gs['latency_ms']):.1f} ms" if gs.get("latency_ms") is not None else "N/A")
        tok_str = (
            f"{gs.get('total_tokens')} ({gs.get('prompt_tokens')}+{gs.get('completion_tokens')})"
            if gs.get("total_tokens") is not None
            else "N/A"
        )
        g4.metric("Tokens (Total / In+Out)", tok_str)
        g5.metric("Hybrid Fallback Used", str(bool(gs.get("fallback_used"))))
    else:
        st.caption(
            "Current execution mode uses deterministic OCR extraction only (`0` Groq API calls). "
            "Switch **Execution Engine Mode** above to **Groq Live LLM Mode** or **Hybrid Mode** for live Groq inference."
        )

    prov_rows = monitor.get("field_provenance") or []
    if prov_rows:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Field": r["field"],
                        "OCR Candidate": str(r.get("ocr_value")) if r.get("field") != "policy_record" else "(policy_schedule dict)",
                        "Groq Extracted": str(r.get("groq_value")) if r.get("groq_value") is not None else "—",
                        "Accepted Final": str(r.get("final_value")) if r.get("field") != "policy_record" else "(validated policy_record)",
                        "Source": r.get("source"),
                        "Validation": r.get("validation_status"),
                    }
                    for r in prov_rows
                ]
            ),
            width="stretch",
            hide_index=True,
        )
    if gs.get("enabled_in_mode") and (gs.get("advisory_inconsistencies") or gs.get("advisory_uncertainties") or gs.get("hallucinations_detected")):
        with st.expander("Advisory Groq Notes & Grounding Diagnostics"):
            st.json(
                {
                    "classifications": gs.get("classifications") or [],
                    "advisory_inconsistencies": gs.get("advisory_inconsistencies") or [],
                    "advisory_uncertainties": gs.get("advisory_uncertainties") or [],
                    "hallucinations_detected": gs.get("hallucinations_detected") or [],
                }
            )

    # 4. Policy, Medical Coding & Non-Conclusive Fraud Assessment
    st.subheader("4. Policy Verification, Medical Coding & Non-Conclusive Fraud Risk")
    c_pol, c_med, c_frd = st.columns(3)

    pol = monitor["policy_verification"]
    with c_pol:
        st.markdown("**Policy Verification (`TASK-002`)**")
        p_k1, p_k2 = st.columns(2)
        p_k1.metric("Policy Valid", str(pol.get("valid")) if pol.get("executed") else "SKIPPED")
        p_k2.metric("Policy Status", str(pol.get("policy_status") or "N/A"))
        st.write(f"- **Policy ID:** `{pol.get('policy_id') or 'N/A'}`")
        st.write(f"- **Sum Insured:** {_fmt_inr(pol.get('sum_insured'))} (Prior Used: {_fmt_inr(pol.get('prior_utilized_sum_insured'))})")
        st.write(f"- **Room Rent Limit:** {_fmt_inr(pol.get('room_rent_limit'))}/day | **Co-Pay:** `{pol.get('co_payment_pct')}%`")
        st.write(f"- **Consumables Covered:** `{pol.get('consumables_covered')}` | **Deductible:** {_fmt_inr(pol.get('deductible'))}")
        st.write(f"- **ICU Limit / Disease Sublimit:** {_fmt_inr(pol.get('icu_limit_per_day'))} / {_fmt_inr(pol.get('disease_sublimit'))}")
        st.write(f"- **Waiting Period Violation:** `{pol.get('waiting_period_violated')}` | **PED Review:** `{pol.get('ped_review_required')}`")
        st.write(f"- **Exclusions:** `{pol.get('exclusions') or []}`")
        if pol.get("reasons"):
            for r in pol["reasons"]:
                st.write(f"  - {r}")

    med = monitor["medical_validation"]
    with c_med:
        st.markdown("**Medical-Code Check (`TASK-003`)**")
        m_k1, m_k2 = st.columns(2)
        m_k1.metric("Medical Valid", str(med.get("valid")) if med.get("executed") else "SKIPPED")
        m_k2.metric("Inconsistent Diag.", str(med.get("inconsistent_diagnosis")))
        code_rows = [
            {"Kind": "ICD-10", "Code": d["code"], "Valid": d["catalog_valid"], "Description": d["description"]}
            for d in med["diagnosis_codes"]
        ] + [
            {"Kind": "Procedure", "Code": p["code"], "Valid": p["catalog_valid"], "Description": p["description"]}
            for p in med["procedure_codes"]
        ]
        if code_rows:
            st.dataframe(pd.DataFrame(code_rows), width="stretch", hide_index=True)
        else:
            st.info("No medical codes available (upstream extraction incomplete).")
        st.write(f"- **Unrecognized Codes:** `{med.get('unrecognized_codes') or []}`")
        if med.get("reasons"):
            for r in med["reasons"]:
                st.write(f"  - {r}")

    frd = monitor["fraud_assessment"]
    with c_frd:
        st.markdown("**Fraud Risk Assessment (`TASK-004`, Heuristic Signal)**")
        f_k1, f_k2 = st.columns(2)
        f_k1.metric("Risk Level", str(frd.get("fraud_risk_level") or "N/A").upper())
        f_k2.metric("Risk Score", f"{float(frd['risk_score']):.3f}" if frd.get("risk_score") is not None else "N/A")
        st.info(f"`confirmed_fraud = {frd['confirmed_fraud']}` | `fraud_established = {frd['fraud_established']}` — {frd['non_conclusive_notice']}")
        st.caption("Deterministic rule heuristic ([0.0, 1.0]) — NOT a calibrated ML probability.")
        if frd.get("indicators"):
            for ind in frd["indicators"]:
                st.write(f"- Indicator: `{ind}`")
        else:
            st.write("- Indicators detected: None")

    # 5. Detailed Financial Deduction Breakdown & Human Hold Status
    st.subheader("5. Detailed Financial Deduction Breakdown & Final Provisional Status (`TASK-005`)")
    fin = monitor["financial_breakdown"]
    f_cols = st.columns([1.45, 1.0])
    with f_cols[0]:
        if fin["line_items"]:
            df_fin = pd.DataFrame(
                [
                    {
                        "Line Item": li["step"],
                        "Amount": _fmt_inr(li["amount_inr"]),
                        "Audit Note": li["note"],
                    }
                    for li in fin["line_items"]
                ]
            )
            st.dataframe(df_fin, width="stretch", hide_index=True)
        else:
            st.warning(
                "Financial payout calculation (`TASK-005`) was held/skipped due to incomplete or conflicting upstream inputs. "
                f"Provisional Payout = **{_fmt_inr(monitor.get('provisional_payout'))}** (`{monitor.get('recommended_action')}`)."
            )
    with f_cols[1]:
        s_k1, s_k2 = st.columns(2)
        s_k1.metric("Final Provisional Payout", _fmt_inr(fin.get("provisional_payout_inr")))
        s_k2.metric("TASK-005 Pre-Signoff Hold", _fmt_inr(fin.get("pre_signoff_expected_payout_inr")))
        st.write(f"- **Workflow Status:** `{monitor['workflow_status']}`")
        st.write(f"- **Issue Categories:** `{fin.get('issue_categories') or []}`")
        if fin.get("validation_failures"):
            st.error("Validation holds: " + "; ".join(str(x) for x in fin["validation_failures"]))
        if fin.get("deduction_explanations"):
            st.markdown("**Deduction Explanations**")
            for exp in fin["deduction_explanations"]:
                st.write(f"- {exp}")
        if fin.get("human_review_reasons"):
            st.markdown("**Human Review Reasons**")
            for hr in fin["human_review_reasons"]:
                st.write(f"- {hr}")

    if not presentation_mode:
        with st.expander("Genuine Execution Events, Audit Log & Sanitized Supporting Evidence"):
            c_ev1, c_ev2 = st.columns(2)
            with c_ev1:
                st.markdown("**Incremental Callback Events Captured**")
                st.json(monitor.get("progress_events") or [])
                st.markdown("**Redacted Audit Events**")
                st.json(monitor.get("audit_events") or [])
            with c_ev2:
                st.markdown("**Sanitized Supporting Evidence**")
                st.json(fin.get("supporting_evidence") or {})


def _render_trace_page(*, presentation_mode: bool = False) -> None:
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
    st.caption(f"Execution semantics: `{trace_view.get('execution_mode_label')}`")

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

    if not presentation_mode:
        with st.expander("Incremental Progress Callbacks & Sanitized Audit Events"):
            st.json(
                {
                    "progress_events": trace_view.get("progress_events") or [],
                    "audit_events": trace_view.get("audit_events") or [],
                }
            )


def _render_financial_page(*, presentation_mode: bool = False) -> None:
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

    if not presentation_mode:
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
    presentation_mode = st.sidebar.toggle(
        "Presentation / Demo Mode",
        value=False,
        help="Enlarges KPI typography, emphasizes diagrams, and hides verbose helper panels for live viva projection.",
    )
    _inject_theme_css(presentation_mode)

    if not presentation_mode:
        st.sidebar.divider()
        st.sidebar.markdown(
            "**Governance & Privacy**\n"
            "- Curated synthetic claims only\n"
            "- Groq/Hybrid allow synthetic API calls via Keychain (aliases/keys redacted)\n"
            "- `PENDING_HUMAN_DECISION` always enforced"
        )

    overview = _cached_overview_metrics(str(REPO_ROOT), _overview_cache_stamp(REPO_ROOT))
    if page == "Overview Dashboard":
        _render_overview_page(overview, presentation_mode=presentation_mode)
    elif page == "Run a Synthetic Claim":
        _render_run_claim_page(_cached_claim_catalog(str(REPO_ROOT)), presentation_mode=presentation_mode)
    elif page == "Execution Trace":
        _render_trace_page(presentation_mode=presentation_mode)
    elif page == "Financial Analysis":
        _render_financial_page(presentation_mode=presentation_mode)


if __name__ == "__main__":
    main()
