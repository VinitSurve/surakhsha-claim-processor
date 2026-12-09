"""Backend data preparation and orchestration adapters for the optional Streamlit UI.

This module contains zero ``streamlit`` imports so core Suraksha packages and tests
remain functional without the optional ``[dashboard]`` extra installed. Every financial,
execution, dataset, and cost figure delegates strictly to existing backend modules
and project artifacts without fabricating statistics or duplicating business logic.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from suraksha_claim_processor.cost_analysis import (
    AssignmentWorkloadAssumption,
    compute_assignment_cost_comparison,
    summarize_measured_phase3_tokens,
)
from suraksha_claim_processor.financials import calculate_payout
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION
from suraksha_claim_processor.llm.privacy import PrivacyRequestContext
from suraksha_claim_processor.orchestrator import AgentOrchestrator
from suraksha_claim_processor.web_demo import (
    REPO_ROOT,
    DemoInputError,
    resolve_synthetic_claim_paths,
    validate_claim_id,
)

EXECUTOR_DESCRIPTIONS: tuple[dict[str, str], ...] = (
    {
        "executor": "document_extraction",
        "task_id": "TASK-001",
        "role": "Extracts text/tables from digital PDFs and Tesseract/GLM-OCR scans, classifies documents, detects missing or duplicate files, and flags cross-document anomalies without inventing unreadable values.",
    },
    {
        "executor": "policy_check",
        "task_id": "TASK-002",
        "role": "Validates policy identifier format, coverage dates against admission date, sum insured, room-rent limit, co-payment %, consumables exclusion, and waiting-period flags.",
    },
    {
        "executor": "medical_code_check",
        "task_id": "TASK-003",
        "role": "Validates ICD-10 diagnosis codes and procedure codes against the clinical catalog and flags cross-document diagnosis inconsistencies.",
    },
    {
        "executor": "fraud_score",
        "task_id": "TASK-004",
        "role": "Computes non-conclusive fraud-risk scores and indicator lists (duplicate bills/procedures, arithmetic mismatches, high consumables ratio, billing outliers) with confirmed_fraud=False always enforced.",
    },
    {
        "executor": "payout_calculator",
        "task_id": "TASK-005",
        "role": "Executes deterministic INR Decimal arithmetic once upstream dependencies finish, holds payout at INR 0.00 on unresolved issues, explains deductions, and leaves workflow_status as PENDING_HUMAN_DECISION.",
    },
)


def load_json_safe(
    path: Path,
    *,
    expect_type: type[dict[str, Any]] | type[list[Any]] = dict,
) -> tuple[Any | None, str | None]:
    """Load JSON safely without raising on missing, malformed, or wrong-typed reports."""
    if not path.exists():
        return None, f"Missing artifact: {path.name}"
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"Malformed JSON in {path.name}: {type(exc).__name__}"
    if not isinstance(parsed, expect_type):
        return None, f"Unexpected JSON root type in {path.name}: expected {expect_type.__name__}"
    return parsed, None


def load_overview_metrics(repo_root: Path | None = None) -> dict[str, Any]:
    """Load actual dataset manifests, validation, OCR, and Phase 3 reports gracefully."""
    root = (repo_root or REPO_ROOT).resolve()
    warnings: list[str] = []

    ds_summary, err = load_json_safe(root / "data" / "manifests" / "dataset_summary.json")
    if err:
        warnings.append(err)
    val_rep, err = load_json_safe(root / "data" / "manifests" / "validation_report.json")
    if err:
        warnings.append(err)
    eval_rep, err = load_json_safe(root / "data" / "manifests" / "evaluation_report.json")
    if err:
        warnings.append(err)
    ocr_rep, err = load_json_safe(root / "reports" / "glm_ocr" / "ocr_metrics.json")
    if err:
        warnings.append(err)
    p3_comp, err = load_json_safe(root / "reports" / "phase3_semantic_evaluation" / "comparison_metrics.json")
    if err:
        warnings.append(err)
    p3_track_c, err = load_json_safe(root / "reports" / "phase3_semantic_evaluation" / "track_c_counterfactual_metrics.json")
    if err:
        warnings.append(err)

    splits_rows: list[dict[str, Any]] = []
    if ds_summary and isinstance(ds_summary.get("splits"), dict):
        for split_name in ("train", "validation", "test"):
            sp = ds_summary["splits"].get(split_name)
            if isinstance(sp, dict):
                splits_rows.append(
                    {
                        "split": split_name,
                        "claims": sp.get("claims"),
                        "documents": sp.get("documents"),
                    }
                )

    render_rows: list[dict[str, Any]] = []
    if ds_summary and isinstance(ds_summary.get("render_mode_counts"), dict):
        for k, v in ds_summary["render_mode_counts"].items():
            render_rows.append({"render_mode": k, "documents": v})

    scenario_count = None
    if val_rep and val_rep.get("scenario_count_distinct") is not None:
        scenario_count = val_rep["scenario_count_distinct"]
    elif ds_summary and isinstance(ds_summary.get("scenario_counts"), dict):
        scenario_count = len(ds_summary["scenario_counts"])

    eval_metrics = (eval_rep or {}).get("metrics") or {}
    escalation_metrics = eval_metrics.get("human_review_escalation") or {}

    ocr_rows: list[dict[str, Any]] = []
    ocr_benchmarks = (ocr_rep or {}).get("ocr_benchmarks") or {}
    for engine_key, label in (("tesseract", "Tesseract 5.5.4 (Default)"), ("glm_ocr", "GLM-OCR (Selective Fallback)")):
        eng = ocr_benchmarks.get(engine_key)
        if isinstance(eng, dict):
            ocr_rows.append(
                {
                    "engine": label,
                    "backend": engine_key,
                    "scanned_pages": eng.get("scanned_pages"),
                    "mean_cer": eng.get("mean_cer_readable"),
                    "mean_wer": eng.get("mean_wer_readable"),
                    "key_token_recall": eng.get("mean_key_token_recall_readable"),
                    "financial_field_accuracy": eng.get("financial_field_accuracy"),
                    "mean_latency_ms_per_page": eng.get("runtime_per_page_mean_ms"),
                }
            )

    phase3_rows: list[dict[str, Any]] = []
    sb = (p3_comp or {}).get("summary_by_track") or {}
    for track_key, label in (
        ("A", "Track A (Deterministic Baseline)"),
        ("B", "Track B (Qwen Planner + Det. Executors)"),
        ("B-full", "Track B-full (Qwen Multi-Agent Diag.)"),
    ):
        tdata = sb.get(track_key)
        if not isinstance(tdata, dict):
            continue
        m = tdata.get("metrics") or {}
        by_src = tdata.get("by_source_type") or {}
        total_cases = int(m.get("total_cases") or tdata.get("completed_cases") or 0)
        clean_num = sum(
            int((by_src.get(src_k) or {}).get("fully_correct") or 0)
            for src_k in ("existing_pdf_reaudited", "independent_structured")
        )
        clean_rate = round(clean_num / total_cases, 4) if total_cases > 0 else None
        fin = m.get("financial_correctness") or {}
        dec = m.get("decision_correctness") or {}
        saf = m.get("safety") or {}
        phase3_rows.append(
            {
                "track": label,
                "cases": total_cases,
                "clean_e2e_rate": clean_rate,
                "exact_payout_rate": (fin.get("exact_payout_match_all") or {}).get("rate"),
                "escalation_precision": (dec.get("human_review_escalation_precision") or {}).get("rate"),
                "escalation_recall": (dec.get("human_review_escalation_recall") or {}).get("rate"),
                "payout_mae_inr": fin.get("mean_absolute_error_inr_all"),
                "autonomous_rejection_rate": (saf.get("autonomous_rejection_rate") or {}).get("rate"),
                "scope_note": "Live end-to-end run",
            }
        )

    tc_side = ((p3_track_c or {}).get("side_by_side_comparison") or {}).get("counterfactual_track_c")
    if isinstance(tc_side, dict):
        phase3_rows.append(
            {
                "track": "Counterfactual Track C (Same-Oracle Replay)",
                "cases": tc_side.get("total_cases"),
                "clean_e2e_rate": (tc_side.get("clean_end_to_end_accuracy") or {}).get("rate"),
                "exact_payout_rate": (tc_side.get("exact_payout_match_all") or {}).get("rate"),
                "escalation_precision": (tc_side.get("human_review_escalation_precision") or {}).get("rate"),
                "escalation_recall": (tc_side.get("human_review_escalation_recall") or {}).get("rate"),
                "payout_mae_inr": tc_side.get("mean_absolute_error_inr_all"),
                "autonomous_rejection_rate": (tc_side.get("autonomous_rejection_rate") or {}).get("rate"),
                "scope_note": "Offline replay using same synthetic oracle; not real-world generalization",
            }
        )

    return {
        "warnings": warnings,
        "dataset": {
            "primary_claims_total": (ds_summary or {}).get("primary_claims_total"),
            "primary_documents_total": (ds_summary or {}).get("primary_documents_total"),
            "scenario_count": scenario_count,
            "validation_passed": (val_rep or {}).get("validation_passed"),
            "case_study_c7781_valid": (val_rep or {}).get("case_study_c7781_valid"),
            "split_leakage_detected": (val_rep or {}).get("split_leakage_detected"),
            "schema_errors": (val_rep or {}).get("schema_errors"),
            "file_errors": (val_rep or {}).get("file_errors"),
            "financial_reconciliation_errors": (val_rep or {}).get("financial_reconciliation_errors"),
            "splits": splits_rows,
            "render_modes": render_rows,
            "scenario_counts": (ds_summary or {}).get("scenario_counts") or {},
            "expected_outcomes": (ds_summary or {}).get("expected_outcome_counts") or {},
        },
        "evaluation": {
            "evaluated_splits": (eval_rep or {}).get("evaluated_splits") or [],
            "claims_evaluated": (eval_rep or {}).get("claims_evaluated"),
            "documents_evaluated": (eval_rep or {}).get("documents_evaluated"),
            "document_classification_accuracy": eval_metrics.get("document_classification_accuracy"),
            "overall_field_extraction_accuracy": eval_metrics.get("overall_field_extraction_accuracy"),
            "missing_document_detection_accuracy": eval_metrics.get("missing_document_detection_accuracy"),
            "payout_exact_match_accuracy": eval_metrics.get("payout_exact_match_accuracy"),
            "payout_mae_inr": eval_metrics.get("payout_mae_inr"),
            "escalation_accuracy": escalation_metrics.get("accuracy"),
            "escalation_precision": escalation_metrics.get("precision"),
            "escalation_recall": escalation_metrics.get("recall"),
            "end_to_end_outcome_accuracy": eval_metrics.get("end_to_end_outcome_accuracy"),
            "automated_rejections_count": eval_metrics.get("automated_rejections_count"),
        },
        "ocr_comparison": ocr_rows,
        "phase3_comparison": phase3_rows,
    }


def list_available_synthetic_claims(repo_root: Path | None = None) -> list[dict[str, Any]]:
    """Discover all available synthetic claim IDs safely without exposing host paths."""
    root = (repo_root or REPO_ROOT).resolve()
    items: list[dict[str, Any]] = []

    c7781_gt_path = root / "data" / "case_studies" / "C-7781" / "C-7781_ground_truth.json"
    c7781_docs = root / "data" / "case_studies" / "C-7781" / "documents"
    if c7781_docs.exists():
        gt, _ = load_json_safe(c7781_gt_path)
        items.append(
            {
                "claim_id": "C-7781",
                "split": "case_study",
                "scenario": (gt or {}).get("scenario", "room_rent_limit_exceeded"),
                "expected_outcome": ((gt or {}).get("ground_truth_outcome") or {}).get(
                    "expected_outcome", "APPROVED_WITH_DEDUCTIONS"
                ),
                "expected_payout": ((gt or {}).get("financial_reconciliation") or {}).get(
                    "expected_payout", 63000.0
                ),
                "document_count": len([p for p in c7781_docs.iterdir() if p.is_file()]),
            }
        )

    for split in ("test", "validation", "train"):
        ann_dir = root / "data" / "annotations" / split
        claims_dir = root / "data" / "generated" / split / "claims"
        if not ann_dir.exists() or not claims_dir.exists():
            continue
        for ann_path in sorted(ann_dir.glob("*.json")):
            cid = ann_path.stem
            docs_dir = claims_dir / cid
            if not docs_dir.exists():
                continue
            gt, _ = load_json_safe(ann_path)
            if not gt:
                continue
            items.append(
                {
                    "claim_id": cid,
                    "split": split,
                    "scenario": gt.get("scenario", "unknown"),
                    "expected_outcome": (gt.get("ground_truth_outcome") or {}).get("expected_outcome"),
                    "expected_payout": (gt.get("financial_reconciliation") or {}).get("expected_payout"),
                    "document_count": len([p for p in docs_dir.iterdir() if p.is_file()]),
                }
            )
    return items


def run_synthetic_claim_pipeline(
    claim_id: str,
    *,
    repo_root: Path | None = None,
    ocr_backend: str = "tesseract",
) -> dict[str, Any]:
    """Run the existing Suraksha orchestrator on one synthetic claim package safely.

    Always runs offline/local-only via ``AgentOrchestrator(mode="deterministic_baseline")``
    and strictly preserves ``PENDING_HUMAN_DECISION`` / ``final_decision=None``.
    """
    root = (repo_root or REPO_ROOT).resolve()
    try:
        cid = validate_claim_id(claim_id)
        docs_dir, gt_path = resolve_synthetic_claim_paths(cid, repo_root=root)
    except (DemoInputError, FileNotFoundError) as exc:
        return {
            "ok": False,
            "claim_id": str(claim_id),
            "error": str(exc),
        }

    try:
        orch = AgentOrchestrator(
            mode="deterministic_baseline",
            ocr_backend=ocr_backend,
            privacy_context=PrivacyRequestContext.sensitive_local_only(),
            audit_log_path=None,
        )
        res = orch.process_claim(cid, docs_dir)
    except Exception as exc:
        return {
            "ok": False,
            "claim_id": cid,
            "error": f"Claim execution failed ({type(exc).__name__}): {exc}",
        }

    sanitized = copy.deepcopy(res)
    sanitized["ok"] = True
    sanitized["workflow_status"] = WORKFLOW_PENDING_HUMAN_DECISION
    sanitized["final_decision"] = None
    sanitized["approved_payout"] = None
    sanitized["requires_human_review"] = True

    # Scrub absolute host filesystem path from internal audit_events before UI rendering
    cleaned_events: list[dict[str, Any]] = []
    for ev in sanitized.get("audit_events") or []:
        ev_copy = dict(ev)
        ev_copy.pop("documents_dir", None)
        cleaned_events.append(ev_copy)
    sanitized["audit_events"] = cleaned_events

    if gt_path and gt_path.exists():
        gt, _ = load_json_safe(gt_path)
        sanitized["ground_truth_reference"] = {
            "scenario": (gt or {}).get("scenario"),
            "expected_outcome": ((gt or {}).get("ground_truth_outcome") or {}).get("expected_outcome"),
            "expected_payout": ((gt or {}).get("financial_reconciliation") or {}).get("expected_payout"),
            "expected_eligible_amount": ((gt or {}).get("financial_reconciliation") or {}).get(
                "expected_eligible_amount"
            ),
            "expected_deductions": ((gt or {}).get("financial_reconciliation") or {}).get("expected_deductions"),
        }
    else:
        sanitized["ground_truth_reference"] = None

    return sanitized


def build_execution_trace_view(assessment: dict[str, Any] | None) -> dict[str, Any]:
    """Assemble DAG task order, dependencies, statuses, replans, and escalations without fabrication."""
    if not assessment or not assessment.get("ok"):
        return {
            "available": False,
            "executors_overview": list(EXECUTOR_DESCRIPTIONS),
            "rows": [],
            "replan_events": [],
            "escalation_events": [],
            "total_pipeline_ms": None,
            "errors": [assessment["error"]] if assessment and assessment.get("error") else [],
        }

    plan_tasks = ((assessment.get("plan") or {}).get("tasks")) or []
    trace_by_id = {t.get("task_id"): t for t in (assessment.get("trace") or []) if t.get("task_id")}
    timings = assessment.get("agent_timings_ms") or {}
    desc_by_exec = {d["executor"]: d["role"] for d in EXECUTOR_DESCRIPTIONS}

    rows: list[dict[str, Any]] = []
    step_errors: list[str] = []
    for idx, task in enumerate(plan_tasks, start=1):
        tid = str(task.get("task_id") or "")
        raw_exec = task.get("executor")
        executor_name = str(getattr(raw_exec, "value", raw_exec) or "")
        deps = list(task.get("depends_on") or [])
        tr = trace_by_id.get(tid, {})
        status = str(tr.get("status") or "not_recorded")
        err_or_reason = tr.get("failure_reason") or tr.get("reason")
        if err_or_reason:
            step_errors.append(f"{tid} ({executor_name}): {err_or_reason}")
        rows.append(
            {
                "execution_order": idx,
                "task_id": tid,
                "executor": executor_name,
                "depends_on": ", ".join(deps) if deps else "ROOT (none)",
                "status": status,
                "task_duration_ms": tr.get("duration_ms"),
                "failure_or_skip_reason": err_or_reason or "",
                "executor_role": desc_by_exec.get(executor_name, ""),
            }
        )

    escalation_events: list[dict[str, Any]] = []
    if assessment.get("human_review_reasons") or assessment.get("issue_categories"):
        escalation_events.append(
            {
                "workflow_status": assessment.get("workflow_status"),
                "recommended_action": assessment.get("recommended_action"),
                "issue_categories": assessment.get("issue_categories") or [],
                "reasons": assessment.get("human_review_reasons") or [],
            }
        )

    return {
        "available": True,
        "claim_id": assessment.get("claim_id"),
        "mode": assessment.get("mode", "deterministic_baseline"),
        "planner_valid": assessment.get("planner_valid", True),
        "executors_overview": list(EXECUTOR_DESCRIPTIONS),
        "rows": rows,
        "replan_events": list(assessment.get("replan_events") or []),
        "replan_count": int(assessment.get("replan_count") or 0),
        "audit_events": list(assessment.get("audit_events") or []),
        "escalation_events": escalation_events,
        "total_pipeline_ms": timings.get("total_pipeline_ms"),
        "errors": step_errors,
    }


def build_financial_analysis_view(
    repo_root: Path | None = None,
    *,
    assessment: dict[str, Any] | None = None,
    prior_utilized_sum_insured: float = 0.0,
    operating_days_per_month: int = 30,
) -> dict[str, Any]:
    """Compute C-7781 deterministic payout, active claim breakdown, and cost comparison."""
    root = (repo_root or REPO_ROOT).resolve()

    # Exact C-7781 reference inputs from data/case_studies/C-7781 / assignment specification,
    # calculated strictly by deterministic suraksha_claim_processor.financials.calculate_payout.
    c7781_calc = calculate_payout(
        stay_days=4,
        room_rent_per_day=8000.0,
        doctor_nursing=40000.0,
        medicines=25000.0,
        consumables=6000.0,
        sum_insured=500000.0,
        prior_utilized_sum_insured=float(prior_utilized_sum_insured),
        room_rent_limit=5000.0,
        co_payment_pct=10.0,
        consumables_covered=False,
        policy_status="active",
    )
    allowed_room = round(4 * min(8000.0, 5000.0), 2)
    excluded_total = round(
        c7781_calc["room_rent_excess_deduction"]
        + c7781_calc["excluded_consumables_deduction"]
        + c7781_calc["sum_insured_cap_deduction"],
        2,
    )

    c7781_view = {
        "claim_id": "C-7781",
        "sum_insured_inr": 500000.0,
        "previously_utilized_sum_insured_inr": float(prior_utilized_sum_insured),
        "remaining_sum_insured_inr": max(0.0, 500000.0 - float(prior_utilized_sum_insured)),
        "stay_days": 4,
        "actual_room_rent_per_day_inr": 8000.0,
        "actual_room_rent_total_inr": c7781_calc["room_rent_total"],
        "allowed_room_rent_per_day_inr": 5000.0,
        "allowed_room_rent_total_inr": allowed_room,
        "room_rent_excess_deduction_inr": c7781_calc["room_rent_excess_deduction"],
        "proportionate_deduction_inr": c7781_calc["proportionate_deduction"],
        "excluded_consumables_inr": c7781_calc["excluded_consumables_deduction"],
        "excluded_expenses_total_inr": excluded_total,
        "eligible_expenses_inr": c7781_calc["expected_eligible_amount"],
        "co_payment_pct": 10.0,
        "co_pay_inr": c7781_calc["co_payment_deduction"],
        "gross_billed_inr": c7781_calc["reconciled_line_items_total"],
        "final_provisional_payable_inr": c7781_calc["expected_payout"],
        "raw_calculation": c7781_calc,
    }

    active_claim_view: dict[str, Any] | None = None
    if assessment and assessment.get("ok"):
        t1 = (assessment.get("task_outputs") or {}).get("TASK-001") or {}
        t2 = (assessment.get("task_outputs") or {}).get("TASK-002") or {}
        t5 = (assessment.get("task_outputs") or {}).get("TASK-005") or {}
        cd = t1.get("data") or {}
        stay = cd.get("stay_days")
        rr_day = cd.get("room_rent_per_day")
        actual_room = round(float(stay) * float(rr_day), 2) if (stay is not None and rr_day is not None) else None
        room_excess = t5.get("room_rent_excess_deduction")
        allowed_act_room = (
            round(actual_room - float(room_excess), 2)
            if (actual_room is not None and room_excess is not None)
            else None
        )
        excl_cons = t5.get("excluded_consumables_deduction")
        si_cap = t5.get("sum_insured_cap_deduction")
        excl_sum = (
            round(float(room_excess or 0.0) + float(excl_cons or 0.0) + float(si_cap or 0.0), 2)
            if t5
            else None
        )
        active_claim_view = {
            "claim_id": assessment.get("claim_id"),
            "workflow_status": assessment.get("workflow_status"),
            "recommended_action": assessment.get("recommended_action"),
            "sum_insured_inr": t2.get("sum_insured"),
            "previously_utilized_sum_insured_inr": 0.0,
            "actual_room_rent_total_inr": actual_room,
            "allowed_room_rent_total_inr": allowed_act_room,
            "proportionate_deduction_inr": t5.get("proportionate_deduction"),
            "eligible_expenses_inr": t5.get("expected_eligible_amount"),
            "excluded_expenses_total_inr": excl_sum,
            "co_pay_inr": t5.get("co_payment_deduction"),
            "final_provisional_payable_inr": assessment.get("provisional_payout"),
            "deduction_explanations": assessment.get("deduction_explanations") or [],
            "validation_failures": assessment.get("validation_failures") or [],
        }

    assignment_cost = compute_assignment_cost_comparison(
        workload=AssignmentWorkloadAssumption(operating_days_per_month=int(operating_days_per_month))
    )
    measured_tokens = summarize_measured_phase3_tokens(root / "reports" / "phase3_semantic_evaluation")

    return {
        "c7781_reference": c7781_view,
        "active_claim_financials": active_claim_view,
        "assignment_cost_comparison": assignment_cost,
        "measured_phase3_tokens": measured_tokens,
    }
