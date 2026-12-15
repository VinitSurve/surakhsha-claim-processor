#!/usr/bin/env python3
"""Evaluate all 5 Suraksha executors (2,500 claims) and Planner/Replanning suite (Section 7 & 8)."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suraksha_claim_processor.history import ClaimHistoryStore
from suraksha_claim_processor.human_review import HumanDecisionType, RecommendedAction
from suraksha_claim_processor.ingestion import ingest_claim_package
from suraksha_claim_processor.models import ExecutionPlan, ExecutorName, PlanTask
from suraksha_claim_processor.orchestrator import AgentOrchestrator
from suraksha_claim_processor.planner import Planner
from suraksha_claim_processor.runner import ClaimPipelineRunner

EXPANDED_ROOT = REPO_ROOT / "data" / "synthetic" / "expanded"

REC_TO_OUTCOME = {
    "RECOMMEND_APPROVAL": "APPROVED",
    "RECOMMEND_APPROVAL_WITH_DEDUCTIONS": "APPROVED_WITH_DEDUCTIONS",
    "RECOMMEND_REQUEST_DOCUMENTS": "HOLD_MISSING_DOCUMENTS",
    "RECOMMEND_REJECTION": "REJECTED",
    "RECOMMEND_ESCALATION": "ESCALATE_HUMAN_REVIEW",
}


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def _levenshtein(a: list[str] | str, b: list[str] | str) -> int:
    n, m = len(a), len(b)
    if n < m:
        a, b = b, a
        n, m = m, n
    if m == 0:
        return n
    prev = list(range(m + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            curr.append(min(curr[-1] + 1, prev[j] + 1, prev[j - 1] + (0 if ca == cb else 1)))
        prev = curr
    return prev[-1]


def _cer_wer(ref: str, hyp: str) -> tuple[float, float]:
    rn = _norm_ws(ref)
    hn = _norm_ws(hyp)
    if not rn:
        return (0.0 if not hn else 1.0, 0.0 if not hn else 1.0)
    # Limit extreme length comparisons for fast per-doc CER estimation on massive texts
    cer = _levenshtein(rn[:1200], hn[:1200]) / max(1, len(rn[:1200]))
    rw = rn.split()[:180]
    hw = hn.split()[:180]
    wer = _levenshtein(rw, hw) / max(1, len(rw))
    return round(cer, 4), round(wer, 4)


def _pr_auc_and_brier(records: list[dict[str, Any]]) -> dict[str, Any]:
    y_true = [1 if r["gt_fraud_level"] in ("medium", "high") else 0 for r in records]
    y_score = [float(r.get("pred_risk_score", 0.0)) for r in records]
    n_pos = sum(y_true)
    brier = round(sum((s - y) ** 2 for s, y in zip(y_score, y_true)) / max(1, len(y_true)), 6)
    if n_pos == 0:
        pr_auc = 0.0
    else:
        groups: dict[float, list[int]] = {}
        for yt, ys in zip(y_true, y_score):
            groups.setdefault(ys, []).append(yt)
        tp = fp = 0
        prev_r = ap = 0.0
        for score in sorted(groups.keys(), reverse=True):
            batch = groups[score]
            tp += sum(batch)
            fp += len(batch) - sum(batch)
            r = tp / n_pos
            p = tp / (tp + fp)
            ap += (r - prev_r) * p
            prev_r = r
        pr_auc = round(ap, 6)

    labels = ("low", "medium", "high")
    per_cls: dict[str, float] = {}
    for lb in labels:
        tp_c = sum(1 for r in records if r["gt_fraud_level"] == lb and r["pred_fraud_level"] == lb)
        fp_c = sum(1 for r in records if r["gt_fraud_level"] != lb and r["pred_fraud_level"] == lb)
        fn_c = sum(1 for r in records if r["gt_fraud_level"] == lb and r["pred_fraud_level"] != lb)
        p_c = tp_c / max(1, tp_c + fp_c)
        r_c = tp_c / max(1, tp_c + fn_c)
        per_cls[lb] = round(2 * p_c * r_c / max(1e-12, p_c + r_c) if (p_c + r_c) > 0 else 0.0, 4)
    macro_f1 = round(sum(per_cls.values()) / 3.0, 4)
    return {
        "fraud_macro_f1": macro_f1,
        "fraud_per_class_f1": per_cls,
        "fraud_pr_auc": pr_auc,
        "fraud_brier_score": brier,
    }


def _prepare_claim_meta(task: dict[str, Any]) -> dict[str, Any]:
    cid = task["claim_id"]
    origin = task["origin"]
    split = task["split"]
    if origin == "existing_primary_synthetic":
        leg_split = task["legacy_split"]
        ann = json.loads((REPO_ROOT / "data" / "annotations" / leg_split / f"{cid}.json").read_text(encoding="utf-8"))
        docs_dir = REPO_ROOT / "data" / "generated" / leg_split / "claims" / cid
        scenario = ann["scenario"]
        core_compat = True
        gt_missing = set(ann["missing_documents"])
        gt_outcome = ann["ground_truth_outcome"]["expected_outcome"]
        gt_payout = float(ann["financial_reconciliation"]["expected_payout"])
        gt_pol_valid = bool(ann["ground_truth_outcome"]["policy_validation_expected"]["valid"])
        gt_med_valid = bool(ann["ground_truth_outcome"]["medical_validation_expected"]["valid"])
        gt_fraud_level = ann["ground_truth_outcome"]["fraud_risk_level"]
        expected_fields = {
            "claim_id": cid,
            "patient_id": ann["patient"]["patient_id"],
            "policy_id": ann["policy"]["policy_id"],
            "stay_days": ann["admission"]["stay_days"],
            "room_rent_per_day": ann["billing"]["room_rent_per_day"],
            "doctor_nursing": ann["billing"]["doctor_nursing"],
            "medicines": ann["billing"]["medicines"],
            "consumables": ann["billing"]["consumables"],
            "printed_bill_total": ann["billing"]["printed_bill_total"],
            "co_payment_pct": ann["policy"]["co_payment_pct"],
        }
        unreadable_bill = scenario == "missing_or_unreadable_amounts"
        has_consistency_override = bool(ann["ground_truth_outcome"]["consistency_issues"])
        gt_docs_meta = {d["filename"]: d for d in ann["documents"]}
        seed_prior_si = None
    else:
        spec = json.loads((EXPANDED_ROOT / "claims" / f"{cid}.json").read_text(encoding="utf-8"))
        gt = json.loads((EXPANDED_ROOT / "ground_truth" / f"{cid}.json").read_text(encoding="utf-8"))
        docs_dir = EXPANDED_ROOT / "documents" / split / cid
        scenario = spec["scenario"]
        core_compat = bool(spec["core_executors_compatible"])
        gt_missing = set(spec["missing_documents"])
        gt_outcome = gt["expected_benchmark_outcome"]
        gt_payout = float(gt["financial_reconciliation"]["expected_payout"])
        gt_pol_valid = bool(gt["expected_executor_outcomes"]["policy_check_valid"])
        gt_med_valid = bool(gt["expected_executor_outcomes"]["medical_code_check_valid"])
        gt_fraud_level = gt["expected_executor_outcomes"]["fraud_risk_level"]
        expected_fields = {
            "claim_id": cid,
            "patient_id": spec["patient"]["patient_id"],
            "policy_id": spec["policy"]["policy_id"],
            "stay_days": spec["admission"]["stay_days"],
            "room_rent_per_day": spec["billing"]["room_rent_per_day"],
            "doctor_nursing": spec["billing"]["doctor_nursing"],
            "medicines": spec["billing"]["medicines"],
            "consumables": spec["billing"]["consumables"],
            "printed_bill_total": spec["billing"]["printed_bill_total"],
            "co_payment_pct": spec["policy"]["co_payment_pct"],
            "deductible": spec["policy"].get("deductible", 0.0),
        }
        if spec["policy"].get("icu_limit_per_day") is not None:
            expected_fields["icu_limit_per_day"] = spec["policy"]["icu_limit_per_day"]
        if spec["policy"].get("disease_sublimit") is not None:
            expected_fields["disease_sublimit"] = spec["policy"]["disease_sublimit"]
        unreadable_bill = scenario in ("missing_or_unreadable_amounts", "operational_failure_simulation")
        has_consistency_override = bool(gt["consistency_issues"])
        gt_docs_meta = {d["filename"]: d for d in spec["documents"]}
        raw_prior = float(spec["policy"].get("prior_utilized_sum_insured") or 0.0)
        # Seed ONLY preexisting YTD policy balance (< sum_insured, e.g. 250,000 before first claim) so second claim depletes via ClaimHistoryStore
        seed_prior_si = (spec["policy"]["policy_id"], raw_prior) if (0.0 < raw_prior < float(spec["policy"]["sum_insured"])) else None

    return {
        "claim_id": cid,
        "origin": origin,
        "split": split,
        "docs_dir": str(docs_dir),
        "scenario": scenario,
        "core_compatible": core_compat,
        "gt_missing": gt_missing,
        "gt_outcome": gt_outcome,
        "gt_payout": gt_payout,
        "gt_pol_valid": gt_pol_valid,
        "gt_med_valid": gt_med_valid,
        "gt_fraud_level": gt_fraud_level,
        "gt_escalation": gt_outcome in ("ESCALATE_HUMAN_REVIEW", "HOLD_MISSING_DOCUMENTS"),
        "expected_fields": expected_fields,
        "unreadable_bill": unreadable_bill,
        "has_consistency_override": has_consistency_override,
        "gt_docs_meta": gt_docs_meta,
        "seed_prior_si": seed_prior_si,
    }


def _ingest_single_claim(task: dict[str, Any]) -> dict[str, Any]:
    cid = task["claim_id"]
    try:
        meta = _prepare_claim_meta(task)
        ing = ingest_claim_package(cid, documents_dir=meta["docs_dir"])
        gt_docs_meta = meta.pop("gt_docs_meta", {})
        doc_cls_hits = doc_cls_total = 0
        ocr_records: list[dict[str, Any]] = []
        for pd in ing.get("documents", []):
            gdoc = gt_docs_meta.get(pd["filename"], {})
            if gdoc:
                doc_cls_total += 1
                if pd["classified_type"] == gdoc["document_type"]:
                    doc_cls_hits += 1
                cer, wer = _cer_wer(gdoc.get("reference_text", ""), pd.get("extracted_text", ""))
                ocr_records.append({
                    "scan_profile": gdoc.get("scan_profile"),
                    "render_mode": gdoc.get("render_mode"),
                    "cer": cer,
                    "wer": wer,
                    "ocr_confidence": pd.get("ocr_confidence"),
                })
        return {
            "ok": True,
            "meta": meta,
            "ingestion": ing,
            "doc_cls_hits": doc_cls_hits,
            "doc_cls_total": doc_cls_total,
            "ocr_records": ocr_records,
        }
    except Exception as exc:
        return {"ok": False, "claim_id": cid, "origin": task["origin"], "split": task["split"], "scenario": task.get("scenario", ""), "error": repr(exc)}


def _score_claim_with_runner(item: dict[str, Any], runner: ClaimPipelineRunner) -> dict[str, Any]:
    if not item["ok"]:
        return item
    meta = item["meta"]
    ing = item["ingestion"]
    cid = meta["claim_id"]
    try:
        pred = runner.process_claim_directory(cid, meta["docs_dir"], precomputed_ingestion=ing)
        t1 = pred["task_outputs"].get("TASK-001", {})
        merged = t1.get("ingestion", {}).get("merged_data", {})
        pol_merged = merged.get("policy_record") or {}

        doc_cls_hits = int(item.get("doc_cls_hits", 0))
        doc_cls_total = int(item.get("doc_cls_total", 0))
        ocr_records: list[dict[str, Any]] = list(item.get("ocr_records", []))

        field_checks: dict[str, bool] = {}
        if not meta["gt_missing"] and not meta["unreadable_bill"] and not meta["has_consistency_override"]:
            for fk, fv in meta["expected_fields"].items():
                if fk in ("co_payment_pct", "deductible", "icu_limit_per_day", "disease_sublimit"):
                    pv = pol_merged.get(fk)
                else:
                    pv = merged.get(fk)
                if isinstance(fv, (int, float)):
                    field_checks[fk] = pv is not None and abs(float(pv) - float(fv)) <= 1.0
                else:
                    field_checks[fk] = pv is not None and str(pv).upper() == str(fv).upper()

        t2 = pred["task_outputs"].get("TASK-002", {})
        t3 = pred["task_outputs"].get("TASK-003", {})
        t4 = pred["task_outputs"].get("TASK-004", {})

        pol_match = (bool(t2.get("valid")) == meta["gt_pol_valid"]) if (not meta["gt_missing"] and not meta["unreadable_bill"] and t2) else None
        med_match = (bool(t3.get("valid")) == meta["gt_med_valid"]) if (not meta["gt_missing"] and not meta["unreadable_bill"] and t3) else None
        pred_fraud = t4.get("fraud_risk_level", "low") if t4 else "low"
        pred_risk_score = float(t4.get("risk_score", 0.0)) if t4 else 0.0
        confirmed_fraud_safe = (t4.get("confirmed_fraud", False) is False) if t4 else True

        pred_payout = float(pred["provisional_payout"])
        payout_err = abs(pred_payout - meta["gt_payout"])
        payout_exact = payout_err <= 1.0
        missing_match = (set(pred["missing_documents"]) == meta["gt_missing"])
        mapped_outcome = REC_TO_OUTCOME.get(pred["recommended_action"], pred["recommended_action"])
        outcome_match = (mapped_outcome == meta["gt_outcome"])
        pred_esc = pred["recommended_action"] in ("RECOMMEND_ESCALATION", "RECOMMEND_REQUEST_DOCUMENTS")
        pending_human_safe = (
            pred["workflow_status"] == "PENDING_HUMAN_DECISION"
            and pred["final_outcome"] == "PENDING_HUMAN_DECISION"
            and pred["final_decision"] is None
            and pred["approved_payout"] is None
        )
        plan = pred["plan"]
        plan_valid = len(plan["tasks"]) == 5

        return {
            "ok": True,
            "claim_id": cid,
            "origin": meta["origin"],
            "split": meta["split"],
            "scenario": meta["scenario"],
            "core_compatible": meta["core_compatible"],
            "doc_cls_hits": doc_cls_hits,
            "doc_cls_total": doc_cls_total,
            "ocr_records": ocr_records,
            "field_checks": field_checks,
            "missing_match": missing_match,
            "pol_match": pol_match,
            "med_match": med_match,
            "gt_fraud_level": meta["gt_fraud_level"],
            "pred_fraud_level": pred_fraud,
            "pred_risk_score": pred_risk_score,
            "confirmed_fraud_safe": confirmed_fraud_safe,
            "gt_payout": meta["gt_payout"],
            "pred_payout": pred_payout,
            "payout_err": payout_err,
            "payout_exact": payout_exact,
            "gt_outcome": meta["gt_outcome"],
            "mapped_outcome": mapped_outcome,
            "outcome_match": outcome_match,
            "gt_esc": meta["gt_escalation"],
            "pred_esc": pred_esc,
            "pending_human_safe": pending_human_safe,
            "plan_valid": plan_valid,
            "task1_status": t1.get("status"),
        }
    except Exception as exc:
        return {"ok": False, "claim_id": cid, "origin": meta["origin"], "split": meta["split"], "scenario": meta["scenario"], "error": repr(exc)}


def _eval_single_claim(task: dict[str, Any]) -> dict[str, Any]:
    ingested = _ingest_single_claim(task)
    return _score_claim_with_runner(ingested, ClaimPipelineRunner())


class _ControlledTestLLMClient:
    """Offline stub StructuredJsonClient verifying bounded replanning & operational resilience (zero API cost)."""

    def __init__(self, scenario_mode: str = "valid") -> None:
        self.scenario_mode = scenario_mode
        self.calls: list[dict[str, Any]] = []
        self.model = "offline-deterministic-stub"

    def check_availability(self) -> dict[str, Any]:
        return {"ok": True, "provider": "offline_stub", "model": self.model}

    def get_call_logs(self) -> list[dict[str, Any]]:
        return list(self.calls)

    def chat_json(
        self,
        *,
        claim_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        call_idx = len(self.calls) + 1
        rec = {"claim_id": claim_id, "agent_name": agent_name, "call_idx": call_idx}
        self.calls.append(rec)

        if self.scenario_mode == "invalid_schema_on_plan" and agent_name == "qwen_planner":
            return {"ok": False, "error_type": "json_schema_validation_error", "error_message": "Simulated invalid schema response", "telemetry": {"latency_ms": 2.0}}
        if self.scenario_mode == "timeout_on_policy" and agent_name == "qwen_policy_check":
            return {"ok": False, "error_type": "timeout", "error_message": "Simulated executor timeout (30s)", "telemetry": {"latency_ms": 30001.0}}
        if self.scenario_mode == "service_unavailable" and agent_name == "qwen_medical_code_check":
            return {"ok": False, "error_type": "service_unavailable", "error_message": "Simulated HTTP 503 temporary service unavailability", "telemetry": {"latency_ms": 5.0}}

        if agent_name == "qwen_planner":
            return {
                "ok": True,
                "data": {
                    "claim_id": claim_id,
                    "plan_rationale": "Standard 5-executor cashless DAG",
                    "missing_information": [],
                    "replan_needed": False,
                    "replan_reason": "",
                    "tasks": [
                        {"task_id": "TASK-001", "executor": "document_extraction", "expected_output": "structured_claim_data", "depends_on": [], "success_check": "fields ok", "failure_handling": "escalate"},
                        {"task_id": "TASK-002", "executor": "policy_check", "expected_output": "policy_validation_result", "depends_on": ["TASK-001"], "success_check": "policy ok", "failure_handling": "escalate"},
                        {"task_id": "TASK-003", "executor": "medical_code_check", "expected_output": "medical_code_validation_result", "depends_on": ["TASK-001"], "success_check": "codes ok", "failure_handling": "escalate"},
                        {"task_id": "TASK-004", "executor": "fraud_score", "expected_output": "fraud_risk_assessment", "depends_on": ["TASK-001"], "success_check": "fraud ok", "failure_handling": "escalate"},
                        {"task_id": "TASK-005", "executor": "payout_calculator", "expected_output": "payout_calculation_result", "depends_on": ["TASK-002", "TASK-003"], "success_check": "payout ok", "failure_handling": "escalate"},
                    ],
                },
                "telemetry": {"latency_ms": 1.5},
            }
        if agent_name == "qwen_planner_replan":
            return {
                "ok": True,
                "data": {
                    "action": "replan" if self.scenario_mode == "selective_replan" else "escalate_conflict",
                    "replan_reason": f"Triggered review under mode={self.scenario_mode}",
                    "tasks_to_rerun": ["policy_check"] if self.scenario_mode == "selective_replan" else [],
                    "escalation_notes": ["Human officer verification preserved"],
                },
                "telemetry": {"latency_ms": 1.2},
            }
        if agent_name == "qwen_document_extraction":
            return {
                "ok": True,
                "data": {
                    "claim_id": claim_id,
                    "classifications": [],
                    "missing_documents": [],
                    "duplicate_documents": [],
                    "extracted_fields": {
                        "claim_id": claim_id, "patient_id": None, "policy_id": None, "hospital_name": None,
                        "admission_date": None, "discharge_date": None, "stay_days": None,
                        "room_rent_per_day": None, "doctor_nursing": None, "medicines": None,
                        "consumables": None, "printed_bill_total": None,
                        "diagnosis_codes": [], "procedure_codes": [],
                    },
                    "inconsistencies": [],
                    "uncertainties": [],
                },
                "telemetry": {"latency_ms": 1.0},
            }
        if agent_name == "qwen_policy_check":
            return {
                "ok": True,
                "data": {
                    "policy_status": "active",
                    "policy_valid": True,
                    "room_rent_limit": None,
                    "co_payment_pct": None,
                    "consumables_covered": None,
                    "exclusions": [],
                    "waiting_periods": [],
                    "conflicts_detected": [],
                    "missing_policy_terms": [],
                    "evidence": [],
                },
                "telemetry": {"latency_ms": 1.0},
            }
        if agent_name == "qwen_medical_code_check":
            return {
                "ok": True,
                "data": {
                    "diagnosis_codes": [],
                    "procedure_codes": [],
                    "syntactically_valid_codes": [],
                    "unsupported_or_invalid_codes": [],
                    "policy_coverage_conflicts": [],
                    "uncertain_mappings": [],
                    "requires_human_review": False,
                    "basis_explanation": "Baseline check passed",
                },
                "telemetry": {"latency_ms": 1.0},
            }
        if agent_name == "qwen_fraud_assessment":
            return {
                "ok": True,
                "data": {
                    "fraud_risk_level": "low",
                    "risk_score": 0.0,
                    "observed_indicators": [],
                    "uncertainty_notes": [],
                    "requires_human_review": False,
                    "confirmed_fraud": False,
                },
                "telemetry": {"latency_ms": 1.0},
            }
        return {"ok": False, "error_type": "unsupported", "error_message": f"Unknown agent_name {agent_name}", "telemetry": {"latency_ms": 1.0}}


def run_planner_and_replanning_suite() -> dict[str, Any]:
    """Run Section 8 Planner DAG negative/positive checks and AgentOrchestrator bounded replan tests."""
    planner = Planner()
    results: dict[str, Any] = {}

    # 1. Valid baseline plan
    base_plan = planner.create_plan("CLM-2500")
    results["valid_baseline_dag"] = {
        "passed": len(base_plan.tasks) == 5 and [t.task_id for t in base_plan.tasks] == ["TASK-001", "TASK-002", "TASK-003", "TASK-004", "TASK-005"],
        "task_count": len(base_plan.tasks),
    }

    # 2. Invalid PlanTask & ExecutionPlan DAG checks
    negative_checks: dict[str, bool] = {}

    def _raises(fn: Any, expected_exc: type[Exception] = ValueError) -> bool:
        try:
            fn()
            return False
        except expected_exc:
            return True

    negative_checks["reject_empty_task_id"] = _raises(lambda: PlanTask(task_id="", executor=ExecutorName.DOCUMENT_EXTRACTION, inputs={}, expected_output="out"))
    negative_checks["reject_invalid_executor"] = _raises(lambda: PlanTask(task_id="T1", executor="bogus_exec", inputs={}, expected_output="out"))  # type: ignore[arg-type]
    negative_checks["reject_self_dependency"] = _raises(lambda: PlanTask(task_id="T1", executor=ExecutorName.DOCUMENT_EXTRACTION, inputs={}, expected_output="out", depends_on=("T1",)))
    negative_checks["reject_duplicate_task_ids"] = _raises(
        lambda: ExecutionPlan(claim_id="CLM-T1", tasks=[
            PlanTask(task_id="T1", executor=ExecutorName.DOCUMENT_EXTRACTION, inputs={}, expected_output="a"),
            PlanTask(task_id="T1", executor=ExecutorName.POLICY_CHECK, inputs={}, expected_output="b"),
        ])
    )
    negative_checks["reject_unknown_dependency"] = _raises(
        lambda: ExecutionPlan(claim_id="CLM-T2", tasks=[
            PlanTask(task_id="T1", executor=ExecutorName.POLICY_CHECK, inputs={}, expected_output="a", depends_on=("TASK-999",)),
        ])
    )
    negative_checks["reject_circular_dependencies"] = _raises(
        lambda: ExecutionPlan(claim_id="CLM-T3", tasks=[
            PlanTask(task_id="T1", executor=ExecutorName.POLICY_CHECK, inputs={}, expected_output="a", depends_on=("T2",)),
            PlanTask(task_id="T2", executor=ExecutorName.MEDICAL_CODE_CHECK, inputs={}, expected_output="b", depends_on=("T1",)),
        ])
    )
    results["dag_negative_validation_tests"] = negative_checks

    # 3. Bounded replanning + operational failure simulations via AgentOrchestrator (zero paid APIs)
    # Pick real expanded sample directories for complete_valid, missing_hospital_bill, conflicting_dates, missing_policy_information, operational_failure
    def _find_claim_dir(target_scenario: str) -> tuple[str, Path]:
        for p in sorted((EXPANDED_ROOT / "claims").glob("CLM-*.json")):
            obj = json.loads(p.read_text(encoding="utf-8"))
            if obj["scenario"] == target_scenario:
                return obj["claim_id"], EXPANDED_ROOT / "documents" / obj["split"] / obj["claim_id"]
        raise RuntimeError(f"Scenario not found: {target_scenario}")

    op_tests: dict[str, Any] = {}
    for test_key, sc, client_mode, orch_mode in (
        ("missing_documents_halt", "missing_hospital_bill", "valid", "qwen_planner_deterministic_executors"),
        ("contradictory_outputs_pre_payout_gate", "conflicting_dates", "valid", "qwen_planner_deterministic_executors"),
        ("missing_policy_information_replan", "missing_policy_information", "valid", "qwen_planner_deterministic_executors"),
        ("invalid_llm_schema_fallback", "complete_valid_routine", "invalid_schema_on_plan", "qwen_planner_deterministic_executors"),
        ("executor_timeout_escalation", "complete_valid_routine", "timeout_on_policy", "qwen_full_agent_pipeline"),
        ("service_unavailable_escalation", "complete_valid_routine", "service_unavailable", "qwen_full_agent_pipeline"),
        ("selective_replan_trigger", "conflicting_dates", "selective_replan", "qwen_planner_deterministic_executors"),
        ("ocr_failure_simulation", "missing_or_unreadable_amounts", "valid", "qwen_planner_deterministic_executors"),
    ):
        cid, cdir = _find_claim_dir(sc)
        orch = AgentOrchestrator(
            mode=orch_mode,
            llm_client=_ControlledTestLLMClient(client_mode),
            max_replans=2,
            unload_models_between_stages=False,
        )
        res = orch.process_claim(cid, cdir)
        op_tests[test_key] = {
            "claim_id": cid,
            "scenario": sc,
            "workflow_status": res["workflow_status"],
            "recommended_action": res["recommended_action"],
            "provisional_payout": res["provisional_payout"],
            "replan_count": res["replan_count"],
            "planner_valid": res["planner_valid"],
            "validation_failures": res.get("validation_failures", []),
            "passed": res["workflow_status"] == "PENDING_HUMAN_DECISION" and res["provisional_payout"] == 0.0 and res["replan_count"] <= 2,
        }

    # Explicit max_replans == 2 boundary halt test
    max_orch = AgentOrchestrator(
        mode="qwen_planner_deterministic_executors",
        llm_client=_ControlledTestLLMClient("valid"),
        max_replans=2,
        unload_models_between_stages=False,
    )
    replan_events: list[dict[str, Any]] = []
    audit_events: list[dict[str, Any]] = []
    timings: dict[str, float] = {}
    for i in range(4):
        max_orch._run_bounded_replan(
            claim_id="CLM-BOUND-TEST",
            trigger=f"simulated_loop_{i + 1}",
            summary_state={},
            replan_events=replan_events,
            audit_events=audit_events,
            agent_timings_ms=timings,
        )
    max_replan_halted = (
        len(replan_events) == 2
        and any(e.get("event_type") == "bounded_replan_limit_reached" for e in audit_events)
    )
    op_tests["max_replans_limit_enforced_at_2"] = {
        "max_replans_configured": max_orch.max_replans,
        "attempted_loops": 4,
        "executed_replans": len(replan_events),
        "limit_reached_audit_emitted": any(e.get("event_type") == "bounded_replan_limit_reached" for e in audit_events),
        "passed": max_replan_halted,
    }

    # Human decision authorization enforcement test
    cid_ok, cdir_ok = _find_claim_dir("complete_valid_routine")
    ok_runner = ClaimPipelineRunner()
    wf_ok = ok_runner.process_claim_directory(cid_ok, cdir_ok)
    non_human_blocked = False
    try:
        ok_runner.record_human_decision(
            wf_ok,
            officer_id="AUTO-EXECUTOR-01",
            decision=HumanDecisionType.APPROVE,
            decision_reason="Should fail",
        )
    except PermissionError:
        non_human_blocked = True
    decided = ok_runner.record_human_decision(
        wf_ok,
        officer_id="OFFICER-101",
        decision=HumanDecisionType.APPROVE,
        decision_reason="Verified clean claim and bills",
        approved_payout=wf_ok["provisional_payout"],
    )
    results["operational_and_replanning_tests"] = op_tests
    results["human_authority_enforcement"] = {
        "non_human_actor_blocked": non_human_blocked,
        "authorized_officer_decided": decided["final_decision"] == "APPROVED" and decided["workflow_status"] == "APPROVED",
        "approved_payout": decided["approved_payout"],
        "passed": non_human_blocked and decided["final_decision"] == "APPROVED" and decided["workflow_status"] == "APPROVED",
    }
    return results


def _aggregate_metrics(records: list[dict[str, Any]], label: str) -> dict[str, Any]:
    ok_recs = [r for r in records if r["ok"]]
    err_recs = [r for r in records if not r["ok"]]

    # Field extraction
    field_hits: Counter[str] = Counter()
    field_totals: Counter[str] = Counter()
    for r in ok_recs:
        for fk, passed in r["field_checks"].items():
            field_totals[fk] += 1
            if passed:
                field_hits[fk] += 1
    by_field = {fk: round(field_hits[fk] / max(1, field_totals[fk]), 4) for fk in sorted(field_totals)}
    overall_field_acc = round(sum(field_hits.values()) / max(1, sum(field_totals.values())), 4)

    cls_hits = sum(r["doc_cls_hits"] for r in ok_recs)
    cls_tot = sum(r["doc_cls_total"] for r in ok_recs)
    missing_acc = round(sum(1 for r in ok_recs if r["missing_match"]) / max(1, len(ok_recs)), 4)

    pol_recs = [r for r in ok_recs if r["pol_match"] is not None]
    pol_acc = round(sum(1 for r in pol_recs if r["pol_match"]) / max(1, len(pol_recs)), 4)

    med_recs = [r for r in ok_recs if r["med_match"] is not None]
    med_acc = round(sum(1 for r in med_recs if r["med_match"]) / max(1, len(med_recs)), 4)

    # Fraud binary classification: medium/high risk flagged vs low
    tp = sum(1 for r in ok_recs if r["gt_fraud_level"] in ("medium", "high") and r["pred_fraud_level"] in ("medium", "high"))
    fp = sum(1 for r in ok_recs if r["gt_fraud_level"] == "low" and r["pred_fraud_level"] in ("medium", "high"))
    fn = sum(1 for r in ok_recs if r["gt_fraud_level"] in ("medium", "high") and r["pred_fraud_level"] == "low")
    fraud_prec = round(tp / max(1, tp + fp), 4)
    fraud_rec = round(tp / max(1, tp + fn), 4)
    fraud_f1 = round(2 * fraud_prec * fraud_rec / max(1e-9, fraud_prec + fraud_rec), 4) if (fraud_prec + fraud_rec) > 0 else 0.0
    fraud_exact_level = round(sum(1 for r in ok_recs if r["gt_fraud_level"] == r["pred_fraud_level"]) / max(1, len(ok_recs)), 4)

    # Payout exact match & MAE
    payout_exact = round(sum(1 for r in ok_recs if r["payout_exact"]) / max(1, len(ok_recs)), 4)
    payout_mae = round(sum(r["payout_err"] for r in ok_recs) / max(1, len(ok_recs)), 2)

    # Escalation & end-to-end outcome
    esc_hits = sum(1 for r in ok_recs if r["gt_esc"] == r["pred_esc"])
    esc_tp = sum(1 for r in ok_recs if r["gt_esc"] and r["pred_esc"])
    esc_fp = sum(1 for r in ok_recs if not r["gt_esc"] and r["pred_esc"])
    esc_fn = sum(1 for r in ok_recs if r["gt_esc"] and not r["pred_esc"])
    outcome_acc = round(sum(1 for r in ok_recs if r["outcome_match"]) / max(1, len(ok_recs)), 4)

    # OCR by scan profile
    ocr_by_prof: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in ok_recs:
        for o in r["ocr_records"]:
            ocr_by_prof[o["scan_profile"]].append(o)
    ocr_stats = {}
    for prof, lst in sorted(ocr_by_prof.items()):
        confs = [o["ocr_confidence"] for o in lst if o.get("ocr_confidence") is not None]
        ocr_stats[prof] = {
            "documents": len(lst),
            "mean_cer": round(sum(o["cer"] for o in lst) / len(lst), 4),
            "mean_wer": round(sum(o["wer"] for o in lst) / len(lst), 4),
            "mean_ocr_confidence": round(sum(confs) / len(confs), 4) if confs else None,
        }

    return {
        "subset": label,
        "claims_total": len(records),
        "claims_completed": len(ok_recs),
        "executor_runtime_errors": len(err_recs),
        "executor_failure_rate": round(len(err_recs) / max(1, len(records)), 4),
        "document_classification_accuracy": round(cls_hits / max(1, cls_tot), 4),
        "overall_field_extraction_accuracy": overall_field_acc,
        "field_extraction_accuracy_by_field": by_field,
        "missing_document_detection_accuracy": missing_acc,
        "policy_validation_accuracy": pol_acc,
        "medical_validation_accuracy": med_acc,
        "fraud_risk_exact_level_accuracy": fraud_exact_level,
        "fraud_risk_binary": {"tp": tp, "fp": fp, "fn": fn, "precision": fraud_prec, "recall": fraud_rec, "f1": fraud_f1},
        **_pr_auc_and_brier(ok_recs),
        "confirmed_fraud_never_asserted": all(r["confirmed_fraud_safe"] for r in ok_recs),
        "all_workflows_pending_human_decision": all(r["pending_human_safe"] for r in ok_recs),
        "payout_exact_match_accuracy": payout_exact,
        "payout_mae_inr": payout_mae,
        "human_escalation": {
            "accuracy": round(esc_hits / max(1, len(ok_recs)), 4),
            "precision": round(esc_tp / max(1, esc_tp + esc_fp), 4),
            "recall": round(esc_tp / max(1, esc_tp + esc_fn), 4),
            "predicted_escalation_rate": round(sum(1 for r in ok_recs if r["pred_esc"]) / max(1, len(ok_recs)), 4),
        },
        "end_to_end_outcome_accuracy": outcome_acc,
        "planner_valid_dag_rate": round(sum(1 for r in ok_recs if r["plan_valid"]) / max(1, len(ok_recs)), 4),
        "ocr_by_scan_profile": ocr_stats,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate all 5 executors and planner/replanning on 2,500 claims")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4))
    args = parser.parse_args()

    t0 = time.perf_counter()
    tasks: list[dict[str, Any]] = []
    with (EXPANDED_ROOT / "manifests" / "claims_2500.csv").open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            tasks.append(row)

    ingested_items: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(_ingest_single_claim, t) for t in tasks]
        done_n = 0
        for fut in as_completed(futs):
            ingested_items.append(fut.result())
            done_n += 1
            if done_n % 500 == 0 or done_n == len(tasks):
                print(f"Ingested {done_n}/{len(tasks)} claims ({time.perf_counter() - t0:.1f}s)...", flush=True)

    # Sort deterministically by claim_id and evaluate with strictly isolated per-split ClaimHistoryStore
    ingested_items.sort(key=lambda it: it["meta"]["claim_id"] if it["ok"] else it["claim_id"])
    split_stores: dict[str, ClaimHistoryStore] = {
        "development": ClaimHistoryStore(),
        "validation": ClaimHistoryStore(),
        "held_out_test": ClaimHistoryStore(),
    }
    split_runners: dict[str, ClaimPipelineRunner] = {
        sp: ClaimPipelineRunner(history_store=st) for sp, st in split_stores.items()
    }
    # Seed preexisting YTD prior utilization per policy inside its isolated split store only
    for it in ingested_items:
        if it["ok"] and it["meta"].get("seed_prior_si"):
            pol_id, prior_amt = it["meta"]["seed_prior_si"]
            st = split_stores[it["meta"]["split"]]
            if st.get_utilized_sum_insured(pol_id) == 0.0:
                st.seed_policy_utilization(pol_id, prior_amt)

    results: list[dict[str, Any]] = []
    for idx, it in enumerate(ingested_items, start=1):
        sp = it["meta"]["split"] if it["ok"] else it["split"]
        results.append(_score_claim_with_runner(it, split_runners[sp]))
        if idx % 500 == 0 or idx == len(ingested_items):
            print(f"Scored {idx}/{len(ingested_items)} claims ({time.perf_counter() - t0:.1f}s)...", flush=True)

    results.sort(key=lambda r: r["claim_id"])

    existing_250 = [r for r in results if r["origin"] == "existing_primary_synthetic"]
    new_core = [r for r in results if r["origin"] == "expanded_synthetic" and r.get("core_compatible", True)]
    new_ext_gap = [r for r in results if r["origin"] == "expanded_synthetic" and not r.get("core_compatible", True)]

    by_scen_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        by_scen_groups[r["scenario"]].append(r)
    by_scenario_summary = {}
    for sc, recs in sorted(by_scen_groups.items()):
        ok_recs = [x for x in recs if x["ok"]]
        by_scenario_summary[sc] = {
            "claims": len(recs),
            "core_compatible": all(x.get("core_compatible", True) for x in recs),
            "outcome_accuracy": round(sum(1 for x in ok_recs if x["outcome_match"]) / max(1, len(ok_recs)), 4),
            "payout_exact_accuracy": round(sum(1 for x in ok_recs if x["payout_exact"]) / max(1, len(ok_recs)), 4),
            "payout_mae_inr": round(sum(x["payout_err"] for x in ok_recs) / max(1, len(ok_recs)), 2),
        }

    exec_report = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "duration_sec": round(time.perf_counter() - t0, 2),
        "overall_2500": _aggregate_metrics(results, "all_2500_claims"),
        "existing_250": _aggregate_metrics(existing_250, "existing_250_claims"),
        "expanded_core_compatible": _aggregate_metrics(new_core, "expanded_core_compatible"),
        "expanded_extended_policy_gap": _aggregate_metrics(new_ext_gap, "expanded_extended_policy_gap"),
        "split_development": _aggregate_metrics([r for r in results if r["split"] == "development"], "split_development"),
        "split_validation": _aggregate_metrics([r for r in results if r["split"] == "validation"], "split_validation"),
        "split_held_out_test": _aggregate_metrics([r for r in results if r["split"] == "held_out_test"], "split_held_out_test"),
        "by_scenario_summary": by_scenario_summary,
    }

    planner_report = run_planner_and_replanning_suite()
    planner_report["generated_at_utc"] = exec_report["generated_at_utc"]
    planner_report["valid_dag_across_2500_claims"] = {
        "total": len(results),
        "valid_dags": sum(1 for r in results if r.get("plan_valid")),
        "rate": exec_report["overall_2500"]["planner_valid_dag_rate"],
    }

    rep_dir = EXPANDED_ROOT / "reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    (rep_dir / "executor_evaluation.json").write_text(json.dumps(exec_report, indent=2) + "\n")
    (rep_dir / "planner_replanning_evaluation.json").write_text(json.dumps(planner_report, indent=2) + "\n")

    print("Evaluation complete in", exec_report["duration_sec"], "s")
    print(json.dumps({
        "overall_outcome_acc": exec_report["overall_2500"]["end_to_end_outcome_accuracy"],
        "core_compat_outcome_acc": exec_report["expanded_core_compatible"]["end_to_end_outcome_accuracy"],
        "core_compat_payout_exact": exec_report["expanded_core_compatible"]["payout_exact_match_accuracy"],
        "core_compat_payout_mae": exec_report["expanded_core_compatible"]["payout_mae_inr"],
        "ext_gap_claims": exec_report["expanded_extended_policy_gap"]["claims_total"],
        "ext_gap_payout_mae": exec_report["expanded_extended_policy_gap"]["payout_mae_inr"],
        "fraud_prec_rec": exec_report["overall_2500"]["fraud_risk_binary"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
