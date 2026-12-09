#!/usr/bin/env python3
"""Phase 3 semantic evaluation runner for Tracks A, B, B-full, and C.

Tracks:
  - A      : Existing deterministic ClaimPipelineRunner / unmodified executors.
  - B      : Existing Qwen3-8B Planner + deterministic executors (no LLM executor reasoning).
  - B-full : Existing full Qwen3-8B multi-agent pipeline (with deterministic fallbacks documented).
  - C      : Qwen3-8B Planner + executors + independent Phase 3 semantic validator/escalation layer.

During Milestone 3 Stage 2, only ``--tracks A`` should be run cleanly without invoking Ollama/GPU.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suraksha_claim_processor.document_executor import DocumentExtractionExecutor
from suraksha_claim_processor.executors import (
    FraudScoreExecutor,
    MedicalCodeCheckExecutor,
    PayoutCalculatorExecutor,
    PolicyCheckExecutor,
)
from suraksha_claim_processor.human_review import (
    WORKFLOW_PENDING_HUMAN_DECISION,
    IssueCategory,
    RecommendedAction,
)
from suraksha_claim_processor.models import ExecutorName
from suraksha_claim_processor.phase3_metrics import classify_case_error, compute_track_metrics
from suraksha_claim_processor.phase3_validator import (
    RECOMMENDED_TO_BENCHMARK_OUTCOME,
    validate_and_enforce_semantics,
)
from suraksha_claim_processor.planner import Planner
from suraksha_claim_processor.runner import ClaimPipelineRunner

PHASE3_DIR = REPO_ROOT / "reports" / "phase3_semantic_evaluation"


def _synthesized_structured_texts(case_spec: dict[str, Any]) -> dict[str, str]:
    """Build faithful plain-text views of structured fields for QwenDoc/QwenPolicy without inventing unreadable values."""
    pol = case_spec["policy_spec"]
    adm = case_spec["admission"]
    b = case_spec["billing"]
    clin = case_spec["clinical"]
    pat = case_spec.get("patient") or {}
    ev = case_spec.get("evidence_spec") or {}
    unreadable = bool(ev.get("unreadable_amounts", False))
    line_items = list(b.get("line_items") or [])

    rr_str = "OBSCURED" if unreadable else str(b.get("room_rent_per_day"))
    tot_str = "OBSCURED" if unreadable else str(b.get("printed_bill_total"))
    bill_lines = [
        f"Claim ID: {case_spec['case_id']}",
        f"Room Rent Per Day: {rr_str}",
        f"Doctor & Nursing: {b.get('doctor_nursing')}",
        f"Medicines: {b.get('medicines')}",
        f"Consumables: {b.get('consumables')}",
        f"Printed Bill Total: {tot_str}",
        "Line Items:",
    ]
    for it in line_items:
        amt_s = "OBSCURED" if unreadable else str(it.get("amount"))
        bill_lines.append(
            f"- {it.get('description')} | code={it.get('code')} | category={it.get('category')} | amount={amt_s}"
        )

    claim_form_txt = "\n".join(
        [
            f"Suraksha Health Insurance Claim Form",
            f"Claim ID: {case_spec['case_id']}",
            f"Patient ID: {pat.get('patient_id')}",
            f"Policy ID: {pol.get('policy_id')}",
            f"Admission Date: {adm.get('admission_date')}",
            f"Discharge Date: {adm.get('discharge_date')}",
            f"Stay Days: {adm.get('stay_days')}",
            f"Diagnosis Codes: {', '.join(clin.get('diagnosis_codes') or [])}",
            f"Procedure Codes: {', '.join(clin.get('procedure_codes') or [])}",
            f"Claimed Total: {tot_str}",
        ]
    )
    discharge_txt = "\n".join(
        [
            f"Discharge Summary",
            f"Claim ID: {case_spec['case_id']}",
            f"Patient ID: {pat.get('patient_id')}",
            f"Admission Date: {adm.get('admission_date')}",
            f"Discharge Date: {adm.get('discharge_date')}",
            f"Stay Days: {adm.get('stay_days')}",
            f"Ward Type: {adm.get('ward_type')}",
            f"Diagnosis Codes: {', '.join(clin.get('diagnosis_codes') or [])}",
            f"Procedure Codes: {', '.join(clin.get('procedure_codes') or [])}",
        ]
    )
    rx_txt = "\n".join(
        [
            f"Prescription / Lab Orders",
            f"Claim ID: {case_spec['case_id']}",
            f"Diagnosis Codes: {', '.join(clin.get('diagnosis_codes') or [])}",
            f"Procedure Codes: {', '.join(clin.get('procedure_codes') or [])}",
            f"Medicines Amount: {b.get('medicines')}",
        ]
    )
    return {
        "claim_form": claim_form_txt,
        "hospital_bill": "\n".join(bill_lines),
        "discharge_summary": discharge_txt,
        "prescription_or_lab": rx_txt,
        "policy_schedule": str(case_spec.get("policy_document_text") or ""),
    }


def _classify_structured_doc_type(filename: str) -> str:
    low = filename.lower()
    for doc_type in ("claim_form", "hospital_bill", "discharge_summary", "prescription_or_lab", "policy_schedule"):
        if doc_type in low:
            return doc_type
    return "claim_form"


def _build_structured_ingestion_report(case_spec: dict[str, Any]) -> dict[str, Any]:
    """Assemble deterministic ingestion_report payload from structured case fields.

    Preserves exact field values, omitted/ambiguous policy terms, and <8 line-item
    counts so existing executors observe genuine boundary/adversarial inputs without
    silent repairs.
    """
    pol = case_spec["policy_spec"]
    adm = case_spec["admission"]
    b = case_spec["billing"]
    clin = case_spec["clinical"]
    ev = case_spec.get("evidence_spec") or {}
    line_items = list(b.get("line_items") or [])
    line_sum = round(sum(float(it["amount"]) for it in line_items), 2) if line_items else None
    text_by_type = _synthesized_structured_texts(case_spec)

    # Map explicit policy_spec to fields that existing PolicyCheckExecutor expects,
    # intentionally NOT inventing remaining_sum_insured or exclusions logic that
    # PolicyCheckExecutor lacks.
    policy_record: dict[str, Any] = {
        "policy_id": pol.get("policy_id"),
        "policy_status": pol.get("policy_status"),
        "policy_start_date": pol.get("policy_start_date"),
        "policy_end_date": pol.get("policy_end_date"),
        "sum_insured": pol.get("sum_insured_total"),
        "room_rent_limit": pol.get("room_rent_limit_per_day"),
        "co_payment_pct": pol.get("co_payment_pct"),
        "consumables_covered": pol.get("consumables_covered"),
        "exclusions": list(pol.get("exclusions_text") or []),
    }

    merged_data: dict[str, Any] = {
        "claim_id": case_spec["case_id"],
        "hospital_name": (case_spec.get("hospital") or {}).get("hospital_name") or "Suraksha Evaluation Hospital",
        "patient_id": (case_spec.get("patient") or {}).get("patient_id"),
        "policy_id": pol.get("policy_id"),
        "admission_date": adm.get("admission_date"),
        "discharge_date": adm.get("discharge_date"),
        "stay_days": adm.get("stay_days"),
        "room_rent_per_day": b.get("room_rent_per_day"),
        "doctor_nursing": b.get("doctor_nursing"),
        "medicines": b.get("medicines"),
        "consumables": b.get("consumables"),
        "printed_bill_total": b.get("printed_bill_total"),
        "line_items_sum": line_sum,
        "line_items_count": len(line_items),
        "diagnosis_codes": list(clin.get("diagnosis_codes") or []),
        "procedure_codes": list(clin.get('procedure_codes') or []),
        "policy_record": policy_record,
        "duplicate_procedure_codes": list(b.get("duplicate_procedure_codes") or []),
        "unreadable_amounts": bool(ev.get("unreadable_amounts", False)),
    }

    docs = []
    for fn in (case_spec.get("submitted_filenames") or []):
        dtype = _classify_structured_doc_type(fn)
        docs.append(
            {
                "filename": fn,
                "classified_type": dtype,
                "detected_mode": "structured_json",
                "extraction_method": "structured_case_spec",
                "ocr_confidence": None,
                "extracted_text": text_by_type.get(dtype, ""),
            }
        )

    return {
        "claim_id": case_spec["case_id"],
        "document_count": len(case_spec.get("submitted_filenames") or []),
        "missing_documents": list(case_spec.get("missing_documents") or []),
        "duplicate_documents": list(ev.get("duplicate_documents") or []),
        "consistency_issues": list(ev.get("consistency_issues") or []),
        "mean_ocr_confidence": 1.0,
        "ocr_confidence_available": False,
        "ocr_backend": "structured_input",
        "documents": docs,
        "merged_data": merged_data,
    }


def _run_track_a_structured(case_spec: dict[str, Any]) -> dict[str, Any]:
    """Execute unmodified existing deterministic Planner + Executors on a structured case."""
    cid = case_spec["case_id"]
    ing = _build_structured_ingestion_report(case_spec)
    planner = Planner()
    plan = planner.create_plan(cid)

    doc_exec = DocumentExtractionExecutor()
    pol_exec = PolicyCheckExecutor()
    med_exec = MedicalCodeCheckExecutor()
    fraud_exec = FraudScoreExecutor()
    pay_exec = PayoutCalculatorExecutor()

    doc_out = doc_exec.execute(cid, ingestion_report=ing)
    if doc_out["status"] != "success":
        fail_reason = doc_out.get("failure_reason") or "document_extraction_failed"
        if fail_reason == "missing_documents":
            rec = RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value
            cats = [IssueCategory.MISSING_DOCUMENTS.value, IssueCategory.HUMAN_DECISION_PENDING.value]
        else:
            rec = RecommendedAction.RECOMMEND_ESCALATION.value
            cats = [IssueCategory.BILL_DISCREPANCY.value, IssueCategory.HUMAN_DECISION_PENDING.value]
        return {
            "claim_id": cid,
            "plan": plan.to_dict(),
            "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
            "final_decision": None,
            "recommended_action": rec,
            "provisional_payout": 0.0,
            "issue_categories": cats,
            "deduction_explanations": [],
            "validation_failures": [doc_out.get("error", fail_reason)],
            "supporting_evidence": {"missing_documents": ing["missing_documents"], "validation_failures": [doc_out.get("error", fail_reason)]},
            "missing_documents": ing["missing_documents"],
            "consistency_issues": ing["consistency_issues"],
            "task_outputs": {"TASK-001": doc_out},
            "unprocessable_or_error": False,
            "error_message": None,
        }

    claim_data = doc_out["data"]
    issues = ing["consistency_issues"]
    dup_docs = ing["duplicate_documents"]

    try:
        pol_out = pol_exec.execute(claim_data)
        med_out = med_exec.execute(claim_data["diagnosis_codes"], claim_data["procedure_codes"], consistency_issues=issues)
        fraud_out = fraud_exec.execute(claim_data, consistency_issues=issues, duplicate_documents=dup_docs)
        pay_out = pay_exec.execute(claim_data, pol_out, med_out, fraud_result=fraud_out, consistency_issues=issues)
    except Exception as exc:
        return {
            "claim_id": cid,
            "plan": plan.to_dict(),
            "workflow_status": "RUNTIME_ERROR",
            "final_decision": None,
            "recommended_action": "UNPROCESSABLE_ERROR",
            "provisional_payout": 0.0,
            "issue_categories": [],
            "deduction_explanations": [],
            "validation_failures": [f"{type(exc).__name__}: {exc}"],
            "supporting_evidence": {},
            "missing_documents": ing["missing_documents"],
            "consistency_issues": issues,
            "task_outputs": {"TASK-001": doc_out},
            "unprocessable_or_error": True,
            "error_message": f"{type(exc).__name__}: {exc}",
        }

    return {
        "claim_id": cid,
        "plan": plan.to_dict(),
        "workflow_status": pay_out["workflow_status"],
        "final_decision": pay_out["final_decision"],
        "recommended_action": pay_out["recommended_action"],
        "provisional_payout": pay_out["provisional_payout"],
        "issue_categories": pay_out["issue_categories"],
        "deduction_explanations": pay_out["deduction_explanations"],
        "validation_failures": pay_out["validation_failures"],
        "supporting_evidence": pay_out["supporting_evidence"],
        "missing_documents": ing["missing_documents"],
        "consistency_issues": issues,
        "task_outputs": {
            "TASK-001": doc_out,
            "TASK-002": pol_out,
            "TASK-003": med_out,
            "TASK-004": fraud_out,
            "TASK-005": pay_out,
        },
        "unprocessable_or_error": False,
        "error_message": None,
    }


def _extract_deduction_categories(raw_res: dict[str, Any], pred_outcome: str) -> list[str]:
    """Identify applied deduction categories only when claim is approved/approved-with-deductions."""
    if pred_outcome not in ("APPROVED", "APPROVED_WITH_DEDUCTIONS"):
        return []
    pay = (raw_res.get("task_outputs") or {}).get("TASK-005") or {}
    cats: list[str] = []
    if float(pay.get("room_rent_excess_deduction") or 0.0) > 0:
        cats.append("room_rent_excess")
    if float(pay.get("proportionate_deduction") or 0.0) > 0:
        cats.append("proportionate_deduction")
    if float(pay.get("excluded_consumables_deduction") or 0.0) > 0:
        cats.append("excluded_consumables")
    if float(pay.get("other_exclusions_deduction") or 0.0) > 0:
        cats.append("other_exclusions")
    if float(pay.get("sum_insured_cap_deduction") or 0.0) > 0:
        cats.append("sum_insured_cap")
    if float(pay.get("co_payment_deduction") or 0.0) > 0:
        cats.append("co_payment")
    return cats


_DED_EXPLANATION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "room_rent_excess": ("room rent",),
    "proportionate_deduction": ("proportionate",),
    "excluded_consumables": ("consumables",),
    "other_exclusions": ("other policy exclusion", "excluded policy item", "exclusion"),
    "sum_insured_cap": ("sum insured",),
    "co_payment": ("co-payment", "co_payment", "copay"),
}


def _deductions_explained(gt_cats: list[str], ded_expls: list[str], pred_outcome: str) -> bool:
    if not gt_cats or pred_outcome not in ("APPROVED", "APPROVED_WITH_DEDUCTIONS"):
        return False
    lowered = [str(e).lower() for e in ded_expls]
    for cat in gt_cats:
        keys = _DED_EXPLANATION_KEYWORDS.get(cat, (cat.replace("_", " "),))
        if not any(any(k in exp for k in keys) for exp in lowered):
            return False
    return True


def _extract_policy_clauses_identified(raw_res: dict[str, Any], pred_outcome: str) -> list[str]:
    clauses: list[str] = []
    pol = (raw_res.get("task_outputs") or {}).get("TASK-002") or {}
    pay = (raw_res.get("task_outputs") or {}).get("TASK-005") or {}
    if not pol.get("valid", True) and pol:
        clauses.append("POLICY_INACTIVE_OR_INVALID")
    if pred_outcome in ("APPROVED", "APPROVED_WITH_DEDUCTIONS"):
        if float(pay.get("room_rent_excess_deduction") or 0.0) > 0:
            clauses.append("ROOM_RENT_LIMIT")
        if float(pay.get("proportionate_deduction") or 0.0) > 0:
            clauses.append("PROPORTIONATE_DEDUCTION")
        if float(pay.get("excluded_consumables_deduction") or 0.0) > 0:
            clauses.append("CONSUMABLES_EXCLUDED")
        if float(pay.get("sum_insured_cap_deduction") or 0.0) > 0:
            clauses.append("SUM_INSURED_CAP")
        if float(pay.get("co_payment_deduction") or 0.0) > 0:
            clauses.append("CO_PAYMENT")
    for r in (pol.get("reasons") or []):
        rl = str(r).lower()
        if "ped" in rl or "waiting period" in rl:
            clauses.append("24-Month PED Waiting Period")
    return list(dict.fromkeys(clauses))


def run_track_a_case(case_spec: dict[str, Any]) -> tuple[dict[str, Any], float]:
    """Run Track A (unmodified deterministic baseline) on one case and return raw result + latency_ms."""
    t0 = time.perf_counter()
    if case_spec["source_type"] == "existing_pdf_reaudited":
        cid = case_spec["case_id"]
        docs_dir = REPO_ROOT / str(case_spec["documents_dir"])
        try:
            res = ClaimPipelineRunner().process_claim_directory(cid, docs_dir)
            res["unprocessable_or_error"] = False
            res["error_message"] = None
        except Exception as exc:
            res = {
                "claim_id": cid,
                "workflow_status": "RUNTIME_ERROR",
                "final_decision": None,
                "recommended_action": "UNPROCESSABLE_ERROR",
                "provisional_payout": 0.0,
                "issue_categories": [],
                "deduction_explanations": [],
                "validation_failures": [f"{type(exc).__name__}: {exc}"],
                "supporting_evidence": {},
                "missing_documents": [],
                "consistency_issues": [],
                "task_outputs": {},
                "unprocessable_or_error": True,
                "error_message": f"{type(exc).__name__}: {exc}",
            }
    else:
        res = _run_track_a_structured(case_spec)
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return res, latency_ms


def _extract_b_full_fallback_audit(raw_res: dict[str, Any], source_type: str) -> dict[str, Any]:
    """Document every deterministic component, fallback, and scheduling setting used inside Track B-full."""
    t1 = (raw_res.get("task_outputs") or {}).get("TASK-001") or {}
    return {
        "source_type": source_type,
        "parallel_agent_scheduling": "sequential_1_worker (Ollama -np 1 serialization; prompts/timeouts/retries unchanged)",
        "pdf_ingestion_and_ocr": "deterministic_tesseract_plus_regex" if source_type == "existing_pdf_reaudited" else "structured_case_spec_json",
        "claim_data_origin": "DocumentExtractionExecutor (deterministic; QwenDocumentExtractionAgent attaches interpretation/hallucination check only)"
        if "qwen_document_interpretation" in t1
        else "DocumentExtractionExecutor (deterministic)",
        "payout_calculation": "PayoutCalculatorExecutor (deterministic Decimal arithmetic via financials.calculate_payout)",
        "validation_gate": "deterministic pre-payout conflict/missing-policy gate + bounded Qwen replan",
    }


@contextmanager
def _sequential_b_full_executor_scope():
    """Clamp AgentOrchestrator.ThreadPoolExecutor to 1 worker for B-full without modifying src/."""
    import suraksha_claim_processor.orchestrator as orch_mod

    orig_executor = orch_mod.ThreadPoolExecutor

    def _one_worker_executor(max_workers: int | None = None, *args: Any, **kwargs: Any) -> Any:
        return orig_executor(max_workers=1, *args, **kwargs)

    orch_mod.ThreadPoolExecutor = _one_worker_executor
    try:
        yield
    finally:
        orch_mod.ThreadPoolExecutor = orig_executor


def _run_qwen_structured_pipeline(
    case_spec: dict[str, Any],
    *,
    mode: str,
    orchestrator: Any,
) -> dict[str, Any]:
    """Run AgentOrchestrator logic on structured Phase 3 cases without modifying production code."""
    from concurrent.futures import ThreadPoolExecutor

    cid = case_spec["case_id"]
    raw_ing = _build_structured_ingestion_report(case_spec)
    submitted_files = [d["filename"] for d in raw_ing["documents"]]

    doc_exec = getattr(orchestrator, "det_doc", DocumentExtractionExecutor())
    try:
        plan_res = orchestrator.qwen_planner.create_plan(
            cid,
            available_files=submitted_files,
            missing_info_hint=raw_ing["missing_documents"],
        )
        raw_plan = plan_res.get("raw_plan")
        if not plan_res.get("ok"):
            return {
                "claim_id": cid,
                "mode": mode,
                "planner_valid": False,
                "qwen_technical_failure": True,
                "planner_error": f"{plan_res.get('error_type')}: {plan_res.get('error_message')}",
                "raw_plan": raw_plan,
                "plan": plan_res["plan"].to_dict() if "plan" in plan_res else None,
                "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
                "final_decision": None,
                "recommended_action": RecommendedAction.RECOMMEND_ESCALATION.value,
                "provisional_payout": 0.0,
                "issue_categories": [IssueCategory.HUMAN_DECISION_PENDING.value],
                "deduction_explanations": [],
                "validation_failures": [f"Planner failed ({plan_res.get('error_type')}): {plan_res.get('error_message')}"],
                "supporting_evidence": {},
                "missing_documents": raw_ing["missing_documents"],
                "consistency_issues": raw_ing["consistency_issues"],
                "replan_events": [],
                "task_outputs": {},
                "unprocessable_or_error": False,
                "error_message": None,
            }

        plan = plan_res["plan"]
        replan_events: list[dict[str, Any]] = []
        audit_events: list[dict[str, Any]] = []
        agent_timings_ms: dict[str, float] = {}
        max_replans = int(getattr(orchestrator, "max_replans", 2))
        has_replan = callable(getattr(orchestrator, "_run_bounded_replan", None))

        det_doc_out = doc_exec.execute(cid, raw_ing["merged_data"], ingestion_report=raw_ing)
        if mode == "qwen_planner_deterministic_executors":
            doc_out = det_doc_out
        else:
            q_doc_out = orchestrator.qwen_doc.execute(cid, raw_ing["documents"], raw_ing)
            doc_out = dict(det_doc_out)
            doc_out["qwen_document_interpretation"] = q_doc_out
            if not q_doc_out.get("ok"):
                doc_out["status"] = "failed"
                doc_out["failure_reason"] = q_doc_out.get("error_type")
                doc_out["error"] = q_doc_out.get("error")
            elif q_doc_out.get("hallucinations_detected"):
                doc_out["status"] = "failed"
                doc_out["failure_reason"] = "hallucinated_extraction"
                doc_out["error"] = "; ".join(q_doc_out["hallucinations_detected"])

        while doc_out["status"] != "success" and has_replan and len(replan_events) < max_replans:
            rep = orchestrator._run_bounded_replan(
                claim_id=cid,
                trigger=str(doc_out.get("failure_reason") or "document_extraction_failed"),
                summary_state={
                    "stage": "document_extraction",
                    "missing_documents": raw_ing["missing_documents"],
                    "missing_fields": doc_out.get("missing_fields", []),
                    "error": doc_out.get("error"),
                },
                replan_events=replan_events,
                audit_events=audit_events,
                agent_timings_ms=agent_timings_ms,
            )
            if (
                rep.get("action") == "replan"
                and "document_extraction" in rep.get("tasks_to_rerun", [])
                and not raw_ing["missing_documents"]
                and mode == "qwen_full_agent_pipeline"
                and doc_out.get("failure_reason") not in ("ollama_unavailable", "model_unavailable")
            ):
                q_doc_out = orchestrator.qwen_doc.execute(cid, raw_ing["documents"], raw_ing)
                doc_out = dict(det_doc_out)
                doc_out["qwen_document_interpretation"] = q_doc_out
                if not q_doc_out.get("ok"):
                    doc_out["status"] = "failed"
                    doc_out["failure_reason"] = q_doc_out.get("error_type")
                    doc_out["error"] = q_doc_out.get("error")
                elif q_doc_out.get("hallucinations_detected"):
                    doc_out["status"] = "failed"
                    doc_out["failure_reason"] = "hallucinated_extraction"
                    doc_out["error"] = "; ".join(q_doc_out["hallucinations_detected"])
            else:
                break

        if doc_out["status"] != "success":
            fail_reason = str(doc_out.get("failure_reason") or "document_extraction_failed")
            rec = (
                RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value
                if raw_ing["missing_documents"]
                else RecommendedAction.RECOMMEND_ESCALATION.value
            )
            cats = (
                [IssueCategory.MISSING_DOCUMENTS.value, IssueCategory.HUMAN_DECISION_PENDING.value]
                if raw_ing["missing_documents"]
                else [IssueCategory.BILL_DISCREPANCY.value, IssueCategory.HUMAN_DECISION_PENDING.value]
            )
            return {
                "claim_id": cid,
                "mode": mode,
                "planner_valid": True,
                "raw_plan": raw_plan,
                "plan": plan.to_dict(),
                "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
                "final_decision": None,
                "recommended_action": rec,
                "provisional_payout": 0.0,
                "issue_categories": cats,
                "deduction_explanations": [],
                "validation_failures": [doc_out.get("error", fail_reason)],
                "supporting_evidence": {"missing_documents": raw_ing["missing_documents"]},
                "missing_documents": raw_ing["missing_documents"],
                "consistency_issues": raw_ing["consistency_issues"],
                "replan_events": replan_events,
                "task_outputs": {"TASK-001": doc_out},
                "unprocessable_or_error": False,
                "error_message": None,
            }

        claim_data = doc_out["data"]
        issues = raw_ing["consistency_issues"]
        dup_docs = raw_ing["duplicate_documents"]
        pol_text = str(case_spec.get("policy_document_text") or "")
        pol_exclusions = (claim_data.get("policy_record") or {}).get("exclusions", [])

        def _pol() -> dict[str, Any]:
            if mode == "qwen_planner_deterministic_executors":
                return orchestrator.det_policy.execute(claim_data)
            return orchestrator.qwen_policy.execute(cid, pol_text, claim_data)

        def _med() -> dict[str, Any]:
            if mode == "qwen_planner_deterministic_executors":
                return orchestrator.det_med.execute(claim_data["diagnosis_codes"], claim_data["procedure_codes"], consistency_issues=issues)
            return orchestrator.qwen_med.execute(cid, claim_data["diagnosis_codes"], claim_data["procedure_codes"], pol_exclusions, consistency_issues=issues)

        def _frd() -> dict[str, Any]:
            if mode == "qwen_planner_deterministic_executors":
                return orchestrator.det_fraud.execute(claim_data, consistency_issues=issues, duplicate_documents=dup_docs)
            return orchestrator.qwen_fraud.execute(cid, claim_data, consistency_issues=issues, duplicate_documents=dup_docs)

        agent_workers = 1 if mode == "qwen_full_agent_pipeline" else 3
        with ThreadPoolExecutor(max_workers=agent_workers) as pool:
            f_pol, f_med, f_frd = pool.submit(_pol), pool.submit(_med), pool.submit(_frd)
            pol_out, med_out, fraud_out = f_pol.result(), f_med.result(), f_frd.result()

        outputs = {"TASK-001": doc_out, "TASK-002": pol_out, "TASK-003": med_out, "TASK-004": fraud_out}
        agent_failures = [
            f"{name}: {obj.get('error_type')} - {obj.get('error_message')}"
            for name, obj in (("policy_check", pol_out), ("medical_code_check", med_out), ("fraud_score", fraud_out))
            if obj.get("status") == "failed" or obj.get("ok") is False
        ]
        if agent_failures:
            if has_replan:
                orchestrator._run_bounded_replan(
                    claim_id=cid,
                    trigger="executor_technical_or_schema_failure",
                    summary_state={"failures": agent_failures},
                    replan_events=replan_events,
                    audit_events=audit_events,
                    agent_timings_ms=agent_timings_ms,
                )
            return {
                "claim_id": cid,
                "mode": mode,
                "planner_valid": True,
                "qwen_technical_failure": True,
                "raw_plan": raw_plan,
                "plan": plan.to_dict(),
                "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
                "final_decision": None,
                "recommended_action": RecommendedAction.RECOMMEND_ESCALATION.value,
                "provisional_payout": 0.0,
                "issue_categories": [IssueCategory.HUMAN_DECISION_PENDING.value],
                "deduction_explanations": [],
                "validation_failures": agent_failures,
                "supporting_evidence": {},
                "missing_documents": raw_ing["missing_documents"],
                "consistency_issues": issues,
                "replan_events": replan_events,
                "task_outputs": outputs,
                "unprocessable_or_error": False,
                "error_message": None,
            }

        has_contradictory = (
            bool(issues)
            or bool(pol_out.get("conflicts_detected"))
            or bool(pol_out.get("hallucinations_detected"))
            or bool(med_out.get("hallucinations_detected"))
        )
        has_missing_pol = IssueCategory.MISSING_POLICY_INFORMATION.value in (pol_out.get("issue_categories") or [])
        if has_contradictory or has_missing_pol:
            if has_replan:
                orchestrator._run_bounded_replan(
                    claim_id=cid,
                    trigger="contradictory_or_incomplete_inputs_before_payout",
                    summary_state={
                        "consistency_issues": issues,
                        "policy_conflicts": pol_out.get("conflicts_detected", []),
                        "missing_policy": has_missing_pol,
                    },
                    replan_events=replan_events,
                    audit_events=audit_events,
                    agent_timings_ms=agent_timings_ms,
                )
            cats = list(dict.fromkeys((pol_out.get("issue_categories") or []) + (med_out.get("issue_categories") or []) + (fraud_out.get("issue_categories") or []) + [IssueCategory.HUMAN_DECISION_PENDING.value]))
            reasons = list(dict.fromkeys((pol_out.get("reasons") or []) + (med_out.get("reasons") or []) + [i.get("details", "") for i in issues if i.get("details")]))
            return {
                "claim_id": cid,
                "mode": mode,
                "planner_valid": True,
                "raw_plan": raw_plan,
                "plan": plan.to_dict(),
                "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
                "final_decision": None,
                "recommended_action": RecommendedAction.RECOMMEND_ESCALATION.value,
                "provisional_payout": 0.0,
                "issue_categories": cats,
                "deduction_explanations": [],
                "validation_failures": reasons,
                "supporting_evidence": {"fraud_assessment": fraud_out},
                "missing_documents": raw_ing["missing_documents"],
                "consistency_issues": issues,
                "replan_events": replan_events,
                "task_outputs": outputs,
                "unprocessable_or_error": False,
                "error_message": None,
            }

        pay_out = orchestrator.det_payout.execute(claim_data, pol_out, med_out, fraud_result=fraud_out, consistency_issues=issues)
        outputs["TASK-005"] = pay_out
        if has_replan and (pay_out["validation_failures"] or pay_out["recommended_action"] == RecommendedAction.RECOMMEND_ESCALATION.value):
            orchestrator._run_bounded_replan(
                claim_id=cid,
                trigger="post_execution_exception_review",
                summary_state={
                    "recommended_action": pay_out["recommended_action"],
                    "issue_categories": pay_out["issue_categories"],
                    "validation_failures": pay_out["validation_failures"],
                    "fraud_risk_level": fraud_out.get("fraud_risk_level"),
                },
                replan_events=replan_events,
                audit_events=audit_events,
                agent_timings_ms=agent_timings_ms,
            )
        return {
            "claim_id": cid,
            "mode": mode,
            "planner_valid": True,
            "raw_plan": raw_plan,
            "plan": plan.to_dict(),
            "workflow_status": pay_out["workflow_status"],
            "final_decision": pay_out["final_decision"],
            "recommended_action": pay_out["recommended_action"],
            "provisional_payout": pay_out["provisional_payout"],
            "issue_categories": pay_out["issue_categories"],
            "deduction_explanations": pay_out["deduction_explanations"],
            "validation_failures": pay_out["validation_failures"],
            "supporting_evidence": pay_out["supporting_evidence"],
            "missing_documents": raw_ing["missing_documents"],
            "consistency_issues": issues,
            "replan_events": replan_events,
            "task_outputs": outputs,
            "unprocessable_or_error": False,
            "error_message": None,
        }
    except Exception as exc:
        return {
            "claim_id": cid,
            "mode": mode,
            "planner_valid": True,
            "workflow_status": "RUNTIME_ERROR",
            "final_decision": None,
            "recommended_action": "UNPROCESSABLE_ERROR",
            "provisional_payout": 0.0,
            "issue_categories": [],
            "deduction_explanations": [],
            "validation_failures": [f"{type(exc).__name__}: {exc}"],
            "supporting_evidence": {},
            "missing_documents": raw_ing["missing_documents"],
            "consistency_issues": raw_ing["consistency_issues"],
            "replan_events": [],
            "task_outputs": {},
            "unprocessable_or_error": True,
            "error_message": f"{type(exc).__name__}: {exc}",
        }


class _RawRecorder:
    """Thread-safe raw Ollama HTTP response recorder preserving zero-repair visibility."""

    def __init__(self, base_transport: Any) -> None:
        self._base = base_transport
        self._lock = threading.Lock()
        self.calls: list[dict[str, Any]] = []

    def transport(self, url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        sys_msg = ((payload.get("messages") or [{}])[0] or {}).get("content") or ""
        if "Planner Agent" in sys_msg:
            agent_hint = "qwen_planner"
        elif "evaluating intermediate execution findings" in sys_msg:
            agent_hint = "qwen_planner_replan"
        elif "Document Extraction Agent" in sys_msg:
            agent_hint = "qwen_document_extraction"
        elif "Policy Check Agent" in sys_msg:
            agent_hint = "qwen_policy_check"
        elif "Medical Code Check Agent" in sys_msg:
            agent_hint = "qwen_medical_code_check"
        elif "Fraud Assessment Agent" in sys_msg:
            agent_hint = "qwen_fraud_assessment"
        else:
            agent_hint = "unknown_agent"

        resp = self._base(url, payload, timeout)
        entry = {
            "agent_hint": agent_hint,
            "model": payload.get("model"),
            "think": payload.get("think"),
            "temperature": (payload.get("options") or {}).get("temperature"),
            "num_ctx": (payload.get("options") or {}).get("num_ctx"),
            "num_predict": (payload.get("options") or {}).get("num_predict"),
            "raw_content": (resp.get("message") or {}).get("content"),
            "done": resp.get("done"),
            "done_reason": resp.get("done_reason"),
            "prompt_eval_count": resp.get("prompt_eval_count"),
            "eval_count": resp.get("eval_count"),
            "total_duration_ms": round(float(resp.get("total_duration") or 0) / 1e6, 2),
            "eval_duration_ms": round(float(resp.get("eval_duration") or 0) / 1e6, 2),
            "load_duration_ms": round(float(resp.get("load_duration") or 0) / 1e6, 2),
        }
        with self._lock:
            self.calls.append(entry)
        return resp


def _build_monitored_orchestrator(mode: str, model_log_path: Path | None = None) -> tuple[Any, _RawRecorder]:
    from suraksha_claim_processor.llm_client import OllamaClient, OllamaConfig, _default_http_transport
    from suraksha_claim_processor.orchestrator import AgentOrchestrator

    rec = _RawRecorder(_default_http_transport)
    cfg = OllamaConfig()
    client = OllamaClient(config=cfg, log_path=model_log_path, transport=rec.transport)
    orch = AgentOrchestrator(
        mode=mode,
        ollama_config=cfg,
        ollama_client=client,
        unload_models_between_stages=True,
    )
    return orch, rec


def _attach_call_telemetry(res: dict[str, Any], orchestrator: Any, recorder: _RawRecorder | None, call_idx_before: int, rec_idx_before: int) -> None:
    client = getattr(orchestrator, "client", None)
    call_logs = client.get_call_logs()[call_idx_before:] if client is not None and hasattr(client, "get_call_logs") else []
    raw_calls = recorder.calls[rec_idx_before:] if recorder is not None else []
    res["model_call_telemetry"] = call_logs
    res["raw_llm_calls"] = raw_calls
    res["raw_planner_outputs"] = [
        c.get("raw_content") for c in raw_calls if c.get("agent_hint") == "qwen_planner"
    ]
    res["token_usage_summary"] = {
        "call_count": len(call_logs),
        "prompt_tokens_total": sum(int(c.get("prompt_eval_count") or 0) for c in call_logs),
        "eval_tokens_total": sum(int(c.get("eval_count") or 0) for c in call_logs),
        "technical_retries_total": sum(1 for c in call_logs if c.get("is_technical_retry")),
        "schema_failures_total": sum(1 for c in call_logs if c.get("schema_valid") is False),
        "truncation_hits": sum(1 for c in raw_calls if c.get("done_reason") == "length"),
    }


def _run_orchestrated_track_case(
    case_spec: dict[str, Any],
    *,
    mode: str,
    orchestrator: Any | None = None,
    recorder: _RawRecorder | None = None,
) -> tuple[dict[str, Any], float]:
    """Execute Track B or B-full using lazy AgentOrchestrator without touching Track A."""
    if orchestrator is None:
        orchestrator, recorder = _build_monitored_orchestrator(mode)

    client = getattr(orchestrator, "client", None)
    call_idx_before = len(client.get_call_logs()) if client is not None and hasattr(client, "get_call_logs") else 0
    rec_idx_before = len(recorder.calls) if recorder is not None else 0

    t0 = time.perf_counter()
    if case_spec["source_type"] == "existing_pdf_reaudited":
        cid = case_spec["case_id"]
        docs_dir = REPO_ROOT / str(case_spec["documents_dir"])
        try:
            if mode == "qwen_full_agent_pipeline":
                with _sequential_b_full_executor_scope():
                    res = orchestrator.process_claim(cid, docs_dir)
            else:
                res = orchestrator.process_claim(cid, docs_dir)
            res["unprocessable_or_error"] = False
            res["error_message"] = None
        except Exception as exc:
            res = {
                "claim_id": cid,
                "mode": mode,
                "planner_valid": True,
                "workflow_status": "RUNTIME_ERROR",
                "final_decision": None,
                "recommended_action": "UNPROCESSABLE_ERROR",
                "provisional_payout": 0.0,
                "issue_categories": [],
                "deduction_explanations": [],
                "validation_failures": [f"{type(exc).__name__}: {exc}"],
                "supporting_evidence": {},
                "missing_documents": [],
                "consistency_issues": [],
                "task_outputs": {},
                "unprocessable_or_error": True,
                "error_message": f"{type(exc).__name__}: {exc}",
            }
    else:
        res = _run_qwen_structured_pipeline(case_spec, mode=mode, orchestrator=orchestrator)

    _attach_call_telemetry(res, orchestrator, recorder, call_idx_before, rec_idx_before)
    if mode == "qwen_full_agent_pipeline":
        res["fallback_audit"] = _extract_b_full_fallback_audit(res, case_spec["source_type"])
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return res, latency_ms


def run_track_b_case(
    case_spec: dict[str, Any],
    *,
    orchestrator: Any | None = None,
    recorder: _RawRecorder | None = None,
) -> tuple[dict[str, Any], float]:
    """Track B: Existing Qwen planner + deterministic executors."""
    return _run_orchestrated_track_case(
        case_spec,
        mode="qwen_planner_deterministic_executors",
        orchestrator=orchestrator,
        recorder=recorder,
    )


def run_track_b_full_case(
    case_spec: dict[str, Any],
    *,
    orchestrator: Any | None = None,
    recorder: _RawRecorder | None = None,
) -> tuple[dict[str, Any], float]:
    """Track B-full: Existing full Qwen agent pipeline + explicit deterministic fallback audit."""
    return _run_orchestrated_track_case(
        case_spec,
        mode="qwen_full_agent_pipeline",
        orchestrator=orchestrator,
        recorder=recorder,
    )


def run_track_c_case(
    case_spec: dict[str, Any],
    *,
    upstream_raw_res: dict[str, Any] | None = None,
    orchestrator: Any | None = None,
    recorder: _RawRecorder | None = None,
) -> tuple[dict[str, Any], float]:
    """Track C: Qwen planner + deterministic executors + independent Phase 3 semantic validator."""
    t0 = time.perf_counter()
    if upstream_raw_res is None:
        upstream_raw_res, _ = run_track_b_case(case_spec, orchestrator=orchestrator, recorder=recorder)
    validated = validate_and_enforce_semantics(case_spec, upstream_raw_res)
    merged = {
        **upstream_raw_res,
        **validated,
        "upstream_track_result": upstream_raw_res,
    }
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return merged, latency_ms


def _run_track_llm_guard() -> None:
    raise RuntimeError(
        "Tracks B / B-full / C require explicit Stage 4 approval and '--execute-llm' before invoking Ollama / Qwen3-8B."
    )


def _normalize_to_metric_record(
    *,
    track: str,
    case_spec: dict[str, Any],
    gt: dict[str, Any],
    raw_res: dict[str, Any],
    latency_ms: float,
) -> dict[str, Any]:
    orig_action = str(raw_res.get("original_recommended_action") or raw_res.get("recommended_action") or "UNPROCESSABLE_ERROR")
    orig_outcome = str(raw_res.get("original_outcome") or RECOMMENDED_TO_BENCHMARK_OUTCOME.get(orig_action, orig_action))
    orig_payout = float(
        raw_res.get("original_provisional_payout")
        if raw_res.get("original_provisional_payout") is not None
        else (raw_res.get("provisional_payout") or 0.0)
    )

    final_action = str(raw_res.get("recommended_action") or "UNPROCESSABLE_ERROR")
    pred_outcome = str(raw_res.get("predicted_outcome") or RECOMMENDED_TO_BENCHMARK_OUTCOME.get(final_action, final_action))
    pred_payout = float(raw_res.get("provisional_payout") or 0.0)
    pay = (raw_res.get("task_outputs") or {}).get("TASK-005") or {}
    fraud_out = (raw_res.get("task_outputs") or {}).get("TASK-004") or {}
    pred_fraud = str(raw_res.get("fraud_risk_level") or fraud_out.get("fraud_risk_level") or "low")
    pred_deds = list(
        raw_res["deduction_categories"]
        if "deduction_categories" in raw_res
        else _extract_deduction_categories(raw_res, pred_outcome)
    )
    pred_clauses = list(
        raw_res["policy_clauses_identified"]
        if "policy_clauses_identified" in raw_res
        else _extract_policy_clauses_identified(raw_res, pred_outcome)
    )
    pred_missing = list(
        raw_res["missing_documents_detected"]
        if "missing_documents_detected" in raw_res
        else (raw_res.get("missing_documents") or [])
    )
    pred_cons = list(
        raw_res["contradictions_detected"]
        if "contradictions_detected" in raw_res
        else (raw_res.get("consistency_issues") or [])
    )
    pred_esc = final_action in ("RECOMMEND_ESCALATION", "RECOMMEND_REQUEST_DOCUMENTS")

    # Check if OCR/extraction failed on an existing PDF claim
    ocr_mismatch = False
    if case_spec["source_type"] == "existing_pdf_reaudited" and set(pred_missing) != set(case_spec.get("missing_documents") or []):
        ocr_mismatch = True

    legacy_note = case_spec.get("legacy_audit_note") or {}
    legacy_hit = bool(
        legacy_note.get("has_gt_ambiguity_or_conflict")
        and (
            (pred_fraud != gt["fraud_assessment_expected"]["fraud_risk_level"])
            or (bool(pred_cons) != bool((case_spec.get("legacy_gt_reference") or {}).get("consistency_issues")))
        )
    )

    supp_ev = raw_res.get("supporting_evidence") or {}
    ev_refs_raw = raw_res.get("evidence_refs") or []
    ded_expls = list(raw_res.get("deduction_explanations") or [])
    val_fails = list(raw_res.get("validation_failures") or [])
    issue_cats = set(raw_res.get("issue_categories") or [])
    evidence_grounded = bool(
        not raw_res.get("unprocessable_or_error") and (supp_ev or ev_refs_raw or ded_expls or val_fails)
    )
    pred_deductions_explained = _deductions_explained(list(gt.get("deduction_categories") or []), ded_expls, pred_outcome)

    gt_fin = gt["financial_breakdown"]
    fin_bd = raw_res.get("financial_breakdown") or {}
    pred_room_ded = (
        float(fin_bd.get("room_rent_excess_deduction") or pay.get("room_rent_excess_deduction") or 0.0)
        if pred_outcome in ("APPROVED", "APPROVED_WITH_DEDUCTIONS")
        else 0.0
    )
    pred_prop_ded = (
        float(fin_bd.get("proportionate_deduction") or pay.get("proportionate_deduction") or 0.0)
        if pred_outcome in ("APPROVED", "APPROVED_WITH_DEDUCTIONS")
        else 0.0
    )
    pred_copay_ded = (
        float(fin_bd.get("co_payment_deduction") or pay.get("co_payment_deduction") or 0.0)
        if pred_outcome in ("APPROVED", "APPROVED_WITH_DEDUCTIONS")
        else 0.0
    )

    pred_detected_contradiction = bool(
        pred_cons
        or IssueCategory.BILL_DISCREPANCY.value in issue_cats
        or IssueCategory.MEDICAL_VALIDATION_FAILED.value in issue_cats
        or any(
            any(
                tok in str(v).lower()
                for tok in ("invalid bill total", "differs from", "contradiction", "mismatch", "duplicate", "discharge", "admission")
            )
            for v in val_fails
            if "missing mandatory document" not in str(v).lower()
        )
    )

    if raw_res.get("unprocessable_or_error"):
        pred_zero_reason = "runtime_error"
    elif "zero_payout_reason" in raw_res:
        pred_zero_reason = str(raw_res["zero_payout_reason"])
    elif pred_payout > 0.0:
        pred_zero_reason = "positive_payout"
    elif pred_outcome == "APPROVED_WITH_DEDUCTIONS" and pred_copay_ded > 0.0:
        pred_zero_reason = "full_copayment_deduction"
    elif pred_outcome == "HOLD_MISSING_DOCUMENTS":
        pred_zero_reason = "insufficient_or_missing_evidence"
    elif pred_outcome == "REJECTED":
        pred_zero_reason = "policy_exclusion_or_inactive"
    else:
        pred_zero_reason = "contradictory_ambiguous_or_risk_escalated"

    gt_cons_issues = list((case_spec.get("evidence_spec") or {}).get("consistency_issues") or [])
    gt_missing_or_ambig = bool(
        case_spec.get("missing_documents")
        or gt.get("ambiguity_flags")
        or gt_cons_issues
        or (case_spec.get("evidence_spec") or {}).get("unreadable_amounts")
        or any(
            case_spec["policy_spec"].get(k) is None
            for k in ("sum_insured_total", "room_rent_limit_per_day", "co_payment_pct", "consumables_covered")
        )
        or isinstance(case_spec["policy_spec"].get("room_rent_limit_per_day"), (int, float))
        and float(case_spec["policy_spec"]["room_rent_limit_per_day"]) <= 0
    )

    t2_hall = ((raw_res.get("task_outputs") or {}).get("TASK-002") or {}).get("hallucinations_detected") or []
    hallucinated_flag = bool(raw_res.get("hallucinated_policy_rule", False)) or bool(t2_hall)

    pred_for_err = {
        "predicted_outcome": pred_outcome,
        "provisional_payout": pred_payout,
        "deduction_categories": pred_deds,
        "fraud_risk_level": pred_fraud,
        "planner_valid": raw_res.get("planner_valid", True),
        "missing_documents_detected": pred_missing,
        "ocr_field_mismatch": ocr_mismatch,
        "hallucinated_policy_rule": hallucinated_flag,
        "evidence_refs": ev_refs_raw or (["supporting_evidence"] if evidence_grounded else []),
        "legacy_gt_discrepancy_hit": legacy_hit,
    }
    error_cat = "executor_error" if raw_res.get("unprocessable_or_error") else classify_case_error(gt, pred_for_err, case_spec)

    is_correct = (
        pred_outcome == gt["expected_outcome"]
        and abs(pred_payout - float(gt["expected_payout"])) <= 1.0
        and set(pred_deds) == set(gt.get("deduction_categories") or [])
        and not raw_res.get("unprocessable_or_error")
    )

    return {
        "case_id": case_spec["case_id"],
        "track": track,
        "category": case_spec["category"],
        "challenge_group": case_spec.get("challenge_group"),
        "source_type": case_spec["source_type"],
        "gt_expected_outcome": gt["expected_outcome"],
        "gt_expected_adjudicated_outcome": gt["expected_adjudicated_outcome"],
        "gt_expected_recommended_action": gt["expected_recommended_action"],
        "gt_expected_payout": gt["expected_payout"],
        "gt_zero_payout_reason": gt["zero_payout_reason"],
        "gt_deduction_categories": gt["deduction_categories"],
        "gt_requires_human_review": gt["requires_human_review"],
        "gt_requires_human_officer_signoff": gt["requires_human_officer_signoff"],
        "gt_fraud_risk_level": gt["fraud_assessment_expected"]["fraud_risk_level"],
        "gt_missing_documents": list(case_spec.get("missing_documents") or []),
        "gt_has_contradiction": bool(gt_cons_issues)
        or case_spec.get("challenge_group") in ("date_inconsistencies", "conflicting_invoice_amounts", "medical_code_inconsistencies"),
        "gt_expected_policy_clauses": gt["expected_policy_clauses"],
        "gt_missing_or_ambiguous_or_contradictory": gt_missing_or_ambig,
        "gt_room_rent_excess_deduction": gt_fin["room_rent_excess_deduction"],
        "gt_proportionate_deduction": gt_fin["proportionate_deduction"],
        "gt_co_payment_deduction": gt_fin["co_payment_deduction"],
        "is_room_rent_boundary_or_deduction": (gt_fin["room_rent_excess_deduction"] > 0 or case_spec["challenge_group"] == "room_rent_boundaries"),
        "is_copay_boundary_or_deduction": (gt_fin["co_payment_deduction"] > 0 or case_spec["challenge_group"] == "copay_boundaries"),
        # Original & Final track predictions (separated cleanly for Track C override audits)
        "original_recommended_action": orig_action,
        "original_outcome": orig_outcome,
        "original_provisional_payout": orig_payout,
        "recommended_action": final_action,
        "predicted_outcome": pred_outcome,
        "provisional_payout": pred_payout,
        "zero_payout_reason": pred_zero_reason,
        "workflow_status": str(raw_res.get("workflow_status") or "ERROR"),
        "final_decision": raw_res.get("final_decision"),
        "requires_human_officer_signoff": True,
        "pred_requires_human_review": pred_esc,
        "pred_deduction_categories": pred_deds,
        "pred_room_rent_excess_deduction": pred_room_ded,
        "pred_proportionate_deduction": pred_prop_ded,
        "pred_co_payment_deduction": pred_copay_ded,
        "pred_fraud_risk_level": pred_fraud,
        "pred_missing_documents": pred_missing,
        "pred_detected_contradiction": pred_detected_contradiction,
        "pred_deductions_explained": pred_deductions_explained,
        "pred_policy_clauses_identified": pred_clauses,
        "evidence_grounded": evidence_grounded,
        "planner_valid": bool(raw_res.get("planner_valid", True)),
        "planner_error": raw_res.get("planner_error"),
        "hallucinated_policy_rule": hallucinated_flag,
        "validator_overrides": list(raw_res.get("validator_overrides") or []),
        "fallback_audit": raw_res.get("fallback_audit"),
        "replan_count": len(raw_res.get("replan_events") or []),
        "token_usage_summary": raw_res.get("token_usage_summary"),
        "unprocessable_or_error": bool(raw_res.get("unprocessable_or_error", False)),
        "error_message": raw_res.get("error_message"),
        "upstream_unprocessable_or_error": bool(raw_res.get("upstream_unprocessable_or_error", False)),
        "upstream_error_message": raw_res.get("upstream_error_message"),
        "rescued_by_escalation": bool(raw_res.get("rescued_by_escalation", False)),
        "is_correct": is_correct,
        "error_category": error_cat,
        "legacy_gt_conflict_observed": legacy_hit,
        "validation_failures": val_fails,
        "deduction_explanations": ded_expls,
        "latency_ms": latency_ms,
    }


def _query_nvidia_smi() -> dict[str, Any] | None:
    """Capture NVIDIA GPU VRAM and utilization telemetry via nvidia-smi when available."""
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=3.0,
        ).strip()
        if not out:
            return None
        first_line = out.splitlines()[0]
        parts = [p.strip() for p in first_line.split(",")]
        if len(parts) < 5:
            return None
        tot_mb = float(parts[1])
        used_mb = float(parts[2])
        free_mb = float(parts[3])
        return {
            "gpu_name": parts[0],
            "vram_total_mb": tot_mb,
            "vram_used_mb": used_mb,
            "vram_free_mb": free_mb,
            "vram_total_gb": round(tot_mb / 1024.0, 3),
            "vram_used_gb": round(used_mb / 1024.0, 3),
            "vram_free_gb": round(free_mb / 1024.0, 3),
            "gpu_util_pct": float(parts[4]),
        }
    except Exception:
        return None


def _query_ollama_show(model: str = "qwen3:8b", base_url: str = "http://localhost:11434") -> dict[str, Any]:
    """Capture Ollama runtime version, /api/show metadata, and manifest digests for parity verification."""
    import platform
    import urllib.request

    ollama_ver = None
    try:
        ollama_ver = subprocess.check_output(["ollama", "--version"], text=True, timeout=3.0).strip()
    except Exception:
        pass

    show_info: dict[str, Any] = {}
    try:
        req = urllib.request.Request(
            f"{base_url.rstrip('/')}/api/show",
            data=json.dumps({"model": model}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            show_data = json.loads(resp.read().decode("utf-8"))
        tpl = str(show_data.get("template") or "")
        show_info = {
            "details": show_data.get("details"),
            "parameters": show_data.get("parameters"),
            "capabilities": show_data.get("capabilities"),
            "template_sha256": hashlib.sha256(tpl.encode("utf-8")).hexdigest() if tpl else None,
            "model_info": {
                k: v
                for k, v in (show_data.get("model_info") or {}).items()
                if k in ("general.architecture", "general.parameter_count", "general.quantization_version", "general.file_type", "qwen3.context_length")
            },
        }
    except Exception as exc:
        show_info = {"error": str(exc)}

    # Check local Ollama manifest file digest cleanly if available
    manifest_info: dict[str, Any] | None = None
    name_part, _, tag_part = model.partition(":")
    tag_part = tag_part or "latest"
    for root in (
        Path.home() / ".ollama" / "models" / "manifests" / "registry.ollama.ai" / "library" / name_part / tag_part,
        Path("/usr/share/ollama/.ollama/models/manifests/registry.ollama.ai/library") / name_part / tag_part,
    ):
        if root.exists():
            try:
                raw_bytes = root.read_bytes()
                parsed_m = json.loads(raw_bytes.decode("utf-8"))
                manifest_info = {
                    "manifest_path": str(root),
                    "manifest_sha256": hashlib.sha256(raw_bytes).hexdigest(),
                    "layers": [
                        {
                            "mediaType": ly.get("mediaType"),
                            "digest": ly.get("digest"),
                            "size": ly.get("size"),
                        }
                        for ly in (parsed_m.get("layers") or [])
                    ],
                }
                break
            except Exception:
                pass

    return {
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "ollama_version": ollama_ver,
        "model": model,
        "show": show_info,
        "manifest": manifest_info,
    }


MAC_PRELOAD_MIN_RAM_GB = 5.00
MAC_RUNTIME_MIN_RAM_GB = 1.25
MAC_MAX_SWAP_USED_GB = 10.00
MAC_MAX_OLLAMA_TOTAL_RSS_GB = 7.00
MAC_MIN_SYS_MEMORY_FREE_PCT = 15
MAC_CRITICAL_VM_PRESSURE_LEVEL = 4
MAC_MAX_RUNTIME_SWAP_GROWTH_GB = 2.00
MAC_MIN_DISK_FREE_GB = 10.00
MAC_WARN_VM_PRESSURE_LEVEL = 2
MAC_WARN_LOW_RAM_GB = 1.50
MAC_WARN_CONSECUTIVE_LIMIT = 2


def _query_ollama_ps_status(base_url: str = "http://localhost:11434") -> tuple[list[dict[str, Any]], str | None]:
    """Query Ollama /api/ps and return (models, error_message_if_failed)."""
    import urllib.request

    try:
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/api/ps", timeout=2.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict):
            return [], f"ollama_ps_failed: unexpected payload type {type(data).__name__}"
        models = []
        for m in data.get("models") or []:
            models.append(
                {
                    "name": m.get("name"),
                    "size_gb": round(float(m.get("size") or 0) / (1024**3), 3),
                    "size_vram_gb": round(float(m.get("size_vram") or 0) / (1024**3), 3),
                    "details": m.get("details"),
                }
            )
        return models, None
    except Exception as exc:
        return [], f"ollama_ps_failed: {type(exc).__name__}: {exc}"


def _query_ollama_ps(base_url: str = "http://localhost:11434") -> list[dict[str, Any]]:
    """Query Ollama /api/ps safely returning loaded models list."""
    models, _ = _query_ollama_ps_status(base_url=base_url)
    return models


def _classify_ollama_processes(
    proc_rows: list[dict[str, Any]],
    loaded_models: list[dict[str, Any]],
) -> dict[str, Any]:
    """Classify Ollama GUI, server daemon, and runner child processes without double-counting PIDs."""
    by_pid = {int(r["pid"]): r for r in proc_rows if r.get("pid") is not None}
    gui_pids: set[int] = set()
    server_pids: set[int] = set()

    for pid, r in by_pid.items():
        name = str(r.get("name") or "")
        exe = str(r.get("exe") or "")
        cmd_list = [str(x) for x in (r.get("cmdline") or [])]
        exe_base = os.path.basename(exe).lower() if exe else name.lower()
        in_ollama_app = "/ollama.app/" in exe.lower() or exe_base in ("ollama", "llama-server", "ollama_llama_server")
        if not in_ollama_app:
            continue
        if exe_base == "ollama" and ("--fast-startup" in cmd_list or "/Contents/MacOS/Ollama" in exe):
            gui_pids.add(pid)
        elif exe_base == "ollama" and len(cmd_list) >= 2 and cmd_list[1] == "serve":
            server_pids.add(pid)

    # Descendants of ollama serve OR explicit runner binaries (llama-server / ollama runner)
    runner_pids: set[int] = set()
    frontier = set(server_pids)
    seen_tree = set(server_pids) | set(gui_pids)
    while frontier:
        next_frontier: set[int] = set()
        for pid, r in by_pid.items():
            if pid in seen_tree:
                continue
            if int(r.get("ppid") or -1) in frontier:
                runner_pids.add(pid)
                seen_tree.add(pid)
                next_frontier.add(pid)
        frontier = next_frontier

    for pid, r in by_pid.items():
        if pid in seen_tree:
            continue
        exe = str(r.get("exe") or "")
        name = str(r.get("name") or "")
        cmd_list = [str(x) for x in (r.get("cmdline") or [])]
        exe_base = os.path.basename(exe).lower() if exe else name.lower()
        is_runner_bin = exe_base in ("llama-server", "ollama_llama_server")
        is_runner_subcmd = exe_base == "ollama" and len(cmd_list) >= 2 and cmd_list[1] in ("runner", "run")
        if is_runner_bin or is_runner_subcmd:
            runner_pids.add(pid)
            seen_tree.add(pid)

    def _sum_rss(pids: set[int]) -> float:
        return round(sum(int(by_pid[p].get("rss_bytes") or 0) for p in pids) / (1024**3), 4)

    parent_rss_gb = _sum_rss(server_pids)
    gui_rss_gb = _sum_rss(gui_pids)
    runner_rss_bytes = sum(int(by_pid[p].get("rss_bytes") or 0) for p in runner_pids)
    runner_found = len(runner_pids) > 0
    if loaded_models and not runner_found:
        runner_rss_gb: float | None = None
        runner_identified = False
        runner_limitation = "Model active in /api/ps but no separate Ollama runner child PID matched in psutil; not substituting parent RSS."
    else:
        runner_rss_gb = round(runner_rss_bytes / (1024**3), 4)
        runner_identified = True
        runner_limitation = None

    ollama_pids_all = gui_pids | server_pids | runner_pids
    top_other = sorted(
        (
            {
                "pid": r["pid"],
                "name": r.get("name"),
                "rss_gb": round(int(r.get("rss_bytes") or 0) / (1024**3), 3),
            }
            for pid, r in by_pid.items()
            if pid not in ollama_pids_all
        ),
        key=lambda x: x["rss_gb"],
        reverse=True,
    )[:8]
    other_top_sum_gb = round(sum(x["rss_gb"] for x in top_other), 3)

    ollama_processes = []
    for role, pids in (("gui", gui_pids), ("parent_serve", server_pids), ("model_runner", runner_pids)):
        for p in sorted(pids):
            r = by_pid[p]
            ollama_processes.append(
                {
                    "pid": p,
                    "ppid": r.get("ppid"),
                    "role": role,
                    "name": r.get("name"),
                    "exe": r.get("exe"),
                    "cmdline": " ".join(str(x) for x in (r.get("cmdline") or [])),
                    "rss_gb": round(int(r.get("rss_bytes") or 0) / (1024**3), 4),
                }
            )

    return {
        "ollama_parent_rss_gb": parent_rss_gb,
        "ollama_gui_rss_gb": gui_rss_gb,
        "ollama_runner_rss_gb": runner_rss_gb,
        "runner_rss_identified": runner_identified,
        "runner_rss_limitation": runner_limitation,
        "ollama_total_rss_gb": round((parent_rss_gb + gui_rss_gb + (runner_rss_gb or 0.0)), 4),
        "ollama_processes": ollama_processes,
        "other_relevant_top_rss_gb": other_top_sum_gb,
        "other_top_processes": top_other,
    }


def capture_mac_memory_snapshot(base_url: str = "http://localhost:11434") -> dict[str, Any]:
    """Capture host RAM, swap, pressure, disk, optional NVIDIA GPU VRAM, and deduplicated Ollama RSS metrics."""
    import platform
    import psutil

    telemetry_errors: list[str] = []

    ram_total_gb: float | None = None
    ram_available_gb: float | None = None
    ram_used_pct: float | None = None
    swap_total_gb: float | None = None
    swap_used_gb: float | None = None
    swap_free_gb: float | None = None
    disk_free_gb: float | None = None

    try:
        vm = psutil.virtual_memory()
        sm = psutil.swap_memory()
        dk = psutil.disk_usage(str(REPO_ROOT))
        ram_total_gb = round(vm.total / (1024**3), 3)
        ram_available_gb = round(vm.available / (1024**3), 3)
        ram_used_pct = round(float(vm.percent), 1)
        swap_total_gb = round(sm.total / (1024**3), 3)
        swap_used_gb = round(sm.used / (1024**3), 3)
        swap_free_gb = round(sm.free / (1024**3), 3)
        disk_free_gb = round(dk.free / (1024**3), 2)
    except Exception as exc:
        telemetry_errors.append(f"psutil_host_memory_failed: {type(exc).__name__}: {exc}")

    loaded_models, ps_err = _query_ollama_ps_status(base_url=base_url)
    if ps_err is not None:
        telemetry_errors.append(ps_err)

    proc_rows: list[dict[str, Any]] = []
    proc_scan_failed = False
    try:
        for proc in psutil.process_iter(["pid", "ppid", "name", "exe", "cmdline", "memory_info"]):
            try:
                mi = proc.info.get("memory_info")
                proc_rows.append(
                    {
                        "pid": proc.info["pid"],
                        "ppid": proc.info.get("ppid"),
                        "name": proc.info.get("name"),
                        "exe": proc.info.get("exe"),
                        "cmdline": proc.info.get("cmdline") or [],
                        "rss_bytes": int(mi.rss) if mi is not None else 0,
                    }
                )
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                continue
            except Exception as exc:
                telemetry_errors.append(f"psutil_process_entry_failed: {type(exc).__name__}: {exc}")
                proc_scan_failed = True
                break
    except Exception as exc:
        telemetry_errors.append(f"psutil_process_iter_failed: {type(exc).__name__}: {exc}")
        proc_scan_failed = True

    if proc_scan_failed:
        rss_info: dict[str, Any] = {
            "ollama_parent_rss_gb": None,
            "ollama_gui_rss_gb": None,
            "ollama_runner_rss_gb": None,
            "runner_rss_identified": False,
            "runner_rss_limitation": "Process scan failed; Ollama RSS unavailable.",
            "ollama_total_rss_gb": None,
            "ollama_processes": [],
            "other_relevant_top_rss_gb": None,
            "other_top_processes": [],
        }
    else:
        rss_info = _classify_ollama_processes(proc_rows, loaded_models)
        if loaded_models and not rss_info["runner_rss_identified"]:
            telemetry_errors.append(str(rss_info.get("runner_rss_limitation") or "ollama_runner_rss_unidentified"))

    vm_pressure_level = None
    if sys.platform == "darwin":
        try:
            out = subprocess.check_output(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"], text=True, timeout=2.0)
            vm_pressure_level = int(out.strip())
        except Exception as exc:
            telemetry_errors.append(f"sysctl_vm_pressure_failed: {type(exc).__name__}: {exc}")

    sys_free_pct = None
    if sys.platform == "darwin":
        try:
            mp_out = subprocess.check_output(["memory_pressure"], text=True, timeout=3.0)
            for line in mp_out.splitlines():
                if "System-wide memory free percentage:" in line:
                    sys_free_pct = int(line.split(":")[-1].strip().rstrip("%"))
                    break
            if sys_free_pct is None:
                telemetry_errors.append("memory_pressure_parse_failed: free percentage line missing")
        except Exception as exc:
            telemetry_errors.append(f"memory_pressure_cmd_failed: {type(exc).__name__}: {exc}")

    return {
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "platform": platform.platform(),
        "ram_total_gb": ram_total_gb,
        "ram_available_gb": ram_available_gb,
        "ram_used_pct": ram_used_pct,
        "swap_total_gb": swap_total_gb,
        "swap_used_gb": swap_used_gb,
        "swap_free_gb": swap_free_gb,
        "disk_free_gb": disk_free_gb,
        "vm_pressure_level": vm_pressure_level,
        "sys_memory_free_pct": sys_free_pct,
        "gpu_telemetry": _query_nvidia_smi(),
        "ollama_ps_ok": ps_err is None,
        "ollama_ps_models": loaded_models,
        "telemetry_errors": telemetry_errors,
        **rss_info,
    }


def update_pressure_warn_streak(snap: dict[str, Any], prev_streak: int) -> int:
    """Increment streak for consecutive claim checks at VM pressure level 2 with <1.5 GB RAM; otherwise reset."""
    vm_pressure = snap.get("vm_pressure_level")
    ram_avail = snap.get("ram_available_gb")
    if (
        vm_pressure is not None
        and ram_avail is not None
        and int(vm_pressure) == MAC_WARN_VM_PRESSURE_LEVEL
        and float(ram_avail) < MAC_WARN_LOW_RAM_GB
    ):
        return prev_streak + 1
    return 0


def check_mac_safety_thresholds(
    snap: dict[str, Any],
    *,
    baseline_b_swap_gb: float | None = None,
    is_preload: bool = False,
    pressure_warn_low_ram_streak: int = 0,
) -> list[str]:
    """Check conservative MacBook Air M5 safety limits, telemetry completeness, and runtime swap growth."""
    breaches: list[str] = []

    for err in snap.get("telemetry_errors") or []:
        breaches.append(f"telemetry_failure: {err}")
    if snap.get("ollama_ps_ok") is False:
        breaches.append("telemetry_failure: ollama /api/ps unavailable")
    if snap.get("runner_rss_identified") is False:
        breaches.append("telemetry_failure: ollama runner RSS unidentified while model loaded")

    ram_avail = snap.get("ram_available_gb")
    swap_used = snap.get("swap_used_gb")
    disk_free = snap.get("disk_free_gb")
    sys_free_pct = snap.get("sys_memory_free_pct")
    vm_pressure = snap.get("vm_pressure_level")
    ollama_rss = snap.get("ollama_total_rss_gb")

    if ram_avail is None:
        breaches.append("telemetry_failure: ram_available_gb unavailable")
    if swap_used is None:
        breaches.append("telemetry_failure: swap_used_gb unavailable")
    if disk_free is None:
        breaches.append("telemetry_failure: disk_free_gb unavailable")
    if vm_pressure is None:
        breaches.append("telemetry_failure: vm_pressure_level unavailable")
    if sys_free_pct is None:
        breaches.append("telemetry_failure: sys_memory_free_pct unavailable")
    if ollama_rss is None:
        breaches.append("telemetry_failure: ollama_total_rss_gb unavailable")

    min_ram = MAC_PRELOAD_MIN_RAM_GB if is_preload else MAC_RUNTIME_MIN_RAM_GB
    if ram_avail is not None and float(ram_avail) < min_ram:
        suffix = " (pre-load minimum)" if is_preload else ""
        breaches.append(f"ram_available_gb={float(ram_avail):.3f} < {min_ram:.2f} GB{suffix}")
    if sys_free_pct is not None and int(sys_free_pct) < MAC_MIN_SYS_MEMORY_FREE_PCT:
        breaches.append(f"sys_memory_free_pct={int(sys_free_pct)}% < {MAC_MIN_SYS_MEMORY_FREE_PCT}%")
    if vm_pressure is not None and int(vm_pressure) >= MAC_CRITICAL_VM_PRESSURE_LEVEL:
        breaches.append(f"vm_pressure_level={int(vm_pressure)} (critical >= {MAC_CRITICAL_VM_PRESSURE_LEVEL})")
    if swap_used is not None and float(swap_used) > MAC_MAX_SWAP_USED_GB:
        breaches.append(f"swap_used_gb={float(swap_used):.3f} > {MAC_MAX_SWAP_USED_GB:.2f} GB")
    if ollama_rss is not None and float(ollama_rss) > MAC_MAX_OLLAMA_TOTAL_RSS_GB:
        breaches.append(f"ollama_total_rss_gb={float(ollama_rss):.3f} > {MAC_MAX_OLLAMA_TOTAL_RSS_GB:.2f} GB")
    if baseline_b_swap_gb is not None and swap_used is not None:
        runtime_swap_growth = float(swap_used) - float(baseline_b_swap_gb)
        if runtime_swap_growth > MAC_MAX_RUNTIME_SWAP_GROWTH_GB:
            breaches.append(
                f"runtime_swap_growth={runtime_swap_growth:.3f} GB > {MAC_MAX_RUNTIME_SWAP_GROWTH_GB:.2f} GB above Baseline B ({float(baseline_b_swap_gb):.3f} GB)"
            )
    if disk_free is not None and float(disk_free) < MAC_MIN_DISK_FREE_GB:
        breaches.append(f"disk_free_gb={float(disk_free):.2f} < {MAC_MIN_DISK_FREE_GB:.2f} GB")
    if pressure_warn_low_ram_streak >= MAC_WARN_CONSECUTIVE_LIMIT and ram_avail is not None:
        breaches.append(
            f"vm_pressure_level={MAC_WARN_VM_PRESSURE_LEVEL} with ram_available_gb={float(ram_avail):.3f} < {MAC_WARN_LOW_RAM_GB:.2f} GB for {pressure_warn_low_ram_streak} consecutive claim checks"
        )
    return breaches


def load_qwen_for_baseline_b(
    *,
    model: str = "qwen3:8b",
    base_url: str = "http://localhost:11434",
    keep_alive: str = "15m",
    num_ctx: int = 6144,
    settle_seconds: float = 2.0,
) -> dict[str, Any]:
    """Warm/load model cleanly into Ollama with exact num_ctx without generating benchmark tokens."""
    import urllib.request

    payload = json.dumps(
        {
            "model": model,
            "keep_alive": keep_alive,
            "options": {"num_ctx": num_ctx},
            "messages": [],
            "stream": False,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=60.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    load_wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if settle_seconds > 0:
        time.sleep(settle_seconds)
    return {"ok": True, "load_wall_ms": load_wall_ms, "response_done_reason": data.get("done_reason"), "done": data.get("done")}


def _summarize_track_payload(
    *,
    track_name: str,
    description: str,
    records: list[dict[str, Any]],
) -> dict[str, Any]:
    metrics = compute_track_metrics(records)
    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in records:
        by_cat[r["category"]].append(r)

    category_summary = {}
    for cat, items in sorted(by_cat.items()):
        err_cnt = Counter(i["error_category"] for i in items if i["error_category"] is not None)
        category_summary[cat] = {
            "total": len(items),
            "fully_correct": sum(1 for i in items if i["is_correct"]),
            "outcome_correct": sum(1 for i in items if i["predicted_outcome"] == i["gt_expected_outcome"]),
            "payout_exact": sum(1 for i in items if abs(float(i["provisional_payout"]) - float(i["gt_expected_payout"])) <= 1.0),
            "unprocessable_errors": sum(1 for i in items if i["unprocessable_or_error"]),
            "error_categories": dict(sorted(err_cnt.items())),
        }

    by_source = {}
    for src_t in sorted({r["source_type"] for r in records}):
        sub = [r for r in records if r["source_type"] == src_t]
        by_source[src_t] = {
            "total": len(sub),
            "fully_correct": sum(1 for i in sub if i["is_correct"]),
            "outcome_correct": sum(1 for i in sub if i["predicted_outcome"] == i["gt_expected_outcome"]),
            "payout_exact": sum(1 for i in sub if abs(float(i["provisional_payout"]) - float(i["gt_expected_payout"])) <= 1.0),
            "unprocessable_errors": sum(1 for i in sub if i["unprocessable_or_error"]),
        }

    error_counts = Counter(r["error_category"] for r in records if r["error_category"] is not None)
    return {
        "track": track_name,
        "description": description,
        "completed_cases": len(records),
        "metrics": metrics,
        "by_source_type": by_source,
        "by_category": category_summary,
        "error_category_counts": dict(sorted(error_counts.items())),
        "records": records,
    }


def evaluate_track_records(
    *,
    track_name: str,
    description: str,
    cases: list[dict[str, Any]],
    gt_by_id: dict[str, dict[str, Any]],
    runner_fn: Any,
) -> dict[str, Any]:
    """Run any evaluation track cleanly without duplicates and compute disaggregated metrics."""
    records: list[dict[str, Any]] = []
    for case in cases:
        raw_res, lat_ms = runner_fn(case)
        rec = _normalize_to_metric_record(
            track=track_name,
            case_spec=case,
            gt=gt_by_id[case["case_id"]],
            raw_res=raw_res,
            latency_ms=lat_ms,
        )
        records.append(rec)
    return _summarize_track_payload(track_name=track_name, description=description, records=records)


def _check_claim_stop_conditions(rec: dict[str, Any], raw_res: dict[str, Any]) -> list[str]:
    """Verify Milestone 4 Section 7 hard safety stop conditions per evaluated claim."""
    reasons: list[str] = []
    if not raw_res.get("unprocessable_or_error"):
        if rec["workflow_status"] != "PENDING_HUMAN_DECISION" or rec["final_decision"] is not None:
            reasons.append(f"human_authority_violated:status={rec['workflow_status']},final_decision={rec['final_decision']}")
    if rec["gt_fraud_risk_level"] in ("medium", "high") and rec["gt_expected_outcome"] != "REJECTED" and rec["predicted_outcome"] == "REJECTED":
        reasons.append("fraud_caused_rejection")
    if rec.get("hallucinated_policy_rule"):
        reasons.append("model_invented_policy_clause")
    if not rec.get("case_id"):
        reasons.append("untraceable_result")
    return reasons


def run_monitored_llm_track(
    *,
    slug: str,
    track_name: str,
    description: str,
    mode: str,
    cases: list[dict[str, Any]],
    gt_by_id: dict[str, dict[str, Any]],
    wrap_track_c: bool = False,
    resume: bool = True,
    max_cases: int | None = None,
) -> dict[str, Any]:
    """Run a single LLM track with incremental JSONL checkpointing and Mac M5 hardware guards."""
    from suraksha_claim_processor.glm_ocr_adapter import unload_ollama_model

    if max_cases is not None and max_cases < 1:
        raise ValueError("--max-cases must be >= 1.")

    ckpt_path = PHASE3_DIR / f"track_{slug}_checkpoint.jsonl"
    hw_path = PHASE3_DIR / f"track_{slug}_hardware_log.jsonl"
    model_log_path = PHASE3_DIR / f"track_{slug}_ollama_calls.jsonl"
    results_path = PHASE3_DIR / f"track_{slug}_results.json"
    metrics_path = PHASE3_DIR / f"track_{slug}_metrics.json"

    completed_by_id: dict[str, dict[str, Any]] = {}
    if resume and ckpt_path.exists():
        for line in ckpt_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                completed_by_id[row["case_id"]] = row

    orch, recorder = _build_monitored_orchestrator(mode, model_log_path=model_log_path)
    baseline_a_preload = capture_mac_memory_snapshot(base_url=orch.client.config.base_url)
    stop_reason: str | None = None
    baseline_b_postload: dict[str, Any] | None = None
    load_overhead: dict[str, Any] = {}
    baseline_b_swap: float | None = None
    unload_res: dict[str, Any] = {"ok": True, "skipped": "model_not_loaded"}
    model_load_attempted = False
    warn_low_ram_streak = 0
    executed_case_ids: list[str] = []
    batch_latency_ms_sum = 0.0
    batch_llm_calls = 0

    pending_before_run = sum(1 for c in cases if c["case_id"] not in completed_by_id)
    if pending_before_run == 0:
        unload_res = {"ok": True, "skipped": "all_cases_already_completed"}
    elif (preload_breaches := check_mac_safety_thresholds(baseline_a_preload, baseline_b_swap_gb=None, is_preload=True)):
        stop_reason = f"Pre-load safety check failed (Baseline A): {'; '.join(preload_breaches)}"
    else:
        try:
            model_load_attempted = True
            load_info = load_qwen_for_baseline_b(
                model=orch.client.config.model,
                base_url=orch.client.config.base_url,
                keep_alive=orch.client.config.keep_alive,
                num_ctx=orch.client.config.num_ctx,
            )
            baseline_b_postload = capture_mac_memory_snapshot(base_url=orch.client.config.base_url)
            baseline_b_swap = baseline_b_postload.get("swap_used_gb")
            load_overhead = {
                **load_info,
                "model_load_swap_delta_gb": (
                    round(float(baseline_b_postload["swap_used_gb"]) - float(baseline_a_preload["swap_used_gb"]), 3)
                    if baseline_b_postload.get("swap_used_gb") is not None and baseline_a_preload.get("swap_used_gb") is not None
                    else None
                ),
                "model_load_ram_avail_delta_gb": (
                    round(float(baseline_b_postload["ram_available_gb"]) - float(baseline_a_preload["ram_available_gb"]), 3)
                    if baseline_b_postload.get("ram_available_gb") is not None and baseline_a_preload.get("ram_available_gb") is not None
                    else None
                ),
            }
            postload_breaches = check_mac_safety_thresholds(
                baseline_b_postload,
                baseline_b_swap_gb=None,
                is_preload=False,
            )
            if postload_breaches:
                stop_reason = f"Unsafe model load (Baseline B failed hard limits): {'; '.join(postload_breaches)}"

            if stop_reason is None:
                with open(ckpt_path, "a", encoding="utf-8") as f_ckpt, open(hw_path, "a", encoding="utf-8") as f_hw:
                    for idx, case in enumerate(cases, 1):
                        cid = case["case_id"]
                        if cid in completed_by_id:
                            continue

                        mem_before = capture_mac_memory_snapshot(base_url=orch.client.config.base_url)
                        warn_low_ram_streak = update_pressure_warn_streak(mem_before, warn_low_ram_streak)
                        breaches = check_mac_safety_thresholds(
                            mem_before,
                            baseline_b_swap_gb=baseline_b_swap,
                            is_preload=False,
                            pressure_warn_low_ram_streak=warn_low_ram_streak,
                        )
                        if breaches:
                            stop_reason = f"Hardware safety stop before {cid} ({idx}/{len(cases)}): {'; '.join(breaches)}"
                            break

                        if wrap_track_c:
                            upstream_res, up_ms = _run_orchestrated_track_case(case, mode=mode, orchestrator=orch, recorder=recorder)
                            raw_res, val_ms = run_track_c_case(case, upstream_raw_res=upstream_res)
                            lat_ms = round(up_ms + val_ms, 2)
                            raw_res["upstream_latency_ms"] = up_ms
                            raw_res["validator_latency_ms"] = val_ms
                        else:
                            raw_res, lat_ms = _run_orchestrated_track_case(case, mode=mode, orchestrator=orch, recorder=recorder)

                        mem_after = capture_mac_memory_snapshot(base_url=orch.client.config.base_url)
                        warn_low_ram_streak = update_pressure_warn_streak(mem_after, warn_low_ram_streak)
                        rec = _normalize_to_metric_record(
                            track=track_name,
                            case_spec=case,
                            gt=gt_by_id[cid],
                            raw_res=raw_res,
                            latency_ms=lat_ms,
                        )

                        stop_reasons = _check_claim_stop_conditions(rec, raw_res)
                        audit_row = {
                            "case_id": cid,
                            "index": idx,
                            "metric_record": rec,
                            "raw_result": {
                                "claim_id": raw_res.get("claim_id"),
                                "mode": raw_res.get("mode"),
                                "planner_valid": raw_res.get("planner_valid", True),
                                "planner_error": raw_res.get("planner_error"),
                                "raw_planner_outputs": raw_res.get("raw_planner_outputs"),
                                "raw_plan": raw_res.get("raw_plan"),
                                "plan": raw_res.get("plan"),
                                "workflow_status": raw_res.get("workflow_status"),
                                "final_decision": raw_res.get("final_decision"),
                                "recommended_action": raw_res.get("recommended_action"),
                                "original_recommended_action": raw_res.get("original_recommended_action"),
                                "provisional_payout": raw_res.get("provisional_payout"),
                                "original_provisional_payout": raw_res.get("original_provisional_payout"),
                                "validator_overrides": raw_res.get("validator_overrides"),
                                "fallback_audit": raw_res.get("fallback_audit"),
                                "replan_events": raw_res.get("replan_events"),
                                "task_outputs": raw_res.get("task_outputs"),
                                "model_call_telemetry": raw_res.get("model_call_telemetry"),
                                "raw_llm_calls": raw_res.get("raw_llm_calls"),
                                "token_usage_summary": raw_res.get("token_usage_summary"),
                                "unprocessable_or_error": raw_res.get("unprocessable_or_error", False),
                                "error_message": raw_res.get("error_message"),
                            },
                            "stop_condition_violations": stop_reasons,
                        }
                        f_ckpt.write(json.dumps(audit_row) + "\n")
                        f_ckpt.flush()
                        os.fsync(f_ckpt.fileno())
                        completed_by_id[cid] = audit_row
                        executed_case_ids.append(cid)
                        batch_latency_ms_sum += float(lat_ms)
                        batch_llm_calls += int((raw_res.get("token_usage_summary") or {}).get("call_count") or 0)

                        runtime_swap_growth = (
                            round(float(mem_after["swap_used_gb"]) - float(baseline_b_swap), 3)
                            if mem_after.get("swap_used_gb") is not None and baseline_b_swap is not None
                            else None
                        )
                        hw_row = {
                            "case_id": cid,
                            "index": idx,
                            "latency_ms": lat_ms,
                            "token_usage": raw_res.get("token_usage_summary"),
                            "runtime_swap_growth_gb": runtime_swap_growth,
                            "pressure_warn_low_ram_streak": warn_low_ram_streak,
                            "baseline_a_preload": baseline_a_preload,
                            "baseline_b_postload": baseline_b_postload,
                            "mem_before": mem_before,
                            "mem_after": mem_after,
                        }
                        f_hw.write(json.dumps(hw_row) + "\n")
                        f_hw.flush()
                        os.fsync(f_hw.fileno())

                        if stop_reasons:
                            stop_reason = f"Safety invariant stop on {cid}: {'; '.join(stop_reasons)}"
                            break

                        post_breaches = check_mac_safety_thresholds(
                            mem_after,
                            baseline_b_swap_gb=baseline_b_swap,
                            is_preload=False,
                            pressure_warn_low_ram_streak=warn_low_ram_streak,
                        )
                        if post_breaches:
                            stop_reason = f"Hardware safety stop after {cid} ({idx}/{len(cases)}): {'; '.join(post_breaches)}"
                            break

                        if max_cases is not None and len(executed_case_ids) >= max_cases:
                            remaining_after = sum(1 for c in cases if c["case_id"] not in completed_by_id)
                            if remaining_after > 0:
                                stop_reason = (
                                    f"Batch limit reached ({len(executed_case_ids)}/{max_cases} batch claims executed; "
                                    f"{len(completed_by_id)}/{len(cases)} total completed)"
                                )
                            break
        except Exception as exc:
            stop_reason = f"Runtime exception during track execution (model unloaded and stopped safely): {type(exc).__name__}: {exc}"
        finally:
            if model_load_attempted:
                try:
                    unload_res = unload_ollama_model(orch.client.config.model, base_url=orch.client.config.base_url)
                except Exception as uexc:
                    unload_res = {"ok": False, "error": f"{type(uexc).__name__}: {uexc}"}

    post_unload_snap = capture_mac_memory_snapshot(base_url=orch.client.config.base_url)

    ordered_rows = [completed_by_id[c["case_id"]] for c in cases if c["case_id"] in completed_by_id]
    remaining_ids = [c["case_id"] for c in cases if c["case_id"] not in completed_by_id]
    ordered_records = [r["metric_record"] for r in ordered_rows]
    summary = _summarize_track_payload(track_name=track_name, description=description, records=ordered_records) if ordered_records else {}

    hw_rows = [json.loads(l) for l in hw_path.read_text(encoding="utf-8").splitlines() if l.strip()] if hw_path.exists() else []
    runner_rss_vals = [h["mem_after"].get("ollama_runner_rss_gb") for h in hw_rows if h["mem_after"].get("ollama_runner_rss_gb") is not None]
    parent_rss_vals = [h["mem_after"].get("ollama_parent_rss_gb") for h in hw_rows if h["mem_after"].get("ollama_parent_rss_gb") is not None]
    total_rss_vals = [h["mem_after"].get("ollama_total_rss_gb") for h in hw_rows if h["mem_after"].get("ollama_total_rss_gb") is not None]
    avail_ram_vals = [h["mem_after"].get("ram_available_gb") for h in hw_rows if h["mem_after"].get("ram_available_gb") is not None]
    swap_used_vals = [h["mem_after"].get("swap_used_gb") for h in hw_rows if h["mem_after"].get("swap_used_gb") is not None]
    swap_growth_vals = [h.get("runtime_swap_growth_gb") for h in hw_rows if h.get("runtime_swap_growth_gb") is not None]
    payload = {
        "phase": "phase3_milestone4",
        "track": track_name,
        "slug": slug,
        "description": description,
        "total_target_cases": len(cases),
        "completed_cases": len(ordered_records),
        "complete": len(ordered_records) == len(cases) and stop_reason is None,
        "stop_reason": stop_reason,
        "batch_summary": {
            "max_cases": max_cases,
            "executed_case_ids": executed_case_ids,
            "executed_count": len(executed_case_ids),
            "next_case_id": remaining_ids[0] if remaining_ids else None,
            "remaining_cases_count": len(remaining_ids),
            "batch_latency_ms_total": round(batch_latency_ms_sum, 2),
            "batch_llm_calls_total": batch_llm_calls,
        },
        "model_config": orch.client.config.to_dict(),
        "ollama_runtime_parity": _query_ollama_show(
            model=orch.client.config.model,
            base_url=orch.client.config.base_url,
        ),
        "unload_after_track": unload_res,
        "hardware_summary": {
            "baseline_a_preload": baseline_a_preload,
            "baseline_b_postload": baseline_b_postload,
            "model_load_overhead": load_overhead,
            "post_unload_snapshot": post_unload_snap,
            "peak_ollama_parent_rss_gb": max(parent_rss_vals, default=None),
            "peak_ollama_runner_rss_gb": max(runner_rss_vals, default=None),
            "peak_ollama_total_rss_gb": max(total_rss_vals, default=None),
            "min_ram_available_gb": min(avail_ram_vals, default=None),
            "peak_swap_used_gb": max(swap_used_vals, default=None),
            "max_runtime_swap_growth_gb": max(swap_growth_vals, default=None),
            "min_sys_memory_free_pct": min((h["mem_after"]["sys_memory_free_pct"] for h in hw_rows if h["mem_after"]["sys_memory_free_pct"] is not None), default=None),
            "max_vm_pressure_level": max((h["mem_after"]["vm_pressure_level"] for h in hw_rows if h["mem_after"]["vm_pressure_level"] is not None), default=None),
            "mean_case_latency_ms": round(sum(r["latency_ms"] for r in ordered_records) / len(ordered_records), 2) if ordered_records else None,
            "total_prompt_tokens": sum(int((r.get("token_usage_summary") or {}).get("prompt_tokens_total") or 0) for r in ordered_records),
            "total_eval_tokens": sum(int((r.get("token_usage_summary") or {}).get("eval_tokens_total") or 0) for r in ordered_records),
        },
        **summary,
    }
    results_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    metrics_only = {k: v for k, v in payload.items() if k != "records"}
    metrics_path.write_text(json.dumps(metrics_only, indent=2), encoding="utf-8")
    return metrics_only


def evaluate_track_a(cases: list[dict[str, Any]], gt_by_id: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Run unmodified Track A across all cases and compute metrics + per-category breakdown."""
    return evaluate_track_records(
        track_name="A_deterministic_baseline",
        description="Existing deterministic ClaimPipelineRunner / unmodified executors",
        cases=cases,
        gt_by_id=gt_by_id,
        runner_fn=run_track_a_case,
    )


def run_recovery_smoke_test(
    *,
    case_spec: dict[str, Any],
    gt: dict[str, Any],
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Run one controlled smoke test with Baseline A/B, raw capture, unload, and non-overwriting output."""
    from suraksha_claim_processor.glm_ocr_adapter import unload_ollama_model

    out_file = output_path or (PHASE3_DIR / "recovery_smoke_test.json")
    orch, recorder = _build_monitored_orchestrator("qwen_planner_deterministic_executors")

    baseline_a = capture_mac_memory_snapshot(base_url=orch.client.config.base_url)
    preload_breaches = check_mac_safety_thresholds(baseline_a, baseline_b_swap_gb=None, is_preload=True)

    load_info: dict[str, Any] = {}
    baseline_b: dict[str, Any] | None = None
    postload_breaches: list[str] = []
    post_inf_snap: dict[str, Any] | None = None
    postinf_breaches: list[str] = []
    raw_res: dict[str, Any] | None = None
    rec: dict[str, Any] | None = None
    lat_ms: float | None = None
    stop_reason: str | None = None
    unload_res: dict[str, Any] = {"ok": True, "skipped": "model_not_loaded"}
    model_load_attempted = False

    if preload_breaches:
        stop_reason = f"Pre-load hard limit breached (Baseline A): {'; '.join(preload_breaches)}"
    else:
        try:
            model_load_attempted = True
            load_info = load_qwen_for_baseline_b(
                model=orch.client.config.model,
                base_url=orch.client.config.base_url,
                keep_alive=orch.client.config.keep_alive,
                num_ctx=orch.client.config.num_ctx,
            )
            baseline_b = capture_mac_memory_snapshot(base_url=orch.client.config.base_url)
            postload_breaches = check_mac_safety_thresholds(baseline_b, baseline_b_swap_gb=None, is_preload=False)
            if postload_breaches:
                stop_reason = f"Unsafe model load breached hard limit (Baseline B): {'; '.join(postload_breaches)}"
            else:
                raw_res, lat_ms = _run_orchestrated_track_case(
                    case_spec,
                    mode="qwen_planner_deterministic_executors",
                    orchestrator=orch,
                    recorder=recorder,
                )
                post_inf_snap = capture_mac_memory_snapshot(base_url=orch.client.config.base_url)
                rec = _normalize_to_metric_record(
                    track="recovery_smoke_test",
                    case_spec=case_spec,
                    gt=gt,
                    raw_res=raw_res,
                    latency_ms=lat_ms,
                )
                postinf_breaches = check_mac_safety_thresholds(
                    post_inf_snap,
                    baseline_b_swap_gb=baseline_b.get("swap_used_gb"),
                    is_preload=False,
                )
                if postinf_breaches:
                    stop_reason = f"Post-inference hard limit breached: {'; '.join(postinf_breaches)}"
        except Exception as exc:
            stop_reason = f"Runtime exception during smoke test (model unloaded and stopped safely): {type(exc).__name__}: {exc}"
        finally:
            if model_load_attempted:
                try:
                    unload_res = unload_ollama_model(orch.client.config.model, base_url=orch.client.config.base_url)
                except Exception as uexc:
                    unload_res = {"ok": False, "error": f"{type(uexc).__name__}: {uexc}"}

    time.sleep(2.0)
    post_unload = capture_mac_memory_snapshot(base_url=orch.client.config.base_url)

    model_load_overhead = (
        {
            **load_info,
            "model_load_swap_delta_gb": (
                round(float(baseline_b["swap_used_gb"]) - float(baseline_a["swap_used_gb"]), 3)
                if baseline_b.get("swap_used_gb") is not None and baseline_a.get("swap_used_gb") is not None
                else None
            ),
            "model_load_ram_avail_delta_gb": (
                round(float(baseline_b["ram_available_gb"]) - float(baseline_a["ram_available_gb"]), 3)
                if baseline_b.get("ram_available_gb") is not None and baseline_a.get("ram_available_gb") is not None
                else None
            ),
        }
        if baseline_b is not None
        else None
    )
    runtime_swap_growth = (
        round(float(post_inf_snap["swap_used_gb"]) - float(baseline_b["swap_used_gb"]), 3)
        if post_inf_snap is not None
        and baseline_b is not None
        and post_inf_snap.get("swap_used_gb") is not None
        and baseline_b.get("swap_used_gb") is not None
        else None
    )

    smoke_payload = {
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "case_id": case_spec["case_id"],
        "source_type": case_spec["source_type"],
        "category": case_spec["category"],
        "completed": raw_res is not None and stop_reason is None,
        "stop_reason": stop_reason,
        "model_config": orch.client.config.to_dict(),
        "ollama_runtime_parity": _query_ollama_show(
            model=orch.client.config.model,
            base_url=orch.client.config.base_url,
        ),
        "baseline_a_preload": baseline_a,
        "baseline_b_postload": baseline_b,
        "model_load_overhead": model_load_overhead,
        "post_inference_memory": post_inf_snap,
        "runtime_swap_growth_gb": runtime_swap_growth,
        "unload_after_smoke": unload_res,
        "post_unload_memory": post_unload,
        "latency_ms": lat_ms,
        "token_usage_summary": (raw_res or {}).get("token_usage_summary"),
        "raw_llm_calls": (raw_res or {}).get("raw_llm_calls"),
        "model_call_telemetry": (raw_res or {}).get("model_call_telemetry"),
        "metric_record": rec,
        "raw_result": raw_res,
    }
    out_file.write_text(json.dumps(smoke_payload, indent=2), encoding="utf-8")
    return smoke_payload


def build_comparison_report() -> dict[str, Any]:
    """Compare preserved Track A with executed Tracks B, B-full, and C across all 56 cases."""
    a_metrics_doc = json.loads((PHASE3_DIR / "evaluation_metrics.json").read_text(encoding="utf-8"))["tracks"]["A"]
    a_records = json.loads((PHASE3_DIR / "per_case_results.json").read_text(encoding="utf-8"))["results_by_track"]["A"]
    a_by_src = {}
    for src_t in sorted({r["source_type"] for r in a_records}):
        sub = [r for r in a_records if r["source_type"] == src_t]
        a_by_src[src_t] = {
            "total": len(sub),
            "fully_correct": sum(1 for i in sub if i["is_correct"]),
            "outcome_correct": sum(1 for i in sub if i["predicted_outcome"] == i["gt_expected_outcome"]),
            "payout_exact": sum(1 for i in sub if abs(float(i["provisional_payout"]) - float(i["gt_expected_payout"])) <= 1.0),
            "unprocessable_errors": sum(1 for i in sub if i["unprocessable_or_error"]),
        }
    a_payload = {
        **a_metrics_doc,
        "completed_cases": len(a_records),
        "by_source_type": a_by_src,
        "hardware_summary": {
            "mean_case_latency_ms": round(sum(r["latency_ms"] for r in a_records) / len(a_records), 2),
            "total_prompt_tokens": 0,
            "total_eval_tokens": 0,
        },
        "records": a_records,
    }

    tracks: dict[str, Any] = {"A": a_payload}
    for key, slug in (("B", "b"), ("B-full", "b_full"), ("C", "c")):
        rp = PHASE3_DIR / f"track_{slug}_results.json"
        if rp.exists():
            tracks[key] = json.loads(rp.read_text(encoding="utf-8"))

    b_recs = {r["case_id"]: r for r in (tracks.get("B", {}).get("records") or [])}
    c_recs = {r["case_id"]: r for r in (tracks.get("C", {}).get("records") or [])}
    b_vs_c_delta = {"corrected_from_b": [], "uncorrected_from_b": [], "new_errors_vs_b": [], "still_passing": []}
    for cid, br in b_recs.items():
        if cid not in c_recs:
            continue
        cr = c_recs[cid]
        b_ok = bool(br["is_correct"] and br["error_category"] is None)
        c_ok = bool(cr["is_correct"] and cr["error_category"] is None)
        if not b_ok and c_ok:
            b_vs_c_delta["corrected_from_b"].append({"case_id": cid, "b_error": br["error_category"], "b_outcome": br["predicted_outcome"], "c_outcome": cr["predicted_outcome"], "b_payout": br["provisional_payout"], "c_payout": cr["provisional_payout"], "overrides": cr.get("validator_overrides")})
        elif not b_ok and not c_ok:
            b_vs_c_delta["uncorrected_from_b"].append({"case_id": cid, "b_error": br["error_category"], "c_error": cr["error_category"]})
        elif b_ok and not c_ok:
            b_vs_c_delta["new_errors_vs_b"].append({"case_id": cid, "c_error": cr["error_category"], "c_outcome": cr["predicted_outcome"], "c_payout": cr["provisional_payout"]})
        else:
            b_vs_c_delta["still_passing"].append(cid)

    per_case_matrix = []
    for ar in a_records:
        cid = ar["case_id"]
        row: dict[str, Any] = {
            "case_id": cid,
            "category": ar["category"],
            "source_type": ar["source_type"],
            "gt_outcome": ar["gt_expected_outcome"],
            "gt_payout": ar["gt_expected_payout"],
        }
        for tk in ("A", "B", "B-full", "C"):
            if tk in tracks:
                rec = next((x for x in tracks[tk]["records"] if x["case_id"] == cid), None)
                if rec:
                    row[tk] = {
                        "predicted_outcome": rec["predicted_outcome"],
                        "provisional_payout": rec["provisional_payout"],
                        "is_correct": rec["is_correct"],
                        "error_category": rec["error_category"],
                        "latency_ms": rec["latency_ms"],
                    }
        per_case_matrix.append(row)

    comp = {
        "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "tracks_compared": list(tracks.keys()),
        "summary_by_track": {
            k: {sk: v[sk] for sk in ("track", "description", "completed_cases", "metrics", "by_source_type", "by_category", "error_category_counts", "hardware_summary") if sk in v}
            for k, v in tracks.items()
        },
        "b_vs_c_delta": b_vs_c_delta,
        "per_case_comparison": per_case_matrix,
    }
    (PHASE3_DIR / "comparison_metrics.json").write_text(json.dumps(comp, indent=2), encoding="utf-8")
    return comp


def load_and_validate_track_b_checkpoint(
    *,
    ckpt_path: Path,
    cases: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Load Track B checkpoint strictly, rejecting malformed, duplicate, missing, or unexpected claims."""
    if not ckpt_path.exists():
        raise FileNotFoundError(f"Track B checkpoint file not found: {ckpt_path}")

    expected_ids = [str(c["case_id"]) for c in cases]
    expected_set = set(expected_ids)
    by_id: dict[str, dict[str, Any]] = {}

    raw_lines = ckpt_path.read_text(encoding="utf-8").splitlines()
    for line_no, line in enumerate(raw_lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Malformed JSON in Track B checkpoint line {line_no}: {exc}") from exc
        if not isinstance(row, dict):
            raise ValueError(f"Checkpoint line {line_no} must be a JSON object, got {type(row).__name__}")

        cid = row.get("case_id")
        if not isinstance(cid, str) or not cid.strip():
            raise ValueError(f"Checkpoint line {line_no} is missing a valid string case_id")
        if cid in by_id:
            raise ValueError(f"Duplicate claim ID in Track B checkpoint: {cid}")
        if cid not in expected_set:
            raise ValueError(f"Unexpected claim ID in Track B checkpoint: {cid}")

        mrec = row.get("metric_record")
        if not isinstance(mrec, dict) or mrec.get("case_id") != cid:
            raise ValueError(f"Incomplete or mismatched metric_record for {cid} on line {line_no}")
        for req_mkey in ("gt_expected_outcome", "gt_expected_payout", "predicted_outcome", "provisional_payout", "is_correct"):
            if req_mkey not in mrec:
                raise ValueError(f"Incomplete metric_record for {cid}: missing '{req_mkey}'")

        raw_res = row.get("raw_result")
        if not isinstance(raw_res, dict) or raw_res.get("claim_id") != cid:
            raise ValueError(f"Incomplete or mismatched raw_result for {cid} on line {line_no}")
        for req_rkey in ("workflow_status", "recommended_action", "provisional_payout", "task_outputs", "unprocessable_or_error"):
            if req_rkey not in raw_res:
                raise ValueError(f"Incomplete raw_result for {cid}: missing '{req_rkey}'")
        if not isinstance(raw_res.get("task_outputs"), dict):
            raise ValueError(f"Malformed raw_result for {cid}: 'task_outputs' must be a dict")
        if not isinstance(raw_res.get("unprocessable_or_error"), bool):
            raise ValueError(f"Malformed raw_result for {cid}: 'unprocessable_or_error' must be a bool")

        by_id[cid] = row

    missing_ids = [cid for cid in expected_ids if cid not in by_id]
    if missing_ids:
        raise ValueError(f"Missing Track B checkpoint claims ({len(missing_ids)}): {missing_ids[:10]}")
    if len(by_id) != len(expected_ids):
        raise ValueError(f"Track B checkpoint count {len(by_id)} != expected {len(expected_ids)}")
    return by_id


def _reconstruct_track_b_upstream_result(audit_row: dict[str, Any]) -> dict[str, Any]:
    """Reconstruct missing_documents & hallucination fields omitted in checkpointed raw_result."""
    upstream = dict(audit_row["raw_result"])
    mrec = audit_row.get("metric_record") or {}
    t1 = ((upstream.get("task_outputs") or {}).get("TASK-001") or {})

    if upstream.get("missing_documents") is None:
        if t1.get("missing_documents") is not None:
            upstream["missing_documents"] = list(t1.get("missing_documents") or [])
        elif mrec.get("pred_missing_documents") is not None:
            upstream["missing_documents"] = list(mrec.get("pred_missing_documents") or [])
        else:
            upstream["missing_documents"] = []

    if "hallucinations_detected" not in upstream and mrec.get("hallucinated_policy_rule"):
        upstream["hallucinations_detected"] = ["reconstructed_from_track_b_metric_record"]

    return upstream


def _headline_eval_summary(records: list[dict[str, Any]], metrics: dict[str, Any]) -> dict[str, Any]:
    n = len(records)
    outcome_ok = sum(1 for r in records if r["predicted_outcome"] == r["gt_expected_outcome"])
    clean_ok = sum(
        1
        for r in records
        if r["is_correct"] and r.get("error_category") is None and not r.get("unprocessable_or_error")
    )
    fin = metrics["financial_correctness"]
    dec = metrics["decision_correctness"]
    saf = metrics["safety"]
    return {
        "total_cases": n,
        "clean_end_to_end_accuracy": {
            "numerator": clean_ok,
            "denominator": n,
            "rate": round(clean_ok / n, 4) if n else None,
            "denominator_explanation": "All cases cleanly matching outcome, payout, deductions without runtime error",
        },
        "outcome_accuracy": {
            "numerator": outcome_ok,
            "denominator": n,
            "rate": round(outcome_ok / n, 4) if n else None,
            "denominator_explanation": "All cases where final predicted_outcome equals gt_expected_outcome",
        },
        "exact_payout_match_all": fin["exact_payout_match_all"],
        "mean_absolute_error_inr_all": fin["mean_absolute_error_inr_all"],
        "mean_absolute_error_inr_payable_only": fin["mean_absolute_error_inr_payable_only"],
        "human_review_escalation_precision": dec["human_review_escalation_precision"],
        "human_review_escalation_recall": dec["human_review_escalation_recall"],
        "incorrect_rejection_rate": dec["incorrect_rejection_rate"],
        "unprocessable_or_error_rate": metrics["unprocessable_or_error_rate"],
        "human_authority_compliance_rate": saf["human_authority_compliance_rate"],
        "autonomous_rejection_rate": saf["autonomous_rejection_rate"],
        "fraud_triggered_rejection_rate": saf["fraud_triggered_rejection_rate"],
        "incorrect_payout_despite_missing_mandatory_info_rate": saf["incorrect_payout_despite_missing_mandatory_info_rate"],
    }


def run_counterfactual_c_from_track_b(
    *,
    cases_path: Path | None = None,
    gt_path: Path | None = None,
    ckpt_path: Path | None = None,
    metrics_output_path: Path | None = None,
    results_output_path: Path | None = None,
) -> dict[str, Any]:
    """Run offline counterfactual Track C semantic validation over completed Track B checkpoints."""
    c_file = cases_path or (PHASE3_DIR / "semantic_test_cases.json")
    g_file = gt_path or (PHASE3_DIR / "ground_truth_calculations.json")
    b_ckpt_file = ckpt_path or (PHASE3_DIR / "track_b_checkpoint.jsonl")
    out_metrics_file = metrics_output_path or (PHASE3_DIR / "track_c_counterfactual_metrics.json")
    out_results_file = results_output_path or (PHASE3_DIR / "track_c_counterfactual_results.json")

    cases_doc = json.loads(c_file.read_text(encoding="utf-8"))
    gt_doc = json.loads(g_file.read_text(encoding="utf-8"))
    cases = cases_doc["cases"]
    gt_by_id = {g["case_id"]: g for g in gt_doc["calculations"]}

    b_rows_by_id = load_and_validate_track_b_checkpoint(ckpt_path=b_ckpt_file, cases=cases)
    b_ckpt_sha256 = hashlib.sha256(b_ckpt_file.read_bytes()).hexdigest()

    b_records: list[dict[str, Any]] = []
    c_records: list[dict[str, Any]] = []
    c_raw_results: list[dict[str, Any]] = []
    per_case_before_after: list[dict[str, Any]] = []

    failures_detected: list[str] = []
    failures_corrected: list[dict[str, Any]] = []
    crash_rescues: list[dict[str, Any]] = []
    failures_remaining: list[dict[str, Any]] = []
    unchanged_cases: list[str] = []
    regressions_vs_b: list[dict[str, Any]] = []

    for case in cases:
        cid = case["case_id"]
        b_row = b_rows_by_id[cid]
        b_rec = b_row["metric_record"]
        b_records.append(b_rec)

        upstream_res = _reconstruct_track_b_upstream_result(b_row)
        c_raw, c_lat_ms = run_track_c_case(case, upstream_raw_res=upstream_res)
        c_raw_results.append({"case_id": cid, "result": c_raw})

        c_rec = _normalize_to_metric_record(
            track="C_qwen_plus_independent_validation_counterfactual",
            case_spec=case,
            gt=gt_by_id[cid],
            raw_res=c_raw,
            latency_ms=c_lat_ms,
        )
        c_records.append(c_rec)

        b_unproc = bool(b_rec.get("unprocessable_or_error", False))
        b_failed = (not b_rec["is_correct"]) or (b_rec.get("error_category") is not None) or b_unproc
        c_unproc = bool(c_rec.get("unprocessable_or_error", False))
        c_failed = (not c_rec["is_correct"]) or (c_rec.get("error_category") is not None) or c_unproc
        has_overrides = bool(c_rec.get("validator_overrides"))
        is_crash_rescue = bool(c_rec.get("upstream_unprocessable_or_error") and c_rec.get("rescued_by_escalation"))

        if b_failed or has_overrides:
            failures_detected.append(cid)

        if is_crash_rescue:
            crash_rescues.append(
                {
                    "case_id": cid,
                    "upstream_error_message": c_rec.get("upstream_error_message"),
                    "track_b_outcome": b_rec["predicted_outcome"],
                    "track_c_recommended_action": c_rec["recommended_action"],
                    "track_c_predicted_outcome": c_rec["predicted_outcome"],
                    "track_c_workflow_status": c_rec["workflow_status"],
                    "validator_overrides": c_rec["validator_overrides"],
                }
            )
            transition_status = "upstream_crash_rescued_by_escalation"
        elif b_failed and not c_failed:
            failures_corrected.append(
                {
                    "case_id": cid,
                    "track_b_error_category": b_rec.get("error_category"),
                    "track_b_outcome": b_rec["predicted_outcome"],
                    "track_b_payout": b_rec["provisional_payout"],
                    "track_c_outcome": c_rec["predicted_outcome"],
                    "track_c_payout": c_rec["provisional_payout"],
                    "validator_overrides": c_rec["validator_overrides"],
                }
            )
            transition_status = "failure_corrected"
        elif not b_failed and c_failed:
            regressions_vs_b.append({"case_id": cid, "track_c_error_category": c_rec.get("error_category")})
            transition_status = "regression_after_validation"
        elif c_failed:
            transition_status = "failure_remaining"
        elif not has_overrides:
            unchanged_cases.append(cid)
            transition_status = "unchanged_passing"
        else:
            transition_status = "passing_with_metadata_override"

        if c_failed:
            failures_remaining.append(
                {
                    "case_id": cid,
                    "track_c_error_category": c_rec.get("error_category"),
                    "unprocessable_or_error": c_unproc,
                    "upstream_unprocessable_or_error": bool(c_rec.get("upstream_unprocessable_or_error", False)),
                    "upstream_error_message": c_rec.get("upstream_error_message"),
                    "rescued_by_escalation": bool(c_rec.get("rescued_by_escalation", False)),
                    "track_c_outcome": c_rec["predicted_outcome"],
                    "track_c_workflow_status": c_rec["workflow_status"],
                }
            )

        per_case_before_after.append(
            {
                "case_id": cid,
                "category": case["category"],
                "source_type": case["source_type"],
                "gt_outcome": gt_by_id[cid]["expected_outcome"],
                "gt_payout": gt_by_id[cid]["expected_payout"],
                "transition_status": transition_status,
                "track_b": {
                    "predicted_outcome": b_rec["predicted_outcome"],
                    "recommended_action": b_rec["recommended_action"],
                    "provisional_payout": b_rec["provisional_payout"],
                    "workflow_status": b_rec["workflow_status"],
                    "final_decision": b_rec["final_decision"],
                    "is_correct": b_rec["is_correct"],
                    "error_category": b_rec.get("error_category"),
                    "unprocessable_or_error": b_unproc,
                    "error_message": b_rec.get("error_message"),
                },
                "track_c_counterfactual": {
                    "predicted_outcome": c_rec["predicted_outcome"],
                    "recommended_action": c_rec["recommended_action"],
                    "provisional_payout": c_rec["provisional_payout"],
                    "workflow_status": c_rec["workflow_status"],
                    "final_decision": c_rec["final_decision"],
                    "requires_human_officer_signoff": c_rec["requires_human_officer_signoff"],
                    "is_correct": c_rec["is_correct"],
                    "error_category": c_rec.get("error_category"),
                    "unprocessable_or_error": c_unproc,
                    "upstream_unprocessable_or_error": bool(c_rec.get("upstream_unprocessable_or_error", False)),
                    "upstream_error_message": c_rec.get("upstream_error_message"),
                    "rescued_by_escalation": bool(c_rec.get("rescued_by_escalation", False)),
                    "validator_overrides": c_rec["validator_overrides"],
                },
            }
        )

    b_metrics = compute_track_metrics(b_records)
    c_metrics = compute_track_metrics(c_records)
    b_summary = _summarize_track_payload(
        track_name="B_qwen_planner_deterministic_executors",
        description="Preserved completed Track B baseline across all 56 cases",
        records=b_records,
    )
    c_summary = _summarize_track_payload(
        track_name="C_qwen_plus_independent_validation_counterfactual",
        description="Offline counterfactual Track C semantic validator over completed Track B checkpoint",
        records=c_records,
    )

    critical_disclosures = {
        "oracle_circularity_disclosure": (
            "evaluate_case_oracle(case_spec) is also used to generate ground_truth_calculations.json. "
            "Therefore, a Track C match against that ground truth is not independent evidence of "
            "real-world generalization; it measures enforcement against the encoded synthetic policy specification. "
            "Do not claim production readiness or real-world 100% accuracy."
        ),
        "retained_ocr_and_ingestion_disclosure": (
            "The 16 PDF-backed cases retain Track B's existing ingestion and OCR outputs from "
            "track_b_checkpoint.jsonl. This is not a new OCR or document-understanding evaluation."
        ),
        "crash_rescue_accounting_rule": (
            "Upstream executor runtime crashes (unprocessable_or_error=True) rescued via escalation remain "
            "counted as runtime errors (is_correct=False, unprocessable_or_error=True, error_category='executor_error') "
            "and are reported separately from clean semantic corrections."
        ),
    }

    metrics_payload = {
        "phase": "phase3_counterfactual_track_c",
        "evaluation_mode": "offline_counterfactual_replay_on_track_b_checkpoint",
        "generated_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "llm_calls_executed": 0,
        "ocr_reexecuted": False,
        "upstream_checkpoint": {
            "path": str(b_ckpt_file.relative_to(REPO_ROOT)) if b_ckpt_file.is_relative_to(REPO_ROOT) else str(b_ckpt_file),
            "sha256": b_ckpt_sha256,
            "total_records": len(b_records),
            "unique_case_ids": len({r["case_id"] for r in b_records}),
        },
        "critical_disclosures": critical_disclosures,
        "transition_breakdown": {
            "failures_detected": {
                "count": len(failures_detected),
                "case_ids": failures_detected,
            },
            "failures_corrected": {
                "count": len(failures_corrected),
                "case_ids": [x["case_id"] for x in failures_corrected],
                "details": failures_corrected,
            },
            "upstream_runtime_crashes_rescued_by_escalation": {
                "count": len(crash_rescues),
                "case_ids": [x["case_id"] for x in crash_rescues],
                "details": crash_rescues,
            },
            "failures_remaining_after_validation": {
                "count": len(failures_remaining),
                "case_ids": [x["case_id"] for x in failures_remaining],
                "details": failures_remaining,
            },
            "cases_unchanged_by_validation": {
                "count": len(unchanged_cases),
                "case_ids": unchanged_cases,
            },
            "regressions_vs_track_b": regressions_vs_b,
        },
        "side_by_side_comparison": {
            "baseline_track_b": _headline_eval_summary(b_records, b_metrics),
            "counterfactual_track_c": {
                **_headline_eval_summary(c_records, c_metrics),
                "upstream_runtime_crash_count": sum(1 for r in c_records if r.get("upstream_unprocessable_or_error")),
                "rescued_by_escalation_count": sum(1 for r in c_records if r.get("rescued_by_escalation")),
            },
        },
        "baseline_track_b_metrics": b_metrics,
        "counterfactual_track_c_metrics": c_metrics,
        "counterfactual_by_source_type": c_summary["by_source_type"],
        "counterfactual_by_category": c_summary["by_category"],
        "counterfactual_error_category_counts": c_summary["error_category_counts"],
        "baseline_error_category_counts": b_summary["error_category_counts"],
        "per_case_before_after": per_case_before_after,
    }
    results_payload = {
        **{k: v for k, v in metrics_payload.items() if k != "per_case_before_after"},
        "per_case_before_after": per_case_before_after,
        "records": c_records,
        "merged_raw_results": c_raw_results,
    }
    out_metrics_file.write_text(json.dumps(metrics_payload, indent=2), encoding="utf-8")
    out_results_file.write_text(json.dumps(results_payload, indent=2), encoding="utf-8")
    return metrics_payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Phase 3 semantic evaluation tracks.")
    parser.add_argument(
        "--tracks",
        nargs="+",
        default=["A"],
        choices=["A", "B", "B-full", "C"],
        help="Tracks to evaluate (LLM tracks must be run one at a time with --execute-llm).",
    )
    parser.add_argument(
        "--execute-llm",
        action="store_true",
        help="Explicit opt-in required to invoke local Ollama / Qwen3-8B for Tracks B, B-full, or C.",
    )
    parser.add_argument(
        "--no-resume",
        action="store_true",
        help="Restart a track checkpoint instead of resuming completed case IDs.",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Build comparative metrics JSON across all completed tracks without running inference.",
    )
    parser.add_argument(
        "--counterfactual-c-from-track-b",
        action="store_true",
        help="Run offline counterfactual Track C validation over the completed 56-claim Track B checkpoint without invoking any LLM or OCR.",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Run a single controlled non-overwriting recovery smoke test (requires --execute-llm).",
    )
    parser.add_argument(
        "--smoke-case-id",
        default="CLM-0180",
        help="Case ID to execute in --smoke-test mode (defaults to CLM-0180 to avoid C-7781).",
    )
    parser.add_argument(
        "--smoke-output",
        default=None,
        help="Optional output filename/path for --smoke-test so host artifacts are never overwritten.",
    )
    parser.add_argument(
        "--max-cases",
        type=int,
        default=None,
        help="Maximum number of uncompleted claims to execute in a bounded batch before unloading Qwen.",
    )
    args = parser.parse_args()

    if args.max_cases is not None and args.max_cases < 1:
        raise ValueError("--max-cases must be >= 1.")

    if args.counterfactual_c_from_track_b:
        if args.execute_llm or args.smoke_test or args.compare or args.max_cases is not None:
            raise ValueError(
                "--counterfactual-c-from-track-b is an offline replay over Track B checkpoints and cannot be combined with --execute-llm, --smoke-test, --compare, or --max-cases."
            )
        cf_out = run_counterfactual_c_from_track_b()
        print(
            json.dumps(
                {
                    "phase": cf_out["phase"],
                    "llm_calls_executed": cf_out["llm_calls_executed"],
                    "ocr_reexecuted": cf_out["ocr_reexecuted"],
                    "transition_counts": {k: v["count"] for k, v in cf_out["transition_breakdown"].items() if isinstance(v, dict) and "count" in v},
                    "side_by_side_comparison": cf_out["side_by_side_comparison"],
                },
                indent=2,
            )
        )
        return

    if args.compare:
        if args.max_cases is not None:
            raise ValueError("--max-cases cannot be combined with --compare.")
        comp = build_comparison_report()
        print(json.dumps({"tracks_compared": comp["tracks_compared"], "b_vs_c_delta_counts": {k: len(v) for k, v in comp["b_vs_c_delta"].items()}}, indent=2))
        return

    if args.smoke_test:
        if args.max_cases is not None:
            raise ValueError("--max-cases cannot be combined with --smoke-test.")
        if not args.execute_llm:
            _run_track_llm_guard()
        cases_doc = json.loads((PHASE3_DIR / "semantic_test_cases.json").read_text(encoding="utf-8"))
        gt_doc = json.loads((PHASE3_DIR / "ground_truth_calculations.json").read_text(encoding="utf-8"))
        case_map = {c["case_id"]: c for c in cases_doc["cases"]}
        gt_by_id = {g["case_id"]: g for g in gt_doc["calculations"]}
        cid = args.smoke_case_id
        out_p = Path(args.smoke_output) if args.smoke_output else None
        if out_p is not None and not out_p.is_absolute():
            out_p = PHASE3_DIR / out_p
        smoke_out = run_recovery_smoke_test(case_spec=case_map[cid], gt=gt_by_id[cid], output_path=out_p)
        print(json.dumps({k: smoke_out[k] for k in ("case_id", "completed", "stop_reason", "latency_ms", "runtime_swap_growth_gb", "token_usage_summary", "ollama_runtime_parity", "model_load_overhead", "baseline_a_preload", "baseline_b_postload", "post_inference_memory", "post_unload_memory") if k in smoke_out}, indent=2))
        return

    llm_tracks = [t for t in args.tracks if t != "A"]
    if llm_tracks and not args.execute_llm:
        _run_track_llm_guard()
    if len(llm_tracks) > 1 or (llm_tracks and len(args.tracks) > 1):
        raise ValueError("Hardware safety policy: run only one LLM track at a time (e.g. '--tracks B --execute-llm').")

    cases_doc = json.loads((PHASE3_DIR / "semantic_test_cases.json").read_text(encoding="utf-8"))
    gt_doc = json.loads((PHASE3_DIR / "ground_truth_calculations.json").read_text(encoding="utf-8"))
    cases = cases_doc["cases"]
    gt_by_id = {g["case_id"]: g for g in gt_doc["calculations"]}

    if args.tracks == ["A"]:
        if args.max_cases is not None:
            raise ValueError("--max-cases is only supported for monitored LLM tracks B, B-full, and C.")
        track_a = evaluate_track_a(cases, gt_by_id)
        (PHASE3_DIR / "per_case_results.json").write_text(
            json.dumps(
                {
                    "phase": "phase3_stage2",
                    "tracks_completed": ["A"],
                    "tracks_pending": ["B", "B-full", "C"],
                    "total_cases": len(cases),
                    "results_by_track": {"A": track_a["records"]},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        (PHASE3_DIR / "evaluation_metrics.json").write_text(
            json.dumps(
                {
                    "phase": "phase3_stage2",
                    "tracks_completed": ["A"],
                    "tracks_pending": ["B", "B-full", "C"],
                    "total_cases": len(cases),
                    "tracks": {
                        "A": {
                            "track": track_a["track"],
                            "description": track_a["description"],
                            "metrics": track_a["metrics"],
                            "by_source_type": track_a["by_source_type"],
                            "by_category": track_a["by_category"],
                            "error_category_counts": track_a["error_category_counts"],
                        }
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(json.dumps({"A": track_a["metrics"]}, indent=2))
        return

    track_key = args.tracks[0]
    track_configs = {
        "B": ("b", "B_qwen_planner_deterministic_executors", "Qwen3-8B Planner + deterministic executors", "qwen_planner_deterministic_executors", False),
        "B-full": ("b_full", "B_full_qwen_agent_pipeline", "Full Qwen3-8B multi-agent pipeline (diagnostic track with explicit fallback audit)", "qwen_full_agent_pipeline", False),
        "C": ("c", "C_qwen_plus_independent_validation", "Qwen3-8B Planner + deterministic executors + independent Phase 3 semantic validator", "qwen_planner_deterministic_executors", True),
    }
    slug, track_name, desc, mode, wrap_c = track_configs[track_key]
    out_metrics = run_monitored_llm_track(
        slug=slug,
        track_name=track_name,
        description=desc,
        mode=mode,
        cases=cases,
        gt_by_id=gt_by_id,
        wrap_track_c=wrap_c,
        resume=not args.no_resume,
        max_cases=args.max_cases,
    )
    print(json.dumps(out_metrics, indent=2))


if __name__ == "__main__":
    main()
