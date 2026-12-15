"""Orchestrator integrating deterministic baseline, Qwen Planner, and Qwen language agents.

Supports three controlled evaluation modes:
  1. ``deterministic_baseline``
  2. ``qwen_planner_deterministic_executors``
  3. ``qwen_full_agent_pipeline``

Implements bounded replanning, parallel execution of independent tasks, a strict
pre-payout validation gate, append-only audit trails, and mandatory human decision
authority (``PENDING_HUMAN_DECISION``).
"""

from __future__ import annotations

import copy
import contextlib
import contextvars
import datetime as dt
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Iterable

from suraksha_claim_processor.document_executor import DocumentExtractionExecutor
from suraksha_claim_processor.executors import (
    FraudScoreExecutor,
    MedicalCodeCheckExecutor,
    PayoutCalculatorExecutor,
    PolicyCheckExecutor,
)
from suraksha_claim_processor.glm_ocr_adapter import (
    GlmOcrAdapter,
    GlmOcrConfig,
    unload_ollama_model,
)
from suraksha_claim_processor.groq_service import (
    DEFAULT_GROQ_MODEL,
    GroqExtractionService,
    redact_sensitive_text,
    scrub_sensitive_diagnostics,
)
from suraksha_claim_processor.human_review import (
    WORKFLOW_PENDING_HUMAN_DECISION,
    HumanDecisionAuditLog,
    HumanDecisionType,
    IssueCategory,
    RecommendedAction,
)
from suraksha_claim_processor.ingestion import ingest_claim_package
from suraksha_claim_processor.llm.privacy import (
    CloudPrivacyPolicy,
    PrivacyRequestContext,
    evaluate_cloud_privacy,
)
from suraksha_claim_processor.llm.protocol import StructuredJsonClient
from suraksha_claim_processor.llm.routed_client import RoutedLLMClient
from suraksha_claim_processor.llm_client import OllamaClient, OllamaConfig
from suraksha_claim_processor.models import ExecutorName
from suraksha_claim_processor.planner import Planner
from suraksha_claim_processor.qwen_agents import (
    QwenDocumentExtractionAgent,
    QwenFraudAssessmentAgent,
    QwenMedicalCodeCheckAgent,
    QwenPlannerAgent,
    QwenPolicyCheckAgent,
)
from suraksha_claim_processor.runner import ClaimPipelineRunner

PIPELINE_MODES = (
    "deterministic_baseline",
    "deterministic",
    "groq",
    "hybrid",
    "qwen_planner_deterministic_executors",
    "qwen_full_agent_pipeline",
)

_GROQ_SCHEMA_FIELDS: tuple[str, ...] = (
    "claim_id",
    "patient_id",
    "policy_id",
    "hospital_name",
    "admission_date",
    "discharge_date",
    "stay_days",
    "room_rent_per_day",
    "doctor_nursing",
    "medicines",
    "consumables",
    "printed_bill_total",
    "diagnosis_codes",
    "procedure_codes",
)

_DETERMINISTIC_POLICY_EXTRA_FIELDS: tuple[str, ...] = (
    "policy_record",
    "line_items_sum",
    "line_items_count",
    "icu_days",
    "icu_charge_per_day",
    "duplicate_procedure_codes",
    "unreadable_amounts",
)


class AgentOrchestrator:
    """Runs any of the three benchmark pipeline modes with bounded replanning and audit trails."""

    def __init__(
        self,
        *,
        mode: str = "qwen_full_agent_pipeline",
        ollama_config: OllamaConfig | None = None,
        ollama_client: StructuredJsonClient | None = None,
        llm_client: StructuredJsonClient | None = None,
        routed_client: RoutedLLMClient | None = None,
        privacy_context: PrivacyRequestContext | None = None,
        cloud_privacy_policy: CloudPrivacyPolicy | None = None,
        max_replans: int = 2,
        authorized_officers: Iterable[str] | None = None,
        audit_log_path: str | Path | None = None,
        model_log_path: str | Path | None = None,
        ocr_backend: str = "tesseract",
        glm_ocr_config: GlmOcrConfig | None = None,
        glm_ocr_adapter: GlmOcrAdapter | None = None,
        glm_ocr_log_path: str | Path | None = None,
        unload_models_between_stages: bool = True,
        history_store: Any | None = None,
        groq_model: str = DEFAULT_GROQ_MODEL,
        groq_service: GroqExtractionService | None = None,
        groq_timeout_seconds: float = 45.0,
        groq_max_retries: int = 1,
    ) -> None:
        if mode not in PIPELINE_MODES:
            raise ValueError(f"Unsupported mode '{mode}'; expected one of {PIPELINE_MODES}")
        self.mode = mode
        self._explicit_cloud_privacy_policy = cloud_privacy_policy
        self.groq_model = str(groq_model or DEFAULT_GROQ_MODEL).strip() or DEFAULT_GROQ_MODEL
        self.groq_timeout_seconds = float(groq_timeout_seconds)
        self.groq_max_retries = max(0, int(groq_max_retries))
        self.groq_service = groq_service
        self.max_replans = max(0, int(max_replans))
        self.ocr_backend = ocr_backend
        self.unload_models_between_stages = unload_models_between_stages
        provided_clients = [x for x in (llm_client, ollama_client, routed_client) if x is not None]
        if len(provided_clients) > 1:
            raise ValueError("Pass at most one of 'llm_client', 'ollama_client', or 'routed_client'.")
        self.routed_client: RoutedLLMClient | None = routed_client
        self.client: StructuredJsonClient = routed_client or llm_client or ollama_client or OllamaClient(
            config=ollama_config or OllamaConfig(),
            log_path=model_log_path,
        )
        if privacy_context is not None and not isinstance(privacy_context, PrivacyRequestContext):
            raise TypeError("privacy_context must be a PrivacyRequestContext instance or None.")
        if cloud_privacy_policy is not None and not isinstance(cloud_privacy_policy, CloudPrivacyPolicy):
            raise TypeError("cloud_privacy_policy must be a CloudPrivacyPolicy instance or None.")
        self.privacy_context: PrivacyRequestContext = (
            privacy_context if privacy_context is not None else PrivacyRequestContext.sensitive_local_only()
        )
        self.cloud_privacy_policy: CloudPrivacyPolicy = (
            cloud_privacy_policy
            if cloud_privacy_policy is not None
            else (routed_client.config.privacy_policy if routed_client is not None else CloudPrivacyPolicy())
        )
        self.glm_ocr_adapter: GlmOcrAdapter | None = glm_ocr_adapter
        if self.ocr_backend in ("glm_ocr", "glm_ocr_with_tesseract_fallback") and self.glm_ocr_adapter is None:
            self.glm_ocr_adapter = GlmOcrAdapter(
                config=glm_ocr_config or GlmOcrConfig(),
                log_path=glm_ocr_log_path,
            )
        self.audit_log = HumanDecisionAuditLog(
            authorized_officers=authorized_officers,
            log_path=audit_log_path,
        )

        # Deterministic components
        self.history_store = history_store
        self.det_runner = ClaimPipelineRunner(
            authorized_officers=authorized_officers,
            audit_log_path=audit_log_path,
            history_store=history_store,
        )
        self.det_planner = Planner()
        self.det_doc = DocumentExtractionExecutor()
        self.det_policy = PolicyCheckExecutor()
        self.det_med = MedicalCodeCheckExecutor()
        self.det_fraud = FraudScoreExecutor()
        self.det_payout = PayoutCalculatorExecutor()

        # Qwen-powered agents
        self.qwen_planner = QwenPlannerAgent(self.client)
        self.qwen_doc = QwenDocumentExtractionAgent(self.client)
        self.qwen_policy = QwenPolicyCheckAgent(self.client)
        self.qwen_med = QwenMedicalCodeCheckAgent(self.client)
        self.qwen_fraud = QwenFraudAssessmentAgent(self.client)

    def process_claim(
        self,
        claim_id: str,
        documents_dir: str | Path,
        *,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Run the selected pipeline mode end-to-end on a claim directory."""
        t_start = time.perf_counter()
        docs_path = Path(documents_dir)
        audit_events: list[dict[str, Any]] = []
        agent_timings_ms: dict[str, float] = {}
        replan_events: list[dict[str, Any]] = []

        def log_event(event_type: str, details: dict[str, Any]) -> None:
            audit_events.append(
                {
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "claim_id": claim_id,
                    "event_type": event_type,
                    **details,
                }
            )

        log_event("claim_entered_pipeline", {"mode": self.mode, "documents_dir": str(docs_path)})

        if self.mode in ("deterministic_baseline", "deterministic"):
            t0 = time.perf_counter()
            res = self.det_runner.process_claim_directory(
                claim_id,
                docs_path,
                ocr_backend=self.ocr_backend,
                glm_ocr_adapter=self.glm_ocr_adapter,
                unload_glm_after_ocr=False,
                progress_callback=progress_callback,
            )
            total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            log_event(
                "deterministic_completed",
                {"recommended_action": res["recommended_action"], "provisional_payout": res["provisional_payout"]},
            )
            res["mode"] = self.mode
            res["ocr_backend"] = self.ocr_backend
            res["planner_valid"] = True
            res["replan_events"] = []
            res["replan_count"] = 0
            res["agent_timings_ms"] = {"total_pipeline_ms": total_ms}
            res["model_call_telemetry"] = []
            res["audit_events"] = audit_events
            return res

        if self.mode in ("groq", "hybrid"):
            return self._process_claim_groq_hybrid(
                claim_id=claim_id,
                docs_path=docs_path,
                t_start=t_start,
                audit_events=audit_events,
                agent_timings_ms=agent_timings_ms,
                replan_events=replan_events,
                log_event=log_event,
                progress_callback=progress_callback,
            )

        # Privacy enforcement for direct cloud adapter injection or routed execution
        direct_provider = getattr(self.client, "provider_name", None)
        if self.routed_client is None and direct_provider in ("gemini", "groq"):
            privacy_eval = evaluate_cloud_privacy(self.cloud_privacy_policy, self.privacy_context)
            log_event("cloud_privacy_evaluated", privacy_eval.to_dict())
            if not privacy_eval.allowed:
                empty_ing = {
                    "documents": [],
                    "document_count": 0,
                    "missing_documents": [],
                    "duplicate_documents": [],
                    "consistency_issues": [],
                    "mean_ocr_confidence": None,
                    "ocr_confidence_available": False,
                }
                agent_timings_ms["total_pipeline_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
                return self._safe_escalation_result(
                    claim_id=claim_id,
                    plan_dict=None,
                    planner_valid=False,
                    error_reason=f"CLOUD_PRIVACY_BLOCKED ({privacy_eval.reason})",
                    issue_categories=[IssueCategory.HUMAN_DECISION_PENDING.value],
                    raw_ing=empty_ing,
                    replan_events=replan_events,
                    agent_timings_ms=agent_timings_ms,
                    audit_events=audit_events,
                    task_outputs={},
                    trace=[],
                )
        elif self.routed_client is not None:
            privacy_eval = evaluate_cloud_privacy(self.routed_client.config.privacy_policy, self.privacy_context)
            log_event("cloud_privacy_evaluated", privacy_eval.to_dict())

        scope = (
            self.routed_client.scoped_privacy_context(self.privacy_context)
            if self.routed_client is not None
            else contextlib.nullcontext()
        )
        with scope:
            return self._process_claim_llm_stages(
                claim_id=claim_id,
                docs_path=docs_path,
                t_start=t_start,
                audit_events=audit_events,
                agent_timings_ms=agent_timings_ms,
                replan_events=replan_events,
                log_event=log_event,
                progress_callback=progress_callback,
            )

    def _process_claim_llm_stages(
        self,
        *,
        claim_id: str,
        docs_path: Path,
        t_start: float,
        audit_events: list[dict[str, Any]],
        agent_timings_ms: dict[str, float],
        replan_events: list[dict[str, Any]],
        log_event: Any,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        def _emit(payload: dict[str, Any]) -> None:
            if progress_callback is not None:
                progress_callback(payload)
        # Sequential memory protection on 16 GB hosts: unload Qwen before loading GLM-OCR
        unload_ms = 0.0
        ollama_adapter = (
            self.routed_client.registry.get_static_adapter("ollama")
            if self.routed_client is not None and self.routed_client.registry.is_registered("ollama")
            else self.client
        )
        client_cfg = getattr(ollama_adapter, "config", None)
        if (
            self.ocr_backend != "tesseract"
            and self.unload_models_between_stages
            and isinstance(client_cfg, OllamaConfig)
            and ollama_adapter is not None
            and ollama_adapter.get_call_logs()
        ):
            t_ul0 = time.perf_counter()
            unload_ollama_model(client_cfg.model, base_url=client_cfg.base_url)
            unload_ms += (time.perf_counter() - t_ul0) * 1000.0

        # Step 1-2: Local PDF/OCR ingestion (Tesseract or GLM-OCR, single pass reused below)
        _emit({"event": "ocr_ingestion_started", "claim_id": claim_id, "ocr_backend": self.ocr_backend})
        t_ing0 = time.perf_counter()
        raw_ing = ingest_claim_package(
            claim_id,
            documents_dir=docs_path,
            ocr_backend=self.ocr_backend,
            glm_ocr_adapter=self.glm_ocr_adapter,
            unload_glm_after_ocr=self.unload_models_between_stages,
        )
        agent_timings_ms["pdf_ocr_ingestion_ms"] = round((time.perf_counter() - t_ing0) * 1000.0, 2)
        _emit(
            {
                "event": "ocr_ingestion_completed",
                "claim_id": claim_id,
                "document_count": raw_ing["document_count"],
                "duration_ms": agent_timings_ms["pdf_ocr_ingestion_ms"],
            }
        )
        if unload_ms > 0:
            agent_timings_ms["model_unload_ms"] = round(unload_ms, 2)
        submitted_files = [d["filename"] for d in raw_ing["documents"]]
        log_event(
            "ocr_ingestion_completed",
            {
                "ocr_backend": self.ocr_backend,
                "document_count": raw_ing["document_count"],
                "missing_documents": raw_ing["missing_documents"],
                "duplicate_documents": raw_ing["duplicate_documents"],
                "mean_ocr_confidence": raw_ing["mean_ocr_confidence"],
                "ocr_telemetry": raw_ing.get("ocr_telemetry"),
            },
        )

        # Step 3: Qwen Planner creates ExecutionPlan
        _emit({"event": "planner_started", "claim_id": claim_id, "mode": self.mode})
        t_pl0 = time.perf_counter()
        plan_res = self.qwen_planner.create_plan(
            claim_id,
            available_files=submitted_files,
            missing_info_hint=raw_ing["missing_documents"],
        )
        agent_timings_ms["planner_ms"] = round((time.perf_counter() - t_pl0) * 1000.0, 2)
        _emit(
            {
                "event": "planner_completed",
                "claim_id": claim_id,
                "ok": plan_res["ok"],
                "duration_ms": agent_timings_ms["planner_ms"],
            }
        )
        log_event(
            "planner_plan_generated",
            {
                "ok": plan_res["ok"],
                "error_type": plan_res.get("error_type"),
                "telemetry": plan_res.get("telemetry"),
            },
        )

        if not plan_res["ok"]:
            total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            agent_timings_ms["total_pipeline_ms"] = total_ms
            return self._safe_escalation_result(
                claim_id=claim_id,
                plan_dict=plan_res["plan"].to_dict() if "plan" in plan_res else None,
                planner_valid=False,
                error_reason=f"Planner failed ({plan_res.get('error_type')}): {plan_res.get('error_message')}",
                issue_categories=[IssueCategory.HUMAN_DECISION_PENDING.value],
                raw_ing=raw_ing,
                replan_events=replan_events,
                agent_timings_ms=agent_timings_ms,
                audit_events=audit_events,
                task_outputs={},
                trace=[
                    {
                        "task_id": "PLANNER",
                        "executor": "qwen_planner",
                        "status": "failed",
                        "error_type": plan_res.get("error_type"),
                    }
                ],
            )

        plan = plan_res["plan"]
        trace: list[dict[str, Any]] = []
        outputs: dict[str, Any] = {}

        # Step 4: Document Extraction (reusing single ingestion pass without running OCR twice)
        _emit({"event": "task_started", "task_id": "TASK-001", "executor": ExecutorName.DOCUMENT_EXTRACTION.value})
        t_doc0 = time.perf_counter()
        det_doc_out = self.det_doc.execute(claim_id, raw_ing["merged_data"], ingestion_report=raw_ing)
        if self.mode == "qwen_planner_deterministic_executors":
            doc_out = det_doc_out
            doc_ok = det_doc_out["status"] == "success"
        else:
            q_doc_out = self.qwen_doc.execute(claim_id, raw_ing["documents"], raw_ing)
            doc_out = dict(det_doc_out)
            doc_out["qwen_document_interpretation"] = q_doc_out
            if not q_doc_out["ok"]:
                doc_out["status"] = "failed"
                doc_out["failure_reason"] = q_doc_out["error_type"]
                doc_out["error"] = q_doc_out["error"]
            elif q_doc_out.get("hallucinations_detected"):
                doc_out["status"] = "failed"
                doc_out["failure_reason"] = "hallucinated_extraction"
                doc_out["error"] = "; ".join(q_doc_out["hallucinations_detected"])
            doc_ok = doc_out["status"] == "success"
        agent_timings_ms["document_extraction_ms"] = round((time.perf_counter() - t_doc0) * 1000.0, 2)
        _emit(
            {
                "event": "task_completed",
                "task_id": "TASK-001",
                "executor": ExecutorName.DOCUMENT_EXTRACTION.value,
                "status": doc_out["status"],
                "duration_ms": agent_timings_ms["document_extraction_ms"],
            }
        )
        outputs["TASK-001"] = doc_out
        trace.append(
            {
                "task_id": "TASK-001",
                "executor": ExecutorName.DOCUMENT_EXTRACTION.value,
                "status": doc_out["status"],
                "failure_reason": doc_out.get("failure_reason"),
            }
        )
        log_event("document_extraction_completed", {"status": doc_out["status"], "failure_reason": doc_out.get("failure_reason")})

        # Handle missing/failed document extraction via bounded replanning (with actual bounded rerun on transient failure)
        while not doc_ok:
            if len(replan_events) >= self.max_replans:
                break
            replan_res = self._run_bounded_replan(
                claim_id=claim_id,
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
                replan_res.get("action") == "replan"
                and "document_extraction" in replan_res.get("tasks_to_rerun", [])
                and not raw_ing["missing_documents"]
                and self.mode == "qwen_full_agent_pipeline"
                and doc_out.get("failure_reason") not in ("ollama_unavailable", "model_unavailable")
            ):
                t_re = time.perf_counter()
                q_doc_out = self.qwen_doc.execute(claim_id, raw_ing["documents"], raw_ing)
                agent_timings_ms["document_extraction_ms"] = round(
                    agent_timings_ms["document_extraction_ms"] + (time.perf_counter() - t_re) * 1000.0, 2
                )
                doc_out = dict(det_doc_out)
                doc_out["qwen_document_interpretation"] = q_doc_out
                if not q_doc_out["ok"]:
                    doc_out["status"] = "failed"
                    doc_out["failure_reason"] = q_doc_out["error_type"]
                    doc_out["error"] = q_doc_out["error"]
                elif q_doc_out.get("hallucinations_detected"):
                    doc_out["status"] = "failed"
                    doc_out["failure_reason"] = "hallucinated_extraction"
                    doc_out["error"] = "; ".join(q_doc_out["hallucinations_detected"])
                doc_ok = doc_out["status"] == "success"
                outputs["TASK-001"] = doc_out
                trace.append(
                    {
                        "task_id": f"TASK-001-REPLAN-{len(replan_events)}",
                        "executor": ExecutorName.DOCUMENT_EXTRACTION.value,
                        "status": doc_out["status"],
                        "failure_reason": doc_out.get("failure_reason"),
                    }
                )
            else:
                break

        if not doc_ok:
            for tid, ename in (
                ("TASK-002", ExecutorName.POLICY_CHECK.value),
                ("TASK-003", ExecutorName.MEDICAL_CODE_CHECK.value),
                ("TASK-004", ExecutorName.FRAUD_SCORE.value),
                ("TASK-005", ExecutorName.PAYOUT_CALCULATOR.value),
            ):
                _emit(
                    {
                        "event": "task_skipped",
                        "task_id": tid,
                        "executor": ename,
                        "reason": str(doc_out.get("failure_reason") or "extraction_incomplete"),
                    }
                )
            rec_action = (
                RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value
                if raw_ing["missing_documents"]
                else RecommendedAction.RECOMMEND_ESCALATION.value
            )
            cats = (
                [IssueCategory.MISSING_DOCUMENTS.value, IssueCategory.HUMAN_DECISION_PENDING.value]
                if raw_ing["missing_documents"]
                else [IssueCategory.BILL_DISCREPANCY.value, IssueCategory.HUMAN_DECISION_PENDING.value]
            )
            total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            agent_timings_ms["total_pipeline_ms"] = total_ms
            return self._safe_escalation_result(
                claim_id=claim_id,
                plan_dict=plan.to_dict(),
                planner_valid=True,
                error_reason=str(doc_out.get("error") or "Extraction incomplete"),
                issue_categories=cats,
                recommended_action=rec_action,
                raw_ing=raw_ing,
                replan_events=replan_events,
                agent_timings_ms=agent_timings_ms,
                audit_events=audit_events,
                task_outputs=outputs,
                trace=trace,
            )

        # Step 5: Parallel execution of Policy, Medical, and Fraud agents
        claim_data = doc_out["data"]
        consistency_issues = raw_ing.get("consistency_issues", [])
        dup_docs = raw_ing.get("duplicate_documents", [])
        pol_doc_text = "\n".join(
            d.get("extracted_text", "")
            for d in raw_ing["documents"]
            if d.get("classified_type") == "policy_schedule"
        )
        pol_exclusions = (claim_data.get("policy_record") or {}).get("exclusions", [])

        def _run_policy() -> tuple[dict[str, Any], float]:
            t0 = time.perf_counter()
            pol_rec = claim_data.get("policy_record") or {}
            pol_id = pol_rec.get("policy_id") or claim_data.get("policy_id")
            prior_si = (
                self.history_store.get_utilized_sum_insured(pol_id, exclude_claim_id=claim_id)
                if self.history_store is not None
                else None
            )
            if self.mode == "qwen_planner_deterministic_executors":
                r = self.det_policy.execute(claim_data, prior_utilized_sum_insured=prior_si)
            else:
                if prior_si is not None:
                    enriched_claim = {**claim_data, "prior_utilized_sum_insured": prior_si}
                    r = self.qwen_policy.execute(claim_id, pol_doc_text, enriched_claim)
                else:
                    r = self.qwen_policy.execute(claim_id, pol_doc_text, claim_data)
            return r, round((time.perf_counter() - t0) * 1000.0, 2)

        def _run_med() -> tuple[dict[str, Any], float]:
            t0 = time.perf_counter()
            if self.mode == "qwen_planner_deterministic_executors":
                r = self.det_med.execute(
                    claim_data["diagnosis_codes"],
                    claim_data["procedure_codes"],
                    consistency_issues=consistency_issues,
                )
            else:
                r = self.qwen_med.execute(
                    claim_id,
                    claim_data["diagnosis_codes"],
                    claim_data["procedure_codes"],
                    pol_exclusions,
                    consistency_issues=consistency_issues,
                )
            return r, round((time.perf_counter() - t0) * 1000.0, 2)

        def _run_fraud() -> tuple[dict[str, Any], float]:
            t0 = time.perf_counter()
            overlaps = (
                self.history_store.find_overlapping_claims(
                    patient_id=claim_data.get("patient_id"),
                    admission_date=claim_data.get("admission_date"),
                    discharge_date=claim_data.get("discharge_date"),
                    exclude_claim_id=claim_id,
                )
                if self.history_store is not None
                else None
            )
            if self.mode == "qwen_planner_deterministic_executors":
                r = self.det_fraud.execute(
                    claim_data,
                    consistency_issues=consistency_issues,
                    duplicate_documents=dup_docs,
                    overlapping_claims=overlaps,
                )
            else:
                r = self.qwen_fraud.execute(
                    claim_id,
                    claim_data,
                    consistency_issues=consistency_issues,
                    duplicate_documents=dup_docs,
                )
                if overlaps:
                    r = self.det_fraud.execute(
                        claim_data,
                        consistency_issues=consistency_issues,
                        duplicate_documents=dup_docs,
                        overlapping_claims=overlaps,
                    )
            return r, round((time.perf_counter() - t0) * 1000.0, 2)

        _emit(
            {
                "event": "parallel_stage5_started",
                "claim_id": claim_id,
                "tasks": ["TASK-002", "TASK-003", "TASK-004"],
            }
        )
        with ThreadPoolExecutor(max_workers=3) as pool:
            # Copy current thread's ContextVars independently per worker so scoped privacy context
            # propagates cleanly without falling back to RoutedLLMClient.default_privacy_context.
            f_pol = pool.submit(contextvars.copy_context().run, _run_policy)
            f_med = pool.submit(contextvars.copy_context().run, _run_med)
            f_frd = pool.submit(contextvars.copy_context().run, _run_fraud)
            pol_out, pol_ms = f_pol.result()
            med_out, med_ms = f_med.result()
            fraud_out, fraud_ms = f_frd.result()

        agent_timings_ms["policy_check_ms"] = pol_ms
        agent_timings_ms["medical_code_check_ms"] = med_ms
        agent_timings_ms["fraud_score_ms"] = fraud_ms
        _emit(
            {
                "event": "parallel_stage5_completed",
                "claim_id": claim_id,
                "timings_ms": {
                    "TASK-002": pol_ms,
                    "TASK-003": med_ms,
                    "TASK-004": fraud_ms,
                },
            }
        )

        outputs["TASK-002"] = pol_out
        outputs["TASK-003"] = med_out
        outputs["TASK-004"] = fraud_out

        for tid, ename, res_obj in (
            ("TASK-002", ExecutorName.POLICY_CHECK.value, pol_out),
            ("TASK-003", ExecutorName.MEDICAL_CODE_CHECK.value, med_out),
            ("TASK-004", ExecutorName.FRAUD_SCORE.value, fraud_out),
        ):
            trace.append(
                {
                    "task_id": tid,
                    "executor": ename,
                    "status": res_obj.get("status"),
                    "ok": res_obj.get("ok", True),
                }
            )
        log_event(
            "parallel_agents_completed",
            {
                "policy_status": pol_out.get("status"),
                "medical_status": med_out.get("status"),
                "fraud_status": fraud_out.get("status"),
            },
        )

        # Check whether any agent failed technically or detected contradictions/missing inputs
        agent_failures = [
            f"{name}: {obj.get('error_type')} - {obj.get('error_message')}"
            for name, obj in (("policy_check", pol_out), ("medical_code_check", med_out), ("fraud_score", fraud_out))
            if obj.get("status") == "failed" or obj.get("ok") is False
        ]
        if agent_failures:
            self._run_bounded_replan(
                claim_id=claim_id,
                trigger="executor_technical_or_schema_failure",
                summary_state={"failures": agent_failures},
                replan_events=replan_events,
                audit_events=audit_events,
                agent_timings_ms=agent_timings_ms,
            )
            total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            agent_timings_ms["total_pipeline_ms"] = total_ms
            return self._safe_escalation_result(
                claim_id=claim_id,
                plan_dict=plan.to_dict(),
                planner_valid=True,
                error_reason="; ".join(agent_failures),
                issue_categories=[IssueCategory.HUMAN_DECISION_PENDING.value],
                raw_ing=raw_ing,
                replan_events=replan_events,
                agent_timings_ms=agent_timings_ms,
                audit_events=audit_events,
                task_outputs=outputs,
                trace=trace,
            )

        # Step 6: Pre-payout validation gate — never run PayoutCalculator on incomplete/contradictory inputs
        has_contradictory_inputs = bool(consistency_issues) or bool(pol_out.get("conflicts_detected")) or bool(
            pol_out.get("hallucinations_detected")
        ) or bool(med_out.get("hallucinations_detected"))
        has_missing_policy = IssueCategory.MISSING_POLICY_INFORMATION.value in (pol_out.get("issue_categories") or [])

        if has_contradictory_inputs or has_missing_policy:
            self._run_bounded_replan(
                claim_id=claim_id,
                trigger="contradictory_or_incomplete_inputs_before_payout",
                summary_state={
                    "consistency_issues": consistency_issues,
                    "policy_conflicts": pol_out.get("conflicts_detected", []),
                    "missing_policy": has_missing_policy,
                },
                replan_events=replan_events,
                audit_events=audit_events,
                agent_timings_ms=agent_timings_ms,
            )
            cats = list(
                dict.fromkeys(
                    (pol_out.get("issue_categories") or [])
                    + (med_out.get("issue_categories") or [])
                    + (fraud_out.get("issue_categories") or [])
                    + (
                        [IssueCategory.BILL_DISCREPANCY.value]
                        if any(
                            i.get("issue_type") in ("bill_total_mismatch", "duplicate_bill", "duplicate_procedure_line_item", "stay_days_mismatch")
                            for i in consistency_issues
                        )
                        else []
                    )
                    + [IssueCategory.HUMAN_DECISION_PENDING.value]
                )
            )
            reasons = list(
                dict.fromkeys(
                    (pol_out.get("reasons") or [])
                    + (med_out.get("reasons") or [])
                    + [i.get("details", "") for i in consistency_issues if i.get("details")]
                )
            )
            trace.append(
                {
                    "task_id": "TASK-005",
                    "executor": ExecutorName.PAYOUT_CALCULATOR.value,
                    "status": "skipped_validation_gate",
                    "reason": "Blocked payout calculator due to contradictory or incomplete inputs",
                }
            )
            _emit(
                {
                    "event": "task_skipped",
                    "task_id": "TASK-005",
                    "executor": ExecutorName.PAYOUT_CALCULATOR.value,
                    "reason": "skipped_validation_gate",
                }
            )
            total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            agent_timings_ms["total_pipeline_ms"] = total_ms
            agent_timings_ms["payout_calculator_ms"] = 0.0
            return self._safe_escalation_result(
                claim_id=claim_id,
                plan_dict=plan.to_dict(),
                planner_valid=True,
                error_reason="; ".join(reasons) or "Conflicting or incomplete inputs detected",
                issue_categories=cats,
                raw_ing=raw_ing,
                replan_events=replan_events,
                agent_timings_ms=agent_timings_ms,
                audit_events=audit_events,
                task_outputs=outputs,
                trace=trace,
                extra_fraud=fraud_out,
            )

        # Step 7: Deterministic Payout Calculator executes on validated structured inputs
        _emit({"event": "task_started", "task_id": "TASK-005", "executor": ExecutorName.PAYOUT_CALCULATOR.value})
        t_pay0 = time.perf_counter()
        pay_out = self.det_payout.execute(
            claim_data,
            pol_out,
            med_out,
            fraud_result=fraud_out,
            consistency_issues=consistency_issues,
        )
        agent_timings_ms["payout_calculator_ms"] = round((time.perf_counter() - t_pay0) * 1000.0, 2)
        _emit(
            {
                "event": "task_completed",
                "task_id": "TASK-005",
                "executor": ExecutorName.PAYOUT_CALCULATOR.value,
                "status": pay_out["status"],
                "duration_ms": agent_timings_ms["payout_calculator_ms"],
            }
        )
        outputs["TASK-005"] = pay_out
        trace.append(
            {
                "task_id": "TASK-005",
                "executor": ExecutorName.PAYOUT_CALCULATOR.value,
                "status": pay_out["status"],
                "workflow_status": pay_out["workflow_status"],
                "recommended_action": pay_out["recommended_action"],
                "provisional_payout": pay_out["provisional_payout"],
            }
        )
        log_event(
            "payout_calculator_completed",
            {
                "recommended_action": pay_out["recommended_action"],
                "provisional_payout": pay_out["provisional_payout"],
                "issue_categories": pay_out["issue_categories"],
            },
        )

        # Step 8: Post-execution Planner evaluation (bounded replanning check when issues exist)
        if pay_out["validation_failures"] or pay_out["recommended_action"] == RecommendedAction.RECOMMEND_ESCALATION.value:
            self._run_bounded_replan(
                claim_id=claim_id,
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

        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        agent_timings_ms["total_pipeline_ms"] = total_ms

        return {
            "claim_id": claim_id,
            "mode": self.mode,
            "planner_valid": True,
            "plan": plan.to_dict(),
            "trace": trace,
            "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
            "final_outcome": WORKFLOW_PENDING_HUMAN_DECISION,
            "final_decision": None,
            "recommended_action": pay_out["recommended_action"],
            "provisional_payout": pay_out["provisional_payout"],
            "approved_payout": None,
            "requires_human_review": True,
            "issue_categories": pay_out["issue_categories"],
            "validation_failures": pay_out["validation_failures"],
            "deduction_explanations": pay_out["deduction_explanations"],
            "human_review_reasons": pay_out["human_review_reasons"],
            "supporting_evidence": pay_out["supporting_evidence"],
            "missing_documents": raw_ing["missing_documents"],
            "duplicate_documents": raw_ing["duplicate_documents"],
            "consistency_issues": consistency_issues,
            "mean_ocr_confidence": raw_ing["mean_ocr_confidence"],
            "ocr_confidence_available": raw_ing.get("ocr_confidence_available", True),
            "ocr_backend": self.ocr_backend,
            "ocr_telemetry": raw_ing.get("ocr_telemetry"),
            "glm_ocr_pages": [p for d in raw_ing["documents"] for p in d.get("ocr_pages", [])],
            "replan_events": replan_events,
            "replan_count": len(replan_events),
            "agent_timings_ms": agent_timings_ms,
            "task_outputs": outputs,
            "model_call_telemetry": [
                c for c in self.client.get_call_logs() if c["claim_id"] == claim_id
            ],
            "routing_audit_events": (
                [e for e in self.routed_client.get_routing_events() if e.get("claim_id") == claim_id]
                if self.routed_client is not None
                else []
            ),
            "audit_events": audit_events,
            "audit_history": self.audit_log.get_decisions(claim_id),
        }

    def _run_bounded_replan(
        self,
        *,
        claim_id: str,
        trigger: str,
        summary_state: dict[str, Any],
        replan_events: list[dict[str, Any]],
        audit_events: list[dict[str, Any]],
        agent_timings_ms: dict[str, float],
    ) -> dict[str, Any]:
        if len(replan_events) >= self.max_replans:
            evt = {
                "replan_index": len(replan_events),
                "trigger": trigger,
                "action": "escalate_conflict",
                "replan_reason": f"Bounded max_replans ({self.max_replans}) reached; halting loop",
                "tasks_to_rerun": [],
            }
            audit_events.append(
                {
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "claim_id": claim_id,
                    "event_type": "bounded_replan_limit_reached",
                    **evt,
                }
            )
            return evt

        t0 = time.perf_counter()
        rep = self.qwen_planner.evaluate_replan(
            claim_id,
            summary_state=summary_state,
            replan_count=len(replan_events),
            max_replans=self.max_replans,
        )
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        agent_timings_ms["planner_replan_ms"] = round(
            agent_timings_ms.get("planner_replan_ms", 0.0) + ms, 2
        )
        evt = {
            "replan_index": len(replan_events) + 1,
            "trigger": trigger,
            "action": rep["action"],
            "replan_reason": rep["replan_reason"],
            "tasks_to_rerun": rep.get("tasks_to_rerun", []),
            "escalation_notes": rep.get("escalation_notes", []),
            "latency_ms": ms,
        }
        replan_events.append(evt)
        audit_events.append(
            {
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "claim_id": claim_id,
                "event_type": "planner_replan_evaluated",
                **evt,
            }
        )
        return evt

    def _safe_escalation_result(
        self,
        *,
        claim_id: str,
        plan_dict: dict[str, Any] | None,
        planner_valid: bool,
        error_reason: str,
        issue_categories: list[str],
        raw_ing: dict[str, Any],
        replan_events: list[dict[str, Any]],
        agent_timings_ms: dict[str, float],
        audit_events: list[dict[str, Any]],
        task_outputs: dict[str, Any],
        trace: list[dict[str, Any]],
        recommended_action: str = RecommendedAction.RECOMMEND_ESCALATION.value,
        extra_fraud: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return {
            "claim_id": claim_id,
            "mode": self.mode,
            "planner_valid": planner_valid,
            "plan": plan_dict,
            "trace": trace,
            "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
            "final_outcome": WORKFLOW_PENDING_HUMAN_DECISION,
            "final_decision": None,
            "recommended_action": recommended_action,
            "provisional_payout": 0.0,
            "approved_payout": None,
            "requires_human_review": True,
            "issue_categories": list(dict.fromkeys(issue_categories)),
            "validation_failures": [error_reason],
            "deduction_explanations": [],
            "human_review_reasons": [error_reason],
            "supporting_evidence": {
                "validation_failures": [error_reason],
                "missing_documents": raw_ing["missing_documents"],
                "duplicate_documents": raw_ing["duplicate_documents"],
                "consistency_issues": raw_ing["consistency_issues"],
                "fraud_assessment": extra_fraud or {"fraud_risk_level": "low", "confirmed_fraud": False},
            },
            "missing_documents": raw_ing["missing_documents"],
            "duplicate_documents": raw_ing["duplicate_documents"],
            "consistency_issues": raw_ing["consistency_issues"],
            "mean_ocr_confidence": raw_ing["mean_ocr_confidence"],
            "ocr_confidence_available": raw_ing.get("ocr_confidence_available", True),
            "ocr_backend": self.ocr_backend,
            "ocr_telemetry": raw_ing.get("ocr_telemetry"),
            "glm_ocr_pages": [p for d in raw_ing["documents"] for p in d.get("ocr_pages", [])],
            "replan_events": replan_events,
            "replan_count": len(replan_events),
            "agent_timings_ms": agent_timings_ms,
            "task_outputs": task_outputs,
            "model_call_telemetry": [
                c for c in self.client.get_call_logs() if c["claim_id"] == claim_id
            ],
            "routing_audit_events": (
                [e for e in self.routed_client.get_routing_events() if e.get("claim_id") == claim_id]
                if self.routed_client is not None
                else []
            ),
            "audit_events": audit_events,
            "audit_history": self.audit_log.get_decisions(claim_id),
        }

    def _get_groq_service(self) -> GroqExtractionService:
        if self.groq_service is not None:
            return self.groq_service
        self.groq_service = GroqExtractionService(
            model=self.groq_model,
            timeout_seconds=self.groq_timeout_seconds,
            max_retries=self.groq_max_retries,
            routed_client=self.routed_client,
        )
        return self.groq_service

    @staticmethod
    def _is_valid_groq_field(field: str, value: Any) -> bool:
        if value is None:
            return False
        if field == "stay_days":
            return not isinstance(value, bool) and isinstance(value, int) and value > 0
        if field in ("room_rent_per_day", "doctor_nursing", "medicines", "consumables", "printed_bill_total"):
            return not isinstance(value, bool) and isinstance(value, (int, float)) and float(value) >= 0
        if field in ("diagnosis_codes", "procedure_codes"):
            return isinstance(value, list) and len(value) > 0 and all(isinstance(x, str) and x.strip() for x in value)
        if field == "hospital_name":
            return isinstance(value, str) and bool(value.strip())
        if isinstance(value, str):
            return bool(value.strip())
        return False

    def _reconcile_groq_extraction(
        self,
        *,
        claim_id: str,
        raw_ing: dict[str, Any],
        groq_res: dict[str, Any],
        allow_fallback: bool,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], bool, str | None]:
        """Reconcile Groq structured extraction with deterministic validation and provenance tracking."""
        det_merged = copy.deepcopy(raw_ing["merged_data"])
        provenance: list[dict[str, Any]] = []

        if not groq_res.get("ok"):
            if not allow_fallback:
                for fname in _GROQ_SCHEMA_FIELDS:
                    provenance.append(
                        {
                            "field": fname,
                            "ocr_value": det_merged.get(fname),
                            "groq_value": None,
                            "final_value": None,
                            "source": "groq_failed_no_fallback",
                            "validation_status": "failed",
                        }
                    )
                for pfield in _DETERMINISTIC_POLICY_EXTRA_FIELDS:
                    provenance.append(
                        {
                            "field": pfield,
                            "ocr_value": det_merged.get(pfield),
                            "groq_value": None,
                            "final_value": det_merged.get(pfield),
                            "source": "deterministic_ocr_intake",
                            "validation_status": "not_consumed_due_to_groq_failure",
                        }
                    )
                doc_fail = {
                    "status": "failed",
                    "executor": ExecutorName.DOCUMENT_EXTRACTION.value,
                    "claim_id": claim_id,
                    "failure_reason": str(groq_res.get("error_type") or "groq_extraction_failed"),
                    "error": redact_sensitive_text(
                        f"Groq extraction failed ({groq_res.get('error_type')}): {groq_res.get('error_message')}"
                    ),
                    "missing_documents": list(raw_ing.get("missing_documents") or []),
                    "data": {},
                    "ingestion": raw_ing,
                    "groq_extraction": scrub_sensitive_diagnostics(groq_res),
                    "field_provenance": provenance,
                }
                return doc_fail, provenance, False, doc_fail["error"]

            # Hybrid mode explicit fallback on Groq API/schema/grounding failure
            fallback_reason = redact_sensitive_text(
                f"Groq stage failed ({groq_res.get('error_type')}): {groq_res.get('error_message')}; fell back to deterministic extraction"
            )
            det_out = self.det_doc.execute(claim_id, det_merged, ingestion_report=raw_ing)
            det_data = det_out.get("data") or det_merged
            for fname in _GROQ_SCHEMA_FIELDS:
                provenance.append(
                    {
                        "field": fname,
                        "ocr_value": det_merged.get(fname),
                        "groq_value": None,
                        "final_value": det_data.get(fname),
                        "source": "fallback_deterministic_ocr",
                        "validation_status": "fallback_applied",
                    }
                )
            for pfield in _DETERMINISTIC_POLICY_EXTRA_FIELDS:
                provenance.append(
                    {
                        "field": pfield,
                        "ocr_value": det_merged.get(pfield),
                        "groq_value": None,
                        "final_value": det_merged.get(pfield),
                        "source": "deterministic_policy_intake",
                        "validation_status": "accepted_deterministic",
                    }
                )
            doc_out = dict(det_out)
            doc_out["groq_extraction"] = scrub_sensitive_diagnostics(groq_res)
            doc_out["field_provenance"] = provenance
            return doc_out, provenance, True, fallback_reason

        # Groq succeeded schema + grounding checks
        llm_data = groq_res["llm_interpretation"]
        groq_fields = llm_data["extracted_fields"]
        effective_data = copy.deepcopy(det_merged)
        field_fallbacks: list[str] = []

        for fname in _GROQ_SCHEMA_FIELDS:
            ocr_val = det_merged.get(fname)
            groq_val = groq_fields.get(fname)
            if self._is_valid_groq_field(fname, groq_val):
                effective_data[fname] = copy.deepcopy(groq_val)
                provenance.append(
                    {
                        "field": fname,
                        "ocr_value": ocr_val,
                        "groq_value": groq_val,
                        "final_value": groq_val,
                        "source": "groq_llm",
                        "validation_status": "accepted_after_deterministic_validation",
                    }
                )
            elif allow_fallback and self._is_valid_groq_field(fname, ocr_val):
                effective_data[fname] = copy.deepcopy(ocr_val)
                field_fallbacks.append(fname)
                provenance.append(
                    {
                        "field": fname,
                        "ocr_value": ocr_val,
                        "groq_value": groq_val,
                        "final_value": ocr_val,
                        "source": "fallback_deterministic_ocr",
                        "validation_status": "fallback_applied",
                    }
                )
            else:
                effective_data[fname] = copy.deepcopy(groq_val)
                status_tag = "null_preserved" if (groq_val is None and ocr_val is None) else "missing_or_invalid"
                provenance.append(
                    {
                        "field": fname,
                        "ocr_value": ocr_val,
                        "groq_value": groq_val,
                        "final_value": groq_val,
                        "source": "groq_llm",
                        "validation_status": status_tag,
                    }
                )

        for pfield in _DETERMINISTIC_POLICY_EXTRA_FIELDS:
            provenance.append(
                {
                    "field": pfield,
                    "ocr_value": det_merged.get(pfield),
                    "groq_value": None,
                    "final_value": det_merged.get(pfield),
                    "source": "deterministic_policy_intake",
                    "validation_status": "accepted_deterministic",
                }
            )

        effective_missing = list(
            dict.fromkeys([*(raw_ing.get("missing_documents") or []), *(llm_data.get("missing_documents") or [])])
        )
        effective_ing = copy.deepcopy(raw_ing)
        effective_ing["merged_data"] = effective_data
        effective_ing["missing_documents"] = effective_missing

        det_exec_out = self.det_doc.execute(claim_id, effective_data, ingestion_report=effective_ing)
        doc_out = dict(det_exec_out)
        doc_out["groq_extraction"] = scrub_sensitive_diagnostics(groq_res)
        doc_out["field_provenance"] = provenance

        fallback_used = bool(field_fallbacks)
        fallback_reason = (
            f"Deterministic OCR fallback supplied missing/invalid Groq field(s): {', '.join(field_fallbacks)}"
            if field_fallbacks
            else None
        )
        return doc_out, provenance, fallback_used, fallback_reason

    def _process_claim_groq_hybrid(
        self,
        *,
        claim_id: str,
        docs_path: Path,
        t_start: float,
        audit_events: list[dict[str, Any]],
        agent_timings_ms: dict[str, float],
        replan_events: list[dict[str, Any]],
        log_event: Any,
        progress_callback: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Execute Groq or Hybrid pipeline: Live Groq extraction + strict deterministic downstream executors."""

        def _emit(payload: dict[str, Any]) -> None:
            if progress_callback is not None:
                progress_callback(scrub_sensitive_diagnostics(payload))

        allow_fallback = self.mode == "hybrid"
        eff_policy = (
            self._explicit_cloud_privacy_policy
            if self._explicit_cloud_privacy_policy is not None
            else CloudPrivacyPolicy(
                cloud_routing_enabled=True,
                local_only=False,
                allow_sensitive_claim_cloud=False,
                allow_synthetic_non_sensitive_cloud=True,
            )
        )
        privacy_eval = evaluate_cloud_privacy(eff_policy, self.privacy_context)
        log_event("cloud_privacy_evaluated", privacy_eval.to_dict())
        _emit({"event": "privacy_evaluated", "allowed": privacy_eval.allowed, "reason": privacy_eval.reason})

        if not privacy_eval.allowed:
            empty_ing = {
                "documents": [],
                "document_count": 0,
                "missing_documents": [],
                "duplicate_documents": [],
                "consistency_issues": [],
                "mean_ocr_confidence": None,
                "ocr_confidence_available": False,
            }
            agent_timings_ms["total_pipeline_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
            out = self._safe_escalation_result(
                claim_id=claim_id,
                plan_dict=None,
                planner_valid=False,
                error_reason=f"CLOUD_PRIVACY_BLOCKED ({privacy_eval.reason})",
                issue_categories=[IssueCategory.HUMAN_DECISION_PENDING.value],
                raw_ing=empty_ing,
                replan_events=replan_events,
                agent_timings_ms=agent_timings_ms,
                audit_events=audit_events,
                task_outputs={},
                trace=[],
            )
            out["groq_extraction"] = scrub_sensitive_diagnostics(
                {
                    "provider": "groq",
                    "model": self.groq_model,
                    "api_called": False,
                    "llm_stage_status": "blocked_by_privacy_gate",
                    "fallback_used": False,
                    "fallback_reason": None,
                    "telemetry": {
                        "provider": "groq",
                        "model": self.groq_model,
                        "api_called": False,
                        "ok": False,
                        "schema_valid": False,
                        "error_category": "CLOUD_PRIVACY_BLOCKED",
                        "error_message": f"CLOUD_PRIVACY_BLOCKED ({privacy_eval.reason})",
                    },
                    "field_provenance": [],
                }
            )
            return scrub_sensitive_diagnostics(out)

        # Stage 1: Deterministic 5-task DAG plan
        _emit({"event": "planner_started", "claim_id": claim_id, "mode": self.mode})
        t_pl0 = time.perf_counter()
        plan = self.det_planner.create_plan(claim_id)
        agent_timings_ms["planner_ms"] = round((time.perf_counter() - t_pl0) * 1000.0, 2)
        _emit(
            {
                "event": "planner_completed",
                "claim_id": claim_id,
                "task_count": len(plan.tasks),
                "duration_ms": agent_timings_ms["planner_ms"],
            }
        )

        # Stage 2: Local PDF/OCR text ingestion
        _emit({"event": "ocr_ingestion_started", "claim_id": claim_id, "ocr_backend": self.ocr_backend})
        t_ing0 = time.perf_counter()
        raw_ing = ingest_claim_package(
            claim_id,
            documents_dir=docs_path,
            ocr_backend=self.ocr_backend,
            glm_ocr_adapter=self.glm_ocr_adapter,
            unload_glm_after_ocr=self.unload_models_between_stages,
        )
        agent_timings_ms["pdf_ocr_ingestion_ms"] = round((time.perf_counter() - t_ing0) * 1000.0, 2)
        _emit(
            {
                "event": "ocr_ingestion_completed",
                "claim_id": claim_id,
                "document_count": raw_ing["document_count"],
                "duration_ms": agent_timings_ms["pdf_ocr_ingestion_ms"],
            }
        )
        log_event(
            "ocr_ingestion_completed",
            {
                "ocr_backend": self.ocr_backend,
                "document_count": raw_ing["document_count"],
                "missing_documents": raw_ing["missing_documents"],
                "duplicate_documents": raw_ing["duplicate_documents"],
                "mean_ocr_confidence": raw_ing["mean_ocr_confidence"],
                "ocr_telemetry": raw_ing.get("ocr_telemetry"),
            },
        )

        # Stage 3: Live Groq Document Extraction + deterministic validation / explicit hybrid fallback
        _emit({"event": "task_started", "task_id": "TASK-001", "executor": ExecutorName.DOCUMENT_EXTRACTION.value})
        t_doc0 = time.perf_counter()
        groq_res = self._get_groq_service().extract_claim_documents(
            claim_id,
            raw_ing["documents"],
            raw_ing,
            privacy_context=self.privacy_context,
        )
        _emit(
            {
                "event": "groq_api_completed",
                "task_id": "TASK-001",
                "ok": bool(groq_res.get("ok")),
                "provider": "groq",
                "model": groq_res.get("model", self.groq_model),
                "api_called": bool(groq_res.get("api_called")),
                "telemetry": groq_res.get("telemetry") or {},
            }
        )
        doc_out, provenance, fallback_used, fallback_reason = self._reconcile_groq_extraction(
            claim_id=claim_id,
            raw_ing=raw_ing,
            groq_res=groq_res,
            allow_fallback=allow_fallback,
        )
        agent_timings_ms["document_extraction_ms"] = round((time.perf_counter() - t_doc0) * 1000.0, 2)

        if fallback_used:
            log_event("groq_fallback_to_deterministic", {"fallback_reason": fallback_reason})
            _emit({"event": "fallback_activated", "task_id": "TASK-001", "reason": fallback_reason})

        llm_stage_status = (
            "success"
            if groq_res.get("ok") and not fallback_used
            else ("partial_fallback" if groq_res.get("ok") and fallback_used else "failed")
        )
        llm_data = groq_res.get("llm_interpretation") or {}
        groq_diag = scrub_sensitive_diagnostics(
            {
                "provider": "groq",
                "model": groq_res.get("model", self.groq_model),
                "api_called": bool(groq_res.get("api_called")),
                "llm_stage_status": llm_stage_status,
                "fallback_used": fallback_used,
                "fallback_reason": fallback_reason,
                "telemetry": groq_res.get("telemetry") or {},
                "field_provenance": provenance,
                "classifications": llm_data.get("classifications") or [],
                "advisory_inconsistencies": llm_data.get("inconsistencies") or [],
                "advisory_uncertainties": llm_data.get("uncertainties") or [],
                "hallucinations_detected": groq_res.get("hallucinations_detected") or [],
            }
        )

        outputs: dict[str, Any] = {"TASK-001": doc_out}
        trace: list[dict[str, Any]] = [
            {
                "task_id": "TASK-001",
                "executor": ExecutorName.DOCUMENT_EXTRACTION.value,
                "status": doc_out["status"],
                "failure_reason": doc_out.get("failure_reason"),
            }
        ]
        log_event(
            "document_extraction_completed",
            {
                "status": doc_out["status"],
                "failure_reason": doc_out.get("failure_reason"),
                "llm_stage_status": llm_stage_status,
                "fallback_used": fallback_used,
            },
        )
        _emit(
            {
                "event": "task_completed",
                "task_id": "TASK-001",
                "executor": ExecutorName.DOCUMENT_EXTRACTION.value,
                "status": doc_out["status"],
                "duration_ms": agent_timings_ms["document_extraction_ms"],
            }
        )

        if doc_out["status"] != "success":
            for tid, ename in (
                ("TASK-002", ExecutorName.POLICY_CHECK.value),
                ("TASK-003", ExecutorName.MEDICAL_CODE_CHECK.value),
                ("TASK-004", ExecutorName.FRAUD_SCORE.value),
                ("TASK-005", ExecutorName.PAYOUT_CALCULATOR.value),
            ):
                trace.append(
                    {
                        "task_id": tid,
                        "executor": ename,
                        "status": "skipped",
                        "reason": str(doc_out.get("failure_reason") or "document_extraction_failed"),
                    }
                )
                _emit(
                    {
                        "event": "task_skipped",
                        "task_id": tid,
                        "executor": ename,
                        "reason": str(doc_out.get("failure_reason") or "document_extraction_failed"),
                    }
                )

            eff_missing = list(doc_out.get("missing_documents") or raw_ing.get("missing_documents") or [])
            rec_action = (
                RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value
                if doc_out.get("failure_reason") == "missing_documents" or eff_missing
                else RecommendedAction.RECOMMEND_ESCALATION.value
            )
            cats = (
                [IssueCategory.MISSING_DOCUMENTS.value, IssueCategory.HUMAN_DECISION_PENDING.value]
                if rec_action == RecommendedAction.RECOMMEND_REQUEST_DOCUMENTS.value
                else [IssueCategory.BILL_DISCREPANCY.value, IssueCategory.HUMAN_DECISION_PENDING.value]
            )
            if not groq_res.get("ok") and not fallback_used:
                cats = [IssueCategory.HUMAN_DECISION_PENDING.value]

            agent_timings_ms["total_pipeline_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
            out = self._safe_escalation_result(
                claim_id=claim_id,
                plan_dict=plan.to_dict(),
                planner_valid=True,
                error_reason=str(doc_out.get("error") or "Extraction incomplete"),
                issue_categories=cats,
                recommended_action=rec_action,
                raw_ing={**raw_ing, "missing_documents": eff_missing},
                replan_events=replan_events,
                agent_timings_ms=agent_timings_ms,
                audit_events=audit_events,
                task_outputs=outputs,
                trace=trace,
            )
            out["groq_extraction"] = groq_diag
            out["model_call_telemetry"] = scrub_sensitive_diagnostics([groq_diag["telemetry"]])
            return scrub_sensitive_diagnostics(out)

        # Stage 4: Deterministic parallel Policy, Medical-Code & Fraud Executors
        claim_data = doc_out["data"]
        consistency_issues = list(raw_ing.get("consistency_issues") or [])
        dup_docs = list(raw_ing.get("duplicate_documents") or [])

        def _run_pol() -> tuple[dict[str, Any], float]:
            t0 = time.perf_counter()
            pol_rec = claim_data.get("policy_record") or {}
            pol_id = pol_rec.get("policy_id") or claim_data.get("policy_id")
            prior_si = (
                self.history_store.get_utilized_sum_insured(pol_id, exclude_claim_id=claim_id)
                if self.history_store is not None
                else None
            )
            r = self.det_policy.execute(claim_data, prior_utilized_sum_insured=prior_si)
            return r, round((time.perf_counter() - t0) * 1000.0, 2)

        def _run_med() -> tuple[dict[str, Any], float]:
            t0 = time.perf_counter()
            r = self.det_med.execute(
                claim_data["diagnosis_codes"],
                claim_data["procedure_codes"],
                consistency_issues=consistency_issues,
            )
            return r, round((time.perf_counter() - t0) * 1000.0, 2)

        def _run_fraud() -> tuple[dict[str, Any], float]:
            t0 = time.perf_counter()
            overlaps = (
                self.history_store.find_overlapping_claims(
                    patient_id=claim_data.get("patient_id"),
                    admission_date=claim_data.get("admission_date"),
                    discharge_date=claim_data.get("discharge_date"),
                    exclude_claim_id=claim_id,
                )
                if self.history_store is not None
                else None
            )
            r = self.det_fraud.execute(
                claim_data,
                consistency_issues=consistency_issues,
                duplicate_documents=dup_docs,
                overlapping_claims=overlaps,
            )
            return r, round((time.perf_counter() - t0) * 1000.0, 2)

        _emit({"event": "parallel_stage5_started", "claim_id": claim_id, "tasks": ["TASK-002", "TASK-003", "TASK-004"]})
        with ThreadPoolExecutor(max_workers=3) as pool:
            f_pol = pool.submit(contextvars.copy_context().run, _run_pol)
            f_med = pool.submit(contextvars.copy_context().run, _run_med)
            f_frd = pool.submit(contextvars.copy_context().run, _run_fraud)
            pol_out, pol_ms = f_pol.result()
            med_out, med_ms = f_med.result()
            fraud_out, fraud_ms = f_frd.result()

        agent_timings_ms["policy_check_ms"] = pol_ms
        agent_timings_ms["medical_code_check_ms"] = med_ms
        agent_timings_ms["fraud_score_ms"] = fraud_ms
        _emit(
            {
                "event": "parallel_stage5_completed",
                "claim_id": claim_id,
                "timings_ms": {"TASK-002": pol_ms, "TASK-003": med_ms, "TASK-004": fraud_ms},
            }
        )

        outputs["TASK-002"] = pol_out
        outputs["TASK-003"] = med_out
        outputs["TASK-004"] = fraud_out
        for tid, ename, res_obj in (
            ("TASK-002", ExecutorName.POLICY_CHECK.value, pol_out),
            ("TASK-003", ExecutorName.MEDICAL_CODE_CHECK.value, med_out),
            ("TASK-004", ExecutorName.FRAUD_SCORE.value, fraud_out),
        ):
            trace.append({"task_id": tid, "executor": ename, "status": res_obj.get("status"), "ok": True})
        log_event(
            "parallel_agents_completed",
            {"policy_status": pol_out.get("status"), "medical_status": med_out.get("status"), "fraud_status": fraud_out.get("status")},
        )

        # Stage 5: Deterministic Pre-Payout Validation Gate & PayoutCalculatorExecutor
        has_missing_policy = IssueCategory.MISSING_POLICY_INFORMATION.value in (pol_out.get("issue_categories") or [])
        if consistency_issues or has_missing_policy:
            cats = list(
                dict.fromkeys(
                    (pol_out.get("issue_categories") or [])
                    + (med_out.get("issue_categories") or [])
                    + (fraud_out.get("issue_categories") or [])
                    + [IssueCategory.HUMAN_DECISION_PENDING.value]
                )
            )
            reasons = list(
                dict.fromkeys(
                    (pol_out.get("reasons") or [])
                    + (med_out.get("reasons") or [])
                    + [i.get("details", "") for i in consistency_issues if i.get("details")]
                )
            )
            trace.append(
                {
                    "task_id": "TASK-005",
                    "executor": ExecutorName.PAYOUT_CALCULATOR.value,
                    "status": "skipped_validation_gate",
                    "reason": "Blocked payout calculator due to contradictory or incomplete inputs",
                }
            )
            _emit({"event": "task_skipped", "task_id": "TASK-005", "executor": ExecutorName.PAYOUT_CALCULATOR.value, "reason": "skipped_validation_gate"})
            agent_timings_ms["total_pipeline_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)
            agent_timings_ms["payout_calculator_ms"] = 0.0
            out = self._safe_escalation_result(
                claim_id=claim_id,
                plan_dict=plan.to_dict(),
                planner_valid=True,
                error_reason="; ".join(reasons) or "Conflicting or incomplete inputs detected",
                issue_categories=cats,
                raw_ing=raw_ing,
                replan_events=replan_events,
                agent_timings_ms=agent_timings_ms,
                audit_events=audit_events,
                task_outputs=outputs,
                trace=trace,
                extra_fraud=fraud_out,
            )
            out["groq_extraction"] = groq_diag
            out["model_call_telemetry"] = scrub_sensitive_diagnostics([groq_diag["telemetry"]])
            return scrub_sensitive_diagnostics(out)

        _emit({"event": "task_started", "task_id": "TASK-005", "executor": ExecutorName.PAYOUT_CALCULATOR.value})
        t_pay0 = time.perf_counter()
        pay_out = self.det_payout.execute(
            claim_data,
            pol_out,
            med_out,
            fraud_result=fraud_out,
            consistency_issues=consistency_issues,
        )
        agent_timings_ms["payout_calculator_ms"] = round((time.perf_counter() - t_pay0) * 1000.0, 2)
        outputs["TASK-005"] = pay_out
        trace.append(
            {
                "task_id": "TASK-005",
                "executor": ExecutorName.PAYOUT_CALCULATOR.value,
                "status": pay_out["status"],
                "workflow_status": pay_out["workflow_status"],
                "recommended_action": pay_out["recommended_action"],
                "provisional_payout": pay_out["provisional_payout"],
            }
        )
        _emit(
            {
                "event": "task_completed",
                "task_id": "TASK-005",
                "executor": ExecutorName.PAYOUT_CALCULATOR.value,
                "status": pay_out["status"],
                "duration_ms": agent_timings_ms["payout_calculator_ms"],
            }
        )
        log_event(
            "payout_calculator_completed",
            {
                "recommended_action": pay_out["recommended_action"],
                "provisional_payout": pay_out["provisional_payout"],
                "issue_categories": pay_out["issue_categories"],
            },
        )
        agent_timings_ms["total_pipeline_ms"] = round((time.perf_counter() - t_start) * 1000.0, 2)

        final_res = {
            "claim_id": claim_id,
            "mode": self.mode,
            "planner_valid": True,
            "plan": plan.to_dict(),
            "trace": trace,
            "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
            "final_outcome": WORKFLOW_PENDING_HUMAN_DECISION,
            "final_decision": None,
            "recommended_action": pay_out["recommended_action"],
            "provisional_payout": pay_out["provisional_payout"],
            "approved_payout": None,
            "requires_human_review": True,
            "issue_categories": pay_out["issue_categories"],
            "validation_failures": pay_out["validation_failures"],
            "deduction_explanations": pay_out["deduction_explanations"],
            "human_review_reasons": pay_out["human_review_reasons"],
            "supporting_evidence": pay_out["supporting_evidence"],
            "missing_documents": raw_ing["missing_documents"],
            "duplicate_documents": raw_ing["duplicate_documents"],
            "consistency_issues": consistency_issues,
            "mean_ocr_confidence": raw_ing["mean_ocr_confidence"],
            "ocr_confidence_available": raw_ing.get("ocr_confidence_available", True),
            "ocr_backend": self.ocr_backend,
            "ocr_telemetry": raw_ing.get("ocr_telemetry"),
            "replan_events": replan_events,
            "replan_count": len(replan_events),
            "agent_timings_ms": agent_timings_ms,
            "task_outputs": outputs,
            "groq_extraction": groq_diag,
            "model_call_telemetry": scrub_sensitive_diagnostics([groq_diag["telemetry"]]),
            "routing_audit_events": scrub_sensitive_diagnostics(
                [e for e in self.routed_client.get_routing_events() if e.get("claim_id") == claim_id]
                if self.routed_client is not None
                else []
            ),
            "audit_events": audit_events,
            "audit_history": self.audit_log.get_decisions(claim_id),
        }
        return scrub_sensitive_diagnostics(final_res)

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
        return self.audit_log.apply_decision(
            workflow_result,
            officer_id=officer_id,
            decision=decision,
            decision_reason=decision_reason,
            supporting_evidence=supporting_evidence,
            approved_payout=approved_payout,
            timestamp=timestamp,
        )
