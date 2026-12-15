"""End-to-end Planner-Executor runner for Suraksha claim document packages."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any, Callable, Iterable

from suraksha_claim_processor.document_executor import DocumentExtractionExecutor
from suraksha_claim_processor.executors import (
    FraudScoreExecutor,
    MedicalCodeCheckExecutor,
    PayoutCalculatorExecutor,
    PolicyCheckExecutor,
)
from suraksha_claim_processor.history import ClaimHistoryStore
from suraksha_claim_processor.human_review import (
    WORKFLOW_PENDING_HUMAN_DECISION,
    HumanDecisionAuditLog,
    HumanDecisionType,
    IssueCategory,
    RecommendedAction,
)
from suraksha_claim_processor.models import ExecutorName
from suraksha_claim_processor.planner import Planner


class ClaimPipelineRunner:
    """Executes the Planner DAG against a folder of real claim PDFs.

    All automated runs conclude in ``PENDING_HUMAN_DECISION`` with provisional
    calculations, validation failures, deduction explanations, and evidence.
    Only an authorized human claims officer can issue final claim decisions via
    ``record_human_decision`` / ``HumanDecisionAuditLog``.
    """

    def __init__(
        self,
        *,
        authorized_officers: Iterable[str] | None = None,
        audit_log_path: str | Path | None = None,
        history_store: ClaimHistoryStore | None = None,
    ) -> None:
        self.planner = Planner()
        self.doc_executor = DocumentExtractionExecutor()
        self.policy_executor = PolicyCheckExecutor()
        self.medical_executor = MedicalCodeCheckExecutor()
        self.fraud_executor = FraudScoreExecutor()
        self.payout_executor = PayoutCalculatorExecutor()
        self.history_store = history_store
        self.audit_log = HumanDecisionAuditLog(
            authorized_officers=authorized_officers,
            log_path=audit_log_path,
        )

    def process_claim_directory(
        self,
        claim_id: str,
        documents_dir: str | Path,
        *,
        ocr_backend: str = "tesseract",
        glm_ocr_adapter: Any | None = None,
        unload_glm_after_ocr: bool = False,
        precomputed_ingestion: dict[str, Any] | None = None,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Create a Planner DAG and run all automated executors in dependency order."""

        def _emit(payload: dict[str, Any]) -> None:
            if progress_callback is not None:
                progress_callback(payload)

        _emit({"event": "planner_started", "claim_id": claim_id, "mode": "sequential"})
        plan = self.planner.create_plan(claim_id)
        _emit(
            {
                "event": "planner_completed",
                "claim_id": claim_id,
                "task_count": len(plan.tasks),
                "tasks": [t.task_id for t in plan.tasks],
            }
        )
        tasks_by_id = {t.task_id: t for t in plan.tasks}
        dependents: dict[str, list[str]] = {t.task_id: [] for t in plan.tasks}
        in_degree: dict[str, int] = {t.task_id: len(t.depends_on) for t in plan.tasks}
        for t in plan.tasks:
            for dep in t.depends_on:
                dependents[dep].append(t.task_id)

        ready = deque(tid for tid, deg in in_degree.items() if deg == 0)
        outputs: dict[str, dict[str, Any]] = {}
        trace: list[dict[str, Any]] = []
        aborted_reason: str | None = None

        while ready:
            tid = ready.popleft()
            task = tasks_by_id[tid]

            if aborted_reason is not None:
                trace.append(
                    {
                        "task_id": tid,
                        "executor": task.executor.value,
                        "status": "skipped",
                        "reason": aborted_reason,
                    }
                )
                _emit(
                    {
                        "event": "task_skipped",
                        "task_id": tid,
                        "executor": task.executor.value,
                        "reason": aborted_reason,
                    }
                )
                for dep in dependents[tid]:
                    in_degree[dep] -= 1
                    if in_degree[dep] == 0:
                        ready.append(dep)
                continue

            _emit(
                {
                    "event": "task_started",
                    "task_id": tid,
                    "executor": task.executor.value,
                    "depends_on": list(task.depends_on),
                }
            )
            if task.executor == ExecutorName.DOCUMENT_EXTRACTION:
                res = self.doc_executor.execute(
                    claim_id,
                    documents_dir=None if precomputed_ingestion is not None else documents_dir,
                    ocr_backend=ocr_backend,
                    glm_ocr_adapter=glm_ocr_adapter,
                    unload_glm_after_ocr=unload_glm_after_ocr,
                    ingestion_report=precomputed_ingestion,
                )
                outputs[tid] = res
                trace.append(
                    {
                        "task_id": tid,
                        "executor": task.executor.value,
                        "status": res["status"],
                        "failure_reason": res.get("failure_reason"),
                    }
                )
                if res["status"] != "success":
                    aborted_reason = res.get("failure_reason") or "document_extraction_failed"
            elif task.executor == ExecutorName.POLICY_CHECK:
                claim_data = outputs["TASK-001"]["data"]
                pol_rec = claim_data.get("policy_record") or {}
                pol_id = pol_rec.get("policy_id") or claim_data.get("policy_id")
                prior_si = (
                    self.history_store.get_utilized_sum_insured(pol_id, exclude_claim_id=claim_id)
                    if self.history_store is not None
                    else None
                )
                res = self.policy_executor.execute(claim_data, prior_utilized_sum_insured=prior_si)
                outputs[tid] = res
                trace.append(
                    {
                        "task_id": tid,
                        "executor": task.executor.value,
                        "status": res["status"],
                        "valid": res["valid"],
                        "issue_categories": res.get("issue_categories", []),
                    }
                )
            elif task.executor == ExecutorName.MEDICAL_CODE_CHECK:
                ext_out = outputs["TASK-001"]
                claim_data = ext_out["data"]
                issues = ext_out.get("ingestion", {}).get("consistency_issues", [])
                res = self.medical_executor.execute(
                    claim_data["diagnosis_codes"],
                    claim_data["procedure_codes"],
                    consistency_issues=issues,
                )
                outputs[tid] = res
                trace.append(
                    {
                        "task_id": tid,
                        "executor": task.executor.value,
                        "status": res["status"],
                        "valid": res["valid"],
                        "issue_categories": res.get("issue_categories", []),
                    }
                )
            elif task.executor == ExecutorName.FRAUD_SCORE:
                ext_out = outputs["TASK-001"]
                ing = ext_out.get("ingestion", {})
                c_data = ext_out["data"]
                overlaps = (
                    self.history_store.find_overlapping_claims(
                        patient_id=c_data.get("patient_id"),
                        admission_date=c_data.get("admission_date"),
                        discharge_date=c_data.get("discharge_date"),
                        exclude_claim_id=claim_id,
                    )
                    if self.history_store is not None
                    else None
                )
                res = self.fraud_executor.execute(
                    c_data,
                    consistency_issues=ing.get("consistency_issues", []),
                    duplicate_documents=ing.get("duplicate_documents", []),
                    overlapping_claims=overlaps,
                )
                outputs[tid] = res
                trace.append(
                    {
                        "task_id": tid,
                        "executor": task.executor.value,
                        "status": res["status"],
                        "fraud_risk_level": res["fraud_risk_level"],
                        "confirmed_fraud": False,
                    }
                )
            elif task.executor == ExecutorName.PAYOUT_CALCULATOR:
                ext_out = outputs["TASK-001"]
                ing = ext_out.get("ingestion", {})
                res = self.payout_executor.execute(
                    ext_out["data"],
                    outputs["TASK-002"],
                    outputs["TASK-003"],
                    fraud_result=outputs.get("TASK-004"),
                    consistency_issues=ing.get("consistency_issues", []),
                )
                outputs[tid] = res
                trace.append(
                    {
                        "task_id": tid,
                        "executor": task.executor.value,
                        "status": res["status"],
                        "workflow_status": res["workflow_status"],
                        "recommended_action": res["recommended_action"],
                        "provisional_payout": res["provisional_payout"],
                    }
                )

            _emit(
                {
                    "event": "task_completed",
                    "task_id": tid,
                    "executor": task.executor.value,
                    "status": outputs[tid]["status"],
                }
            )

            for dep in dependents[tid]:
                in_degree[dep] -= 1
                if in_degree[dep] == 0:
                    ready.append(dep)

        ext_res = outputs.get("TASK-001", {})
        ing_res = ext_res.get("ingestion", {})

        if aborted_reason == "missing_documents":
            recommended_action = RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value
            provisional_payout = 0.0
            review_reasons = [ext_res.get("error", "Mandatory claim documents missing")]
            issue_categories = [
                IssueCategory.MISSING_DOCUMENTS.value,
                IssueCategory.HUMAN_DECISION_PENDING.value,
            ]
            deduction_explanations: list[str] = []
            supporting_evidence: dict[str, Any] = {
                "missing_documents": ing_res.get("missing_documents", []),
                "validation_failures": review_reasons,
            }
        elif aborted_reason is not None:
            recommended_action = RecommendedAction.RECOMMEND_ESCALATION.value
            provisional_payout = 0.0
            review_reasons = [ext_res.get("error", "Document extraction failed")]
            issue_categories = [
                IssueCategory.BILL_DISCREPANCY.value,
                IssueCategory.HUMAN_DECISION_PENDING.value,
            ]
            deduction_explanations = []
            supporting_evidence = {
                "missing_fields": ext_res.get("missing_fields", []),
                "consistency_issues": ing_res.get("consistency_issues", []),
                "validation_failures": review_reasons,
            }
        else:
            pay_out = outputs["TASK-005"]
            recommended_action = pay_out["recommended_action"]
            provisional_payout = pay_out["provisional_payout"]
            review_reasons = pay_out["human_review_reasons"]
            issue_categories = pay_out["issue_categories"]
            deduction_explanations = pay_out["deduction_explanations"]
            supporting_evidence = pay_out["supporting_evidence"]

        if self.history_store is not None:
            merged_d = ing_res.get("merged_data") or ext_res.get("data") or {}
            pol_d = merged_d.get("policy_record") or {}
            self.history_store.record_claim(
                claim_id=claim_id,
                patient_id=merged_d.get("patient_id"),
                policy_id=pol_d.get("policy_id") or merged_d.get("policy_id"),
                admission_date=merged_d.get("admission_date"),
                discharge_date=merged_d.get("discharge_date"),
                provisional_payout=float(provisional_payout or 0.0),
                workflow_status=WORKFLOW_PENDING_HUMAN_DECISION,
            )

        return {
            "claim_id": claim_id,
            "plan": plan.to_dict(),
            "trace": trace,
            "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
            "final_outcome": WORKFLOW_PENDING_HUMAN_DECISION,
            "final_decision": None,
            "recommended_action": recommended_action,
            "provisional_payout": provisional_payout,
            "approved_payout": None,
            "requires_human_review": True,
            "issue_categories": issue_categories,
            "validation_failures": review_reasons,
            "deduction_explanations": deduction_explanations,
            "human_review_reasons": review_reasons,
            "supporting_evidence": supporting_evidence,
            "missing_documents": ing_res.get("missing_documents", []),
            "duplicate_documents": ing_res.get("duplicate_documents", []),
            "consistency_issues": ing_res.get("consistency_issues", []),
            "mean_ocr_confidence": ing_res.get("mean_ocr_confidence", 0.0),
            "task_outputs": outputs,
            "audit_history": self.audit_log.get_decisions(claim_id),
        }

    def record_human_decision(
        self,
        workflow_result: dict[str, Any],
        *,
        officer_id: str,
        decision: HumanDecisionType,
        decision_reason: str,
        supporting_evidence: dict[str, Any] | None = None,
        approved_payout: float | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        """Record an authorized human claims officer's decision in the audit log."""
        decided = self.audit_log.apply_decision(
            workflow_result,
            officer_id=officer_id,
            decision=decision,
            decision_reason=decision_reason,
            supporting_evidence=supporting_evidence,
            approved_payout=approved_payout,
            timestamp=timestamp,
        )
        if self.history_store is not None:
            ing_m = (workflow_result.get("task_outputs") or {}).get("TASK-001", {}).get("data", {})
            pol_m = ing_m.get("policy_record") or {}
            self.history_store.record_claim(
                claim_id=str(workflow_result.get("claim_id") or ""),
                patient_id=ing_m.get("patient_id"),
                policy_id=pol_m.get("policy_id") or ing_m.get("policy_id"),
                admission_date=ing_m.get("admission_date"),
                discharge_date=ing_m.get("discharge_date"),
                provisional_payout=float(workflow_result.get("provisional_payout") or 0.0),
                approved_payout=decided.get("approved_payout"),
                workflow_status=str(decided.get("workflow_status") or WORKFLOW_PENDING_HUMAN_DECISION),
            )
        return decided
