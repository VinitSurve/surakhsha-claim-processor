"""Backend data preparation and orchestration adapters for the optional Streamlit UI.

This module contains zero ``streamlit`` imports so core Suraksha packages and tests
remain functional without the optional ``[dashboard]`` extra installed. Every financial,
execution, dataset, and cost figure delegates strictly to existing backend modules
and project artifacts without fabricating statistics or duplicating business logic.
"""

from __future__ import annotations

import copy
import datetime as dt
import html
import io
import json
import platform
import re
from pathlib import Path
from typing import Any, Callable

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from suraksha_claim_processor.cost_analysis import (
    AssignmentWorkloadAssumption,
    compute_assignment_cost_comparison,
    summarize_measured_phase3_tokens,
)
from suraksha_claim_processor.financials import (
    TEMPLATE_BY_ICD10,
    TEMPLATE_BY_PROC,
    VALID_ICD10_CODES,
    VALID_PROCEDURE_CODES,
    calculate_payout,
)
from suraksha_claim_processor.groq_service import (
    DEFAULT_GROQ_MODEL,
    GroqExtractionService,
    check_groq_service_readiness,
    redact_sensitive_text,
    scrub_sensitive_diagnostics,
)
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION
from suraksha_claim_processor.llm.fallback import evaluate_local_ollama_memory
from suraksha_claim_processor.llm.privacy import PrivacyRequestContext
from suraksha_claim_processor.llm_client import OllamaClient, OllamaConfig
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

EXECUTION_MODES: dict[str, str] = {
    "deterministic": "Deterministic Baseline (ClaimPipelineRunner, Kahn Sequential DAG, 0 LLM calls)",
    "groq": "Live Groq Inference Required (Groq Extraction -> Deterministic Executors, Zero Silent Fallback)",
    "hybrid": "Hybrid Mode (Live Groq Extraction + Deterministic Validation & Explicit Recorded Fallback)",
    "orchestrated_local": "Orchestrated DAG + Parallel Stage 5 (qwen_planner_deterministic_executors, Local Ollama qwen3:8b)",
    "sequential": "Sequential Kahn DAG (deterministic_baseline / ClaimPipelineRunner, 0 LLM calls)",
}

GROQ_SELECTABLE_MODELS: tuple[str, ...] = (
    DEFAULT_GROQ_MODEL,
    "openai/gpt-oss-20b",
)

FEATURED_DEMO_CLAIMS: tuple[str, ...] = (
    "C-7781",    # Room limit exceeded + proportionate deduction -> INR 63,000 provisional
    "CLM-0217",  # Complete valid claim -> clean INR 65,200 approval recommendation
    "CLM-0218",  # Missing hospital bill -> RECOMMEND_REQUEST_DOCUMENTS (escalation)
    "CLM-0227",  # Duplicate bill -> pre-payout escalation hold
    "CLM-0238",  # Suspicious patterns -> elevated fraud risk (confirmed_fraud=False)
    "CLM-0222",  # Expired policy -> human escalation without autonomous rejection
    "CLM-0229",  # Unrecognized medical codes -> medical hold
    "CLM-0213",  # Incorrect bill totals -> arithmetic hold
    "CLM-0232",  # Co-payment deduction
    "CLM-0239",  # Excluded consumables deduction
)

_STAGE_DISPLAY: tuple[tuple[str, str, str, str], ...] = (
    ("TASK-001", "document_extraction", "1. Document Extraction", "document_extraction_ms"),
    ("TASK-002", "policy_check", "2. Policy Check", "policy_check_ms"),
    ("TASK-003", "medical_code_check", "3. Medical-Code Check", "medical_code_check_ms"),
    ("TASK-004", "fraud_score", "4. Fraud Assessment", "fraud_score_ms"),
    ("TASK-005", "payout_calculator", "5. Payout Calculation", "payout_calculator_ms"),
)

_HOST_PATH_PREFIX_RE = re.compile(r"/(?:Users|home|private|var|tmp)/[^\s\"',;]+")
_EXTRA_ICD10_LABELS: dict[str, str] = {
    "I10": "Essential (Primary) Hypertension",
    "E11.9": "Type 2 Diabetes Mellitus Without Complications",
    "J45.909": "Unspecified Asthma, Uncomplicated",
    "N39.0": "Urinary Tract Infection, Site Not Specified",
    "K29.70": "Gastritis, Unspecified, Without Bleeding",
}


def _sanitize_text(text: str, repo_root: Path | None = None) -> str:
    """Scrub host filesystem path strings and secret/alias/org tokens cleanly."""
    return redact_sensitive_text(text, repo_root=repo_root)


def _scrub_host_paths(value: Any, repo_root: Path | None = None) -> Any:
    """Recursively strip forbidden keys and scrub paths/secrets/aliases/org identifiers."""
    return scrub_sensitive_diagnostics(value, repo_root=repo_root)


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
    """Load validated dataset manifests, 2,500-claim benchmark, Groq 299-claim, OCR, and Phase 3 reports."""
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
    exp_summary, err = load_json_safe(
        root / "data" / "synthetic" / "expanded" / "manifests" / "expanded_dataset_summary.json"
    )
    if err:
        warnings.append(err)
    exp_eval, err = load_json_safe(
        root / "data" / "synthetic" / "expanded" / "reports" / "executor_evaluation.json"
    )
    if err:
        warnings.append(err)
    exp_replan, _ = load_json_safe(
        root / "data" / "synthetic" / "expanded" / "reports" / "planner_replanning_evaluation.json"
    )

    groq_299_path = root / "reports" / "groq_extraction_eval_299" / "summary_metrics.json"
    groq_299_src_name = "reports/groq_extraction_eval_299/summary_metrics.json"
    if not groq_299_path.exists():
        groq_299_path = root / "reports" / "groq_extraction_eval_299" / "validation_299_results.json"
        groq_299_src_name = "reports/groq_extraction_eval_299/validation_299_results.json"
    groq_299_rep, err = load_json_safe(groq_299_path)
    if err:
        warnings.append(err)

    cms_manifest, _ = load_json_safe(root / "data" / "real" / "manifests" / "real_dataset_manifest.json")
    indian_manifest, _ = load_json_safe(
        root / "data" / "real_indian" / "manifests" / "real_indian_dataset_manifest.json"
    )
    ocr_rep, err = load_json_safe(root / "reports" / "glm_ocr" / "ocr_metrics.json")
    if err:
        warnings.append(err)
    p3_comp, err = load_json_safe(root / "reports" / "phase3_semantic_evaluation" / "comparison_metrics.json")
    if err:
        warnings.append(err)
    p3_track_c, err = load_json_safe(
        root / "reports" / "phase3_semantic_evaluation" / "track_c_counterfactual_metrics.json"
    )
    if err:
        warnings.append(err)

    # --- Primary 250-Claim Legacy Dataset Manifests ---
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

    # --- Expanded 2,500-Claim Dataset & Splits ---
    exp_splits_rows: list[dict[str, Any]] = []
    if exp_summary and isinstance(exp_summary.get("splits_combined_2500"), dict):
        comb = exp_summary["splits_combined_2500"]
        new_sp = exp_summary.get("splits_new_2250") or {}
        leg_map = {"development": "train", "validation": "validation", "held_out_test": "test"}
        leg_splits = (ds_summary or {}).get("splits") or {}
        for sp_key in ("development", "validation", "held_out_test"):
            if sp_key in comb:
                leg_cnt = ((leg_splits.get(leg_map[sp_key]) or {}).get("claims")) if isinstance(leg_splits, dict) else None
                exp_splits_rows.append(
                    {
                        "split": sp_key,
                        "claims": comb.get(sp_key),
                        "legacy_claims": leg_cnt,
                        "new_claims": new_sp.get(sp_key),
                    }
                )

    exp_scenario_counts = (exp_summary or {}).get("scenario_counts_combined_2500") or {}
    exp_scenario_count = len(exp_scenario_counts) if isinstance(exp_scenario_counts, dict) and exp_scenario_counts else None
    exp_render_modes: list[dict[str, Any]] = []
    if exp_summary and isinstance(exp_summary.get("new_canonical_render_modes"), dict):
        leg_rm = (ds_summary or {}).get("render_mode_counts") or {}
        for rmode in ("digital_pdf", "scanned_pdf"):
            new_cnt = exp_summary["new_canonical_render_modes"].get(rmode)
            leg_cnt = leg_rm.get(rmode)
            if new_cnt is not None:
                exp_render_modes.append(
                    {
                        "render_mode": rmode,
                        "legacy_canonical": leg_cnt,
                        "new_canonical": new_cnt,
                        "combined_canonical": (int(leg_cnt or 0) + int(new_cnt)),
                    }
                )

    # --- Expanded 2,500-Claim Post-Fix Executor Evaluation ---
    def _extract_cohort_row(key: str, label: str, scope: str) -> dict[str, Any] | None:
        sub = (exp_eval or {}).get(key)
        if not isinstance(sub, dict):
            return None
        bin_m = sub.get("fraud_risk_binary") or {}
        esc_m = sub.get("human_escalation") or {}
        return {
            "cohort_key": key,
            "cohort": label,
            "scope": scope,
            "claims_total": sub.get("claims_total"),
            "claims_completed": sub.get("claims_completed"),
            "runtime_errors": sub.get("executor_runtime_errors"),
            "doc_classification_accuracy": sub.get("document_classification_accuracy"),
            "field_extraction_accuracy": sub.get("overall_field_extraction_accuracy"),
            "missing_doc_accuracy": sub.get("missing_document_detection_accuracy"),
            "policy_accuracy": sub.get("policy_validation_accuracy"),
            "medical_accuracy": sub.get("medical_validation_accuracy"),
            "fraud_exact_level_accuracy": sub.get("fraud_risk_exact_level_accuracy"),
            "fraud_macro_f1": sub.get("fraud_macro_f1"),
            "fraud_binary_f1": bin_m.get("f1"),
            "fraud_binary_precision": bin_m.get("precision"),
            "fraud_binary_recall": bin_m.get("recall"),
            "fraud_pr_auc": sub.get("fraud_pr_auc"),
            "fraud_brier_score": sub.get("fraud_brier_score"),
            "payout_exact_match_accuracy": sub.get("payout_exact_match_accuracy"),
            "payout_mae_inr": sub.get("payout_mae_inr"),
            "human_escalation_accuracy": esc_m.get("accuracy"),
            "human_escalation_precision": esc_m.get("precision"),
            "human_escalation_recall": esc_m.get("recall"),
            "end_to_end_outcome_accuracy": sub.get("end_to_end_outcome_accuracy"),
            "confirmed_fraud_never_asserted": sub.get("confirmed_fraud_never_asserted"),
            "all_pending_human_decision": sub.get("all_workflows_pending_human_decision"),
        }

    exp_overall = _extract_cohort_row("overall_2500", "Overall Combined (2,500)", "All synthetic claims (CLM-0001..2500)")
    exp_existing_250 = _extract_cohort_row("existing_250", "Original Primary (250)", "Preserved primary claims (CLM-0001..0250)")
    exp_cohorts = [
        row
        for row in (
            exp_overall,
            exp_existing_250,
            _extract_cohort_row("expanded_core_compatible", "Expanded Core-Compatible (1,880)", "Standard policy scenarios (CLM-0251..2500)"),
            _extract_cohort_row("expanded_extended_policy_gap", "Extended-Policy Subset (370)", "Deductible, ICU cap, sublimit, wait, exclusion, dup-claim"),
        )
        if row is not None
    ]
    exp_eval_splits = [
        row
        for row in (
            _extract_cohort_row("split_development", "development (1,750)", "70% family-grouped split"),
            _extract_cohort_row("split_validation", "validation (375)", "15% family-grouped split"),
            _extract_cohort_row("split_held_out_test", "held_out_test (375)", "15% family-grouped split"),
        )
        if row is not None
    ]

    weak_scenarios: list[dict[str, Any]] = []
    raw_scen_summary = (exp_eval or {}).get("by_scenario_summary") or {}
    for sc_name, sc_val in raw_scen_summary.items():
        if isinstance(sc_val, dict) and (
            sc_val.get("outcome_accuracy", 1.0) < 1.0 or sc_val.get("payout_exact_accuracy", 1.0) < 1.0
        ):
            weak_scenarios.append(
                {
                    "scenario": sc_name,
                    "claims": sc_val.get("claims"),
                    "core_compatible": sc_val.get("core_compatible"),
                    "outcome_accuracy": sc_val.get("outcome_accuracy"),
                    "payout_exact_accuracy": sc_val.get("payout_exact_accuracy"),
                    "payout_mae_inr": sc_val.get("payout_mae_inr"),
                }
            )
    weak_scenarios.sort(key=lambda r: (float(r.get("outcome_accuracy") or 0.0), str(r.get("scenario"))))

    replan_summary = None
    if isinstance(exp_replan, dict):
        neg_tests = exp_replan.get("dag_negative_validation_tests") or {}
        op_tests = exp_replan.get("operational_and_replanning_tests") or {}
        replan_summary = {
            "generated_at_utc": exp_replan.get("generated_at_utc"),
            "valid_dag_2500_total": (exp_replan.get("valid_dag_across_2500_claims") or {}).get("total"),
            "valid_dag_2500_passed": (exp_replan.get("valid_dag_across_2500_claims") or {}).get("valid_dags"),
            "negative_dag_passed": sum(1 for v in neg_tests.values() if v is True),
            "negative_dag_total": len(neg_tests),
            "operational_tests_passed": sum(1 for v in op_tests.values() if isinstance(v, dict) and v.get("passed") is True),
            "operational_tests_total": len(op_tests),
            "human_authority_passed": (exp_replan.get("human_authority_enforcement") or {}).get("passed"),
        }

    # --- Separate Groq openai/gpt-oss-120b 299-Claim Validation Extraction Benchmark ---
    groq_299_summary: dict[str, Any] = {
        "available": isinstance(groq_299_rep, dict),
        "source_file": groq_299_src_name if isinstance(groq_299_rep, dict) else None,
        "generated_at_utc": (groq_299_rep or {}).get("generated_at_utc"),
        "split": (groq_299_rep or {}).get("split"),
        "cohort_claims_total": (
            (groq_299_rep or {}).get("cohort_claims_total")
            or ((groq_299_rep or {}).get("completeness") or {}).get("cohort_claims_total")
            or (len((groq_299_rep or {}).get("claims") or []) if isinstance((groq_299_rep or {}).get("claims"), list) else None)
        ),
        "held_out_test_used": False,
        "held_out_test_claims_evaluated": 0,
        "integrated_as_default_extractor": False,
        "deterministic_baseline": {},
        "groq_120b": {},
        "comparison_rows": [],
    }
    g_agg = (groq_299_rep or {}).get("aggregates") or {}
    g_det = g_agg.get("deterministic_baseline")
    g_llm = g_agg.get("openai/gpt-oss-120b")
    if isinstance(g_det, dict) and isinstance(g_llm, dict):
        groq_299_summary["deterministic_baseline"] = {
            k: v for k, v in g_det.items() if k != "credentials_used_ids"
        }
        groq_299_summary["groq_120b"] = {
            k: v for k, v in g_llm.items() if k != "credentials_used_ids"
        }
        groq_299_summary["comparison_rows"] = [
            {
                "Metric": "Schema Validity (Draft 2020-12)",
                "Deterministic Tesseract (299)": g_det.get("schema_validity_rate"),
                "Groq openai/gpt-oss-120b (299 Val)": g_llm.get("schema_validity_rate"),
            },
            {
                "Metric": "Document Classification Accuracy",
                "Deterministic Tesseract (299)": g_det.get("doc_classification_accuracy"),
                "Groq openai/gpt-oss-120b (299 Val)": g_llm.get("doc_classification_accuracy"),
            },
            {
                "Metric": "Missing / Duplicate Docs Exact",
                "Deterministic Tesseract (299)": g_det.get("missing_documents_exact_accuracy"),
                "Groq openai/gpt-oss-120b (299 Val)": g_llm.get("missing_documents_exact_accuracy"),
            },
            {
                "Metric": "Readable 14-Field Accuracy (n=236)",
                "Deterministic Tesseract (299)": g_det.get("overall_14_field_accuracy"),
                "Groq openai/gpt-oss-120b (299 Val)": g_llm.get("overall_14_field_accuracy"),
            },
            {
                "Metric": "14-Field Whole-Claim Exact Match (n=236)",
                "Deterministic Tesseract (299)": g_det.get("readable_claim_14_field_exact_match"),
                "Groq openai/gpt-oss-120b (299 Val)": g_llm.get("readable_claim_14_field_exact_match"),
            },
            {
                "Metric": "Obscured Null Preservation (59 slots)",
                "Deterministic Tesseract (299)": g_det.get("null_preservation_rate"),
                "Groq openai/gpt-oss-120b (299 Val)": g_llm.get("null_preservation_rate"),
            },
            {
                "Metric": "Cross-Doc Inconsistency Detection",
                "Deterministic Tesseract (299)": g_det.get("inconsistency_detection_accuracy"),
                "Groq openai/gpt-oss-120b (299 Val)": g_llm.get("inconsistency_detection_accuracy"),
            },
        ]

    # --- OCR Backend Comparison (189 scanned pages) ---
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
                    "monitored_field_accuracy": eng.get("all_monitored_field_accuracy"),
                    "mean_latency_ms_per_page": eng.get("runtime_per_page_mean_ms"),
                }
            )

    # --- Phase 3 Semantic Evaluation (56 cases) ---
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
                "scope_note": "Live/local end-to-end 56-case Phase 3 run",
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
                "scope_note": "Offline replay using same synthetic oracle; does not prove real-world generalization",
            }
        )

    # --- Reference / Non-Synthetic Auxiliary Assets (Strictly Separated) ---
    ref_datasets = {
        "us_cms": {
            "available": isinstance(cms_manifest, dict),
            "generated_at_utc": (cms_manifest or {}).get("generated_at_utc"),
            "total_verified_real_claims": (cms_manifest or {}).get("total_verified_real_claims"),
            "split_counts": (cms_manifest or {}).get("split_counts") or {},
            "pdfs_attached": 0,
            "scope_note": "De-identified structured US Medicare 2008 BSA PUF rows; NOT Indian cashless PDF packets.",
            "source_file": "data/real/manifests/real_dataset_manifest.json",
        },
        "indian_reference": {
            "available": isinstance(indian_manifest, dict),
            "generated_at_utc": (indian_manifest or {}).get("generated_at_utc"),
            "official_reference_artifacts": ((indian_manifest or {}).get("acquisition_summary") or {}).get(
                "official_reference_artifacts_downloaded"
            ),
            "genuine_cashless_packets": ((indian_manifest or {}).get("acquisition_summary") or {}).get(
                "genuine_indian_cashless_document_packages_acquired"
            ),
            "ombudsman_cases_audited": ((indian_manifest or {}).get("acquisition_summary") or {}).get(
                "genuine_indian_ombudsman_unique_cases_audited_locally"
            ),
            "scope_note": "Public Indian regulatory/FHIR/Ombudsman reference artifacts only; NOT claim training/eval packets.",
            "source_file": "data/real_indian/manifests/real_indian_dataset_manifest.json",
        },
    }

    return {
        "warnings": warnings,
        "dataset": {
            "primary_claims_total": (ds_summary or {}).get("primary_claims_total"),
            "primary_documents_total": (ds_summary or {}).get("primary_documents_total"),
            "scenario_count": scenario_count,
            "generated_at_utc": (ds_summary or {}).get("generated_at_utc"),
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
            "source_file": "data/manifests/dataset_summary.json",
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
            "source_file": "data/manifests/evaluation_report.json",
        },
        "expanded_dataset": {
            "available": isinstance(exp_summary, dict),
            "generated_at_utc": (exp_summary or {}).get("generated_at_utc"),
            "is_synthetic": (exp_summary or {}).get("is_synthetic", True),
            "existing_claims_preserved": (exp_summary or {}).get("existing_claims_preserved"),
            "new_claims_generated": (exp_summary or {}).get("new_claims_generated"),
            "total_unique_claims": (exp_summary or {}).get("total_unique_claims"),
            "existing_pdfs_preserved": (exp_summary or {}).get("existing_pdfs_preserved"),
            "new_canonical_pdfs_generated": (exp_summary or {}).get("new_canonical_pdfs_generated"),
            "new_supplemental_extra_pdfs_generated": (exp_summary or {}).get("new_supplemental_extra_pdfs_generated"),
            "total_synthetic_pdfs": (exp_summary or {}).get("total_synthetic_pdfs"),
            "scenario_count": exp_scenario_count,
            "splits": exp_splits_rows,
            "render_modes": exp_render_modes,
            "scenario_counts": exp_scenario_counts,
            "expected_outcomes": (exp_summary or {}).get("expected_outcome_counts_combined_2500") or {},
            "source_file": "data/synthetic/expanded/manifests/expanded_dataset_summary.json",
        },
        "expanded_evaluation": {
            "available": isinstance(exp_eval, dict),
            "generated_at_utc": (exp_eval or {}).get("generated_at_utc"),
            "duration_sec": (exp_eval or {}).get("duration_sec"),
            "source_file": "data/synthetic/expanded/reports/executor_evaluation.json",
            "overall": exp_overall,
            "existing_250": exp_existing_250,
            "cohorts": exp_cohorts,
            "splits": exp_eval_splits,
            "weak_scenarios": weak_scenarios,
            "replanning_summary": replan_summary,
        },
        "groq_validation_299": groq_299_summary,
        "ocr_comparison": ocr_rows,
        "phase3_comparison": phase3_rows,
        "reference_datasets": ref_datasets,
        "source_timestamps": {
            "phase3_comparison_utc": (p3_comp or {}).get("generated_utc"),
            "phase3_track_c_utc": (p3_track_c or {}).get("generated_utc"),
        },
    }


def list_available_synthetic_claims(repo_root: Path | None = None) -> list[dict[str, Any]]:
    """Discover available synthetic claim IDs safely without exposing host paths."""
    root = (repo_root or REPO_ROOT).resolve()
    items: list[dict[str, Any]] = []
    featured_index = {cid: idx for idx, cid in enumerate(FEATURED_DEMO_CLAIMS)}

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
                "featured": True,
                "featured_rank": 0,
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
                    "featured": cid in featured_index,
                    "featured_rank": featured_index.get(cid, 999),
                }
            )
    return items


def check_local_orchestrator_readiness() -> dict[str, Any]:
    """Read-only preflight check before permitting local Ollama orchestrated mode."""
    ollama = OllamaClient(config=OllamaConfig())
    avail = ollama.check_availability()
    mem_ok = True
    mem_breaches: list[str] = []
    mem_telemetry: dict[str, Any] = {}
    if platform.system() == "Darwin":
        mem_res = evaluate_local_ollama_memory(is_preload=True)
        mem_ok = mem_res.ok
        mem_breaches = list(mem_res.breaches)
        mem_telemetry = dict(mem_res.telemetry)
    ready = bool(avail.get("reachable")) and bool(avail.get("model_present")) and mem_ok
    reasons: list[str] = []
    if not avail.get("reachable"):
        reasons.append(f"Local Ollama unreachable: {avail.get('error', 'connection failed')}")
    elif not avail.get("model_present"):
        reasons.append(f"Required local model '{avail.get('configured_model', 'qwen3:8b')}' not loaded/pulled in Ollama")
    reasons.extend(mem_breaches)
    return {
        "ready": ready,
        "reachable": bool(avail.get("reachable")),
        "model_present": bool(avail.get("model_present")),
        "configured_model": avail.get("configured_model", "qwen3:8b"),
        "memory_ok": mem_ok,
        "memory_breaches": mem_breaches,
        "memory_telemetry": mem_telemetry,
        "reasons": reasons,
    }


def run_synthetic_claim_pipeline(
    claim_id: str,
    *,
    repo_root: Path | None = None,
    ocr_backend: str = "tesseract",
    execution_mode: str = "deterministic",
    groq_model: str = DEFAULT_GROQ_MODEL,
    groq_service: GroqExtractionService | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Run the existing Suraksha orchestrator on one synthetic claim package safely.

    Always preserves ``PENDING_HUMAN_DECISION`` / ``final_decision=None``, authorizes cloud
    Groq inference strictly for verified synthetic claims in ``groq`` / ``hybrid`` modes,
    and scrubs host paths, secrets, credential aliases, and org IDs before returning.
    """
    if execution_mode not in EXECUTION_MODES:
        return {
            "ok": False,
            "claim_id": str(claim_id),
            "error": f"Unsupported execution_mode '{execution_mode}'. Choose one of {sorted(EXECUTION_MODES)}.",
        }

    root = (repo_root or REPO_ROOT).resolve()
    try:
        cid = validate_claim_id(claim_id)
        docs_dir, gt_path = resolve_synthetic_claim_paths(cid, repo_root=root)
    except (DemoInputError, FileNotFoundError) as exc:
        return {
            "ok": False,
            "claim_id": str(claim_id),
            "error": _sanitize_text(str(exc), repo_root=root),
        }

    mode_map = {
        "deterministic": "deterministic_baseline",
        "sequential": "deterministic_baseline",
        "groq": "groq",
        "hybrid": "hybrid",
        "orchestrated_local": "qwen_planner_deterministic_executors",
    }
    backend_mode = mode_map[execution_mode]
    if execution_mode == "orchestrated_local":
        readiness = check_local_orchestrator_readiness()
        if not readiness["ready"]:
            return {
                "ok": False,
                "claim_id": cid,
                "error": "Local orchestrated mode unavailable: " + "; ".join(readiness["reasons"]),
            }

    privacy_ctx = (
        PrivacyRequestContext.synthetic_test_request(
            cloud_authorized=True,
            reason=f"synthetic_dashboard_{execution_mode}_{cid}",
        )
        if execution_mode in ("groq", "hybrid")
        else PrivacyRequestContext.sensitive_local_only()
    )

    captured_events: list[dict[str, Any]] = []

    def _on_progress(event: dict[str, Any]) -> None:
        safe_evt = _scrub_host_paths(dict(event), repo_root=root)
        safe_evt["seq"] = len(captured_events) + 1
        captured_events.append(safe_evt)
        if progress_callback is not None:
            progress_callback(safe_evt)

    try:
        orch = AgentOrchestrator(
            mode=backend_mode,
            ocr_backend=ocr_backend,
            privacy_context=privacy_ctx,
            audit_log_path=None,
            groq_model=groq_model,
            groq_service=groq_service,
        )
        res = orch.process_claim(cid, docs_dir, progress_callback=_on_progress)
    except Exception as exc:
        return {
            "ok": False,
            "claim_id": cid,
            "error": _sanitize_text(f"Claim execution failed ({type(exc).__name__}): {exc}", repo_root=root),
        }

    sanitized = _scrub_host_paths(copy.deepcopy(res), repo_root=root)
    sanitized["ok"] = True
    sanitized["execution_mode"] = execution_mode
    sanitized["execution_mode_label"] = EXECUTION_MODES[execution_mode]
    sanitized["progress_events"] = captured_events
    sanitized["workflow_status"] = WORKFLOW_PENDING_HUMAN_DECISION
    sanitized["final_decision"] = None
    sanitized["approved_payout"] = None
    sanitized["requires_human_review"] = True

    if gt_path and gt_path.exists():
        gt, _ = load_json_safe(gt_path)
        sanitized["ground_truth_reference"] = _scrub_host_paths(
            {
                "scenario": (gt or {}).get("scenario"),
                "expected_outcome": ((gt or {}).get("ground_truth_outcome") or {}).get("expected_outcome"),
                "expected_payout": ((gt or {}).get("financial_reconciliation") or {}).get("expected_payout"),
                "expected_eligible_amount": ((gt or {}).get("financial_reconciliation") or {}).get(
                    "expected_eligible_amount"
                ),
                "expected_deductions": ((gt or {}).get("financial_reconciliation") or {}).get("expected_deductions"),
            },
            repo_root=root,
        )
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
    timing_key_by_task = {tid: tkey for tid, _, _, tkey in _STAGE_DISPLAY}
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
        tkey = timing_key_by_task.get(tid, "")
        has_per_task_timings = assessment.get("mode") not in ("deterministic_baseline", "deterministic")
        recorded_ms = timings.get(tkey) if (has_per_task_timings and tkey in timings) else None
        rows.append(
            {
                "execution_order": idx,
                "task_id": tid,
                "executor": executor_name,
                "depends_on": ", ".join(deps) if deps else "ROOT (none)",
                "status": status,
                "task_duration_ms": recorded_ms,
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
        "execution_mode": assessment.get("execution_mode", "sequential"),
        "execution_mode_label": assessment.get("execution_mode_label") or EXECUTION_MODES.get(
            assessment.get("execution_mode", "sequential"),
            str(assessment.get("mode") or "deterministic_baseline"),
        ),
        "planner_valid": assessment.get("planner_valid", True),
        "executors_overview": list(EXECUTOR_DESCRIPTIONS),
        "rows": rows,
        "replan_events": list(assessment.get("replan_events") or []),
        "replan_count": int(assessment.get("replan_count") or 0),
        "audit_events": list(assessment.get("audit_events") or []),
        "progress_events": list(assessment.get("progress_events") or []),
        "escalation_events": escalation_events,
        "total_pipeline_ms": timings.get("total_pipeline_ms"),
        "errors": step_errors,
    }


def _describe_icd10(code: str) -> dict[str, Any]:
    tmpl = TEMPLATE_BY_ICD10.get(code)
    if tmpl is not None:
        return {
            "code": code,
            "catalog_valid": True,
            "description": tmpl.diagnosis_name,
            "pre_existing_flag": tmpl.pre_existing_flag,
        }
    return {
        "code": code,
        "catalog_valid": code in VALID_ICD10_CODES,
        "description": _EXTRA_ICD10_LABELS.get(code, "Unrecognized / Out-of-Catalog Code"),
        "pre_existing_flag": False,
    }


def _describe_procedure(code: str) -> dict[str, Any]:
    tmpl = TEMPLATE_BY_PROC.get(code)
    if tmpl is not None:
        return {
            "code": code,
            "catalog_valid": True,
            "description": tmpl.procedure_name,
        }
    return {
        "code": code,
        "catalog_valid": code in VALID_PROCEDURE_CODES,
        "description": "Unrecognized / Out-of-Catalog Procedure",
    }


def _build_stage_summary(
    tid: str,
    stage_label: str,
    executor_name: str,
    deps: list[str],
    status: str,
    reason: str | None,
    timing_ms: float | None,
    assessment: dict[str, Any],
    task_outputs: dict[str, Any],
) -> dict[str, Any]:
    t1 = task_outputs.get("TASK-001") or {}
    t2 = task_outputs.get("TASK-002") or {}
    t3 = task_outputs.get("TASK-003") or {}
    t4 = task_outputs.get("TASK-004") or {}
    t5 = task_outputs.get("TASK-005") or {}
    ing = t1.get("ingestion") or {}

    findings: list[str] = []
    evidence: dict[str, Any] = {}
    headline = status

    if tid == "TASK-001":
        doc_count = len(ing.get("documents") or [])
        miss_docs = list(assessment.get("missing_documents") or [])
        dup_docs = list(assessment.get("duplicate_documents") or [])
        cons_iss = list(assessment.get("consistency_issues") or [])
        gx = assessment.get("groq_extraction") or (t1.get("groq_extraction") or {})
        gx_telem = gx.get("telemetry") or {}
        if status == "success":
            mean_conf = assessment.get("mean_ocr_confidence")
            if gx.get("fallback_used"):
                headline = f"{doc_count} docs extracted (Hybrid Fallback -> Det. OCR)"
                findings.append(f"Fallback activated: {gx.get('fallback_reason')}")
            elif gx.get("api_called"):
                headline = f"{doc_count} docs extracted via Groq ({gx.get('model')})"
                findings.append(
                    f"Groq API succeeded ({gx_telem.get('latency_ms')} ms, {gx_telem.get('total_tokens')} tokens); deterministic checks passed"
                )
            else:
                headline = f"{doc_count} docs extracted (OCR conf {mean_conf:.3f})" if mean_conf is not None else f"{doc_count} docs extracted"
            findings.append(f"Documents ingested: {doc_count}; missing mandatory: {miss_docs or 'none'}")
            findings.append(f"Duplicates: {dup_docs or 'none'}; cross-doc issues: {len(cons_iss)}")
        else:
            headline = str(reason or "extraction_failed")
            findings.append(str(t1.get("error") or reason or "Document extraction failed"))
            if miss_docs:
                findings.append(f"Missing documents: {', '.join(miss_docs)}")
        evidence = {
            "document_count": doc_count,
            "missing_documents": miss_docs,
            "duplicate_documents": dup_docs,
            "consistency_issues": cons_iss,
            "missing_fields": t1.get("missing_fields") or [],
            **({"groq_telemetry": gx_telem, "fallback_used": gx.get("fallback_used")} if gx else {}),
        }
    elif tid == "TASK-002":
        if status.startswith("skipped"):
            headline = f"Skipped ({reason or 'upstream hold'})"
            findings.append(headline)
        else:
            valid = bool(t2.get("valid"))
            headline = f"Valid={valid} ({t2.get('policy_status') or 'unknown'})"
            findings.append(
                f"Policy {t2.get('policy_id') or 'N/A'} | SI INR {float(t2.get('sum_insured') or 0):,.2f} | "
                f"Room Limit INR {float(t2.get('room_rent_limit') or 0):,.2f}/day | Co-pay {float(t2.get('co_payment_pct') or 0):.0f}%"
            )
            for r in (t2.get("reasons") or []):
                findings.append(str(r))
            evidence = dict(t2)
    elif tid == "TASK-003":
        if status.startswith("skipped"):
            headline = f"Skipped ({reason or 'upstream hold'})"
            findings.append(headline)
        else:
            valid = bool(t3.get("valid"))
            headline = f"Valid={valid} (unrecognized={len(t3.get('unrecognized_codes') or [])})"
            cdata = t1.get("data") or {}
            findings.append(f"Diagnosis codes: {cdata.get('diagnosis_codes') or []}")
            findings.append(f"Procedure codes: {cdata.get('procedure_codes') or []}")
            if t3.get("reasons"):
                findings.extend(str(r) for r in t3["reasons"])
            evidence = dict(t3)
    elif tid == "TASK-004":
        if status.startswith("skipped"):
            headline = f"Skipped ({reason or 'upstream hold'})"
            findings.append(headline)
        else:
            lvl = str(t4.get("fraud_risk_level") or "low").upper()
            score = t4.get("risk_score")
            headline = f"Risk {lvl} ({score}) | confirmed_fraud=False"
            inds = t4.get("indicators") or []
            findings.append(f"Indicators triggered: {inds if inds else 'None'} (non-conclusive only)")
            findings.append("confirmed_fraud is permanently locked to False pending human review")
            evidence = dict(t4)
    elif tid == "TASK-005":
        if status.startswith("skipped"):
            headline = f"Held / Skipped ({reason or 'upstream hold'})"
            findings.append(headline)
            findings.append(f"Recommended action: {assessment.get('recommended_action')} | Provisional: INR 0.00")
        else:
            prov = float(t5.get("provisional_payout") if t5.get("provisional_payout") is not None else (assessment.get("provisional_payout") or 0.0))
            headline = f"Provisional INR {prov:,.2f} ({t5.get('recommended_action')})"
            findings.extend(str(x) for x in (t5.get("deduction_explanations") or []))
            if t5.get("validation_failures"):
                findings.extend(f"Hold: {vf}" for vf in t5["validation_failures"])
            findings.append("TASK-005.expected_payout held at INR 0.00 under PENDING_HUMAN_DECISION")
            evidence = {k: v for k, v in t5.items() if k != "supporting_evidence"}

    return {
        "task_id": tid,
        "stage_label": stage_label,
        "executor": executor_name,
        "depends_on": deps,
        "depends_on_label": ", ".join(deps) if deps else "ROOT (none)",
        "status": status,
        "failure_or_skip_reason": reason,
        "timing_ms": timing_ms,
        "timing_label": f"{float(timing_ms):.2f} ms" if timing_ms is not None else "Not recorded per-task",
        "headline": headline,
        "findings": findings,
        "evidence": evidence,
    }


def _neg_if_pos(val: Any) -> float:
    num = float(val or 0.0)
    return -num if num > 0 else 0.0


def _build_financial_waterfall(assessment: dict[str, Any], task_outputs: dict[str, Any]) -> dict[str, Any]:
    t1 = task_outputs.get("TASK-001") or {}
    t2 = task_outputs.get("TASK-002") or {}
    t5 = task_outputs.get("TASK-005") or {}
    cdata = t1.get("data") or {}

    stay_days = cdata.get("stay_days")
    room_per_day = cdata.get("room_rent_per_day")
    room_total = t5.get("room_rent_total")
    if room_total is None and stay_days is not None and room_per_day is not None:
        room_total = round(float(stay_days) * float(room_per_day), 2)

    doc_nurs = cdata.get("doctor_nursing")
    meds = cdata.get("medicines")
    cons = cdata.get("consumables")
    reconciled_gross = t5.get("reconciled_line_items_total")
    if reconciled_gross is None and all(v is not None for v in (room_total, doc_nurs, meds, cons)):
        reconciled_gross = round(float(room_total) + float(doc_nurs) + float(meds) + float(cons), 2)

    items: list[dict[str, Any]] = []
    if t5:
        copay_pct = float(t2.get("co_payment_pct") or (cdata.get("policy_record") or {}).get("co_payment_pct") or 0.0)
        items = [
            {"step": "Room Rent Total", "kind": "charge", "amount_inr": room_total, "note": f"{stay_days} day(s) @ INR {float(room_per_day or 0):,.2f}/day"},
            {"step": "Doctor & Nursing Charges", "kind": "charge", "amount_inr": doc_nurs, "note": "Component from hospital bill"},
            {"step": "Medicines & Pharmacy", "kind": "charge", "amount_inr": meds, "note": "Component from hospital bill"},
            {"step": "Medical Consumables", "kind": "charge", "amount_inr": cons, "note": f"Consumables covered: {t2.get('consumables_covered')}"},
            {"step": "Reconciled Gross Claim Total", "kind": "subtotal", "amount_inr": reconciled_gross, "note": f"Printed bill total: {cdata.get('printed_bill_total')}"},
            {"step": "(-) Room Rent Excess Deduction", "kind": "deduction", "amount_inr": _neg_if_pos(t5.get("room_rent_excess_deduction")), "note": f"Room cap INR {float(t2.get('room_rent_limit') or 0):,.2f}/day"},
            {"step": "(-) Proportionate Associate Cut", "kind": "deduction", "amount_inr": _neg_if_pos(t5.get("proportionate_deduction")), "note": "Applied proportionally on doctor/nursing"},
            {"step": "(-) Non-Payable Consumables", "kind": "deduction", "amount_inr": _neg_if_pos(t5.get("excluded_consumables_deduction")), "note": "Excluded non-medical items"},
            {"step": "(-) ICU Sub-Limit Excess", "kind": "deduction", "amount_inr": _neg_if_pos(t5.get("icu_excess_deduction")), "note": f"ICU limit: {t2.get('icu_limit_per_day')}"},
            {"step": "(-) Other Policy Exclusions", "kind": "deduction", "amount_inr": _neg_if_pos(t5.get("other_exclusions_deduction")), "note": ""},
            {"step": "(-) Annual Deductible", "kind": "deduction", "amount_inr": _neg_if_pos(t5.get("deductible_deduction")), "note": f"Policy deductible INR {float(t2.get('deductible') or 0):,.2f}"},
            {"step": "(-) Disease Sub-Limit Cut", "kind": "deduction", "amount_inr": _neg_if_pos(t5.get("disease_sublimit_deduction")), "note": f"Sub-limit: {t2.get('disease_sublimit')}"},
            {"step": "(-) Sum Insured Cap Cut", "kind": "deduction", "amount_inr": _neg_if_pos(t5.get("sum_insured_cap_deduction")), "note": f"Sum Insured INR {float(t2.get('sum_insured') or 0):,.2f}"},
            {"step": "Eligible Amount Before Co-Pay", "kind": "subtotal", "amount_inr": t5.get("expected_eligible_amount"), "note": "Admissible amount post limits/caps"},
            {"step": f"(-) Co-Payment ({copay_pct:.0f}%)", "kind": "deduction", "amount_inr": _neg_if_pos(t5.get("co_payment_deduction")), "note": f"{copay_pct:.0f}% policy co-pay"},
            {"step": "Net Calculated Payable", "kind": "subtotal", "amount_inr": t5.get("net_calculated_payout"), "note": "Before validation holds"},
            {"step": "Provisional Payout (For Human Review)", "kind": "final", "amount_inr": assessment.get("provisional_payout"), "note": str(assessment.get("recommended_action") or "")},
            {"step": "TASK-005 Authorized Payout (Pre-Signoff Hold)", "kind": "hold", "amount_inr": t5.get("expected_payout", 0.0), "note": "Held at 0.00 until authorized officer decision"},
        ]

    return {
        "calculated": bool(t5),
        "line_items": items,
        "reconciled_gross_inr": reconciled_gross,
        "eligible_amount_inr": t5.get("expected_eligible_amount"),
        "total_deductions_inr": t5.get("expected_deductions"),
        "net_calculated_payout_inr": t5.get("net_calculated_payout"),
        "provisional_payout_inr": assessment.get("provisional_payout"),
        "pre_signoff_expected_payout_inr": t5.get("expected_payout", 0.0) if t5 else 0.0,
        "deduction_explanations": list(assessment.get("deduction_explanations") or []),
        "validation_failures": list(assessment.get("validation_failures") or []),
        "issue_categories": list(assessment.get("issue_categories") or []),
        "human_review_reasons": list(assessment.get("human_review_reasons") or []),
        "supporting_evidence": dict(assessment.get("supporting_evidence") or {}),
    }


def build_claim_monitor_view(assessment: dict[str, Any] | None) -> dict[str, Any]:
    """Build a complete, sanitized presenter view for one executed synthetic claim."""
    if not assessment or not assessment.get("ok"):
        return {
            "available": False,
            "error": assessment.get("error") if assessment else "No claim execution result available.",
        }

    trace_view = build_execution_trace_view(assessment)
    task_outputs = assessment.get("task_outputs") or {}
    plan_tasks = ((assessment.get("plan") or {}).get("tasks")) or []
    plan_by_id = {str(t.get("task_id")): t for t in plan_tasks}
    trace_by_id = {str(t.get("task_id")): t for t in (assessment.get("trace") or []) if t.get("task_id")}
    timings = assessment.get("agent_timings_ms") or {}
    is_seq = assessment.get("mode") in ("deterministic_baseline", "deterministic")

    pipeline_stages: list[dict[str, Any]] = []
    for step_num, (tid, exec_name, label, timing_key) in enumerate(_STAGE_DISPLAY, start=1):
        ptask = plan_by_id.get(tid) or {}
        tr = trace_by_id.get(tid) or {}
        deps = list(ptask.get("depends_on") or [])
        status = str(tr.get("status") or ("skipped" if assessment.get("missing_documents") and tid != "TASK-001" else "not_recorded"))
        reason = tr.get("failure_reason") or tr.get("reason")
        timing_ms = None if is_seq else timings.get(timing_key)
        stage_info = _build_stage_summary(
            tid=tid,
            stage_label=label,
            executor_name=str(getattr(ptask.get("executor"), "value", ptask.get("executor")) or exec_name),
            deps=deps,
            status=status,
            reason=reason,
            timing_ms=timing_ms,
            assessment=assessment,
            task_outputs=task_outputs,
        )
        stage_info["step_number"] = step_num
        pipeline_stages.append(stage_info)

    t1 = task_outputs.get("TASK-001") or {}
    ing = t1.get("ingestion") or {}
    cdata = t1.get("data") or {}
    raw_docs = list(ing.get("documents") or [])
    docs_table = [
        {
            "filename": d.get("filename"),
            "classified_type": d.get("classified_type"),
            "classification_confidence": d.get("classification_confidence"),
            "detected_mode": d.get("detected_mode"),
            "extraction_method": d.get("extraction_method"),
            "ocr_backend": d.get("ocr_backend"),
            "ocr_confidence": d.get("ocr_confidence"),
            "ocr_confidence_available": d.get("ocr_confidence_available", True),
            "ocr_latency_ms": d.get("ocr_latency_ms"),
            "deskew_angle_deg": d.get("deskew_angle_deg"),
            "fallback_used": bool(d.get("fallback_used", False)),
            "ocr_error": d.get("ocr_error"),
        }
        for d in raw_docs
    ]

    t2 = task_outputs.get("TASK-002") or {}
    pol_rec = cdata.get("policy_record") or {}
    policy_verification = {
        "executed": bool(t2),
        "status": t2.get("status") or ("skipped" if not t2 else "unknown"),
        "valid": t2.get("valid"),
        "policy_id": t2.get("policy_id") or pol_rec.get("policy_id") or cdata.get("policy_id"),
        "policy_status": t2.get("policy_status") or pol_rec.get("policy_status"),
        "sum_insured": t2.get("sum_insured") if t2 else pol_rec.get("sum_insured"),
        "prior_utilized_sum_insured": t2.get("prior_utilized_sum_insured", 0.0) if t2 else None,
        "room_rent_limit": t2.get("room_rent_limit") if t2 else pol_rec.get("room_rent_limit"),
        "icu_limit_per_day": t2.get("icu_limit_per_day") if t2 else pol_rec.get("icu_limit_per_day"),
        "icu_excess_deduction": t2.get("icu_excess_deduction") if t2 else None,
        "disease_sublimit": t2.get("disease_sublimit") if t2 else pol_rec.get("disease_sublimit"),
        "deductible": t2.get("deductible") if t2 else pol_rec.get("deductible"),
        "co_payment_pct": t2.get("co_payment_pct") if t2 else pol_rec.get("co_payment_pct"),
        "consumables_covered": t2.get("consumables_covered") if t2 else pol_rec.get("consumables_covered"),
        "exclusions": list(t2.get("exclusions") or pol_rec.get("exclusions") or []),
        "ped_review_required": bool(t2.get("ped_review_required", False)),
        "waiting_period_violated": bool(t2.get("waiting_period_violated", False)),
        "non_covered_exclusion": bool(t2.get("non_covered_exclusion", False)),
        "issue_categories": list(t2.get("issue_categories") or []),
        "reasons": list(t2.get("reasons") or []),
    }

    t3 = task_outputs.get("TASK-003") or {}
    diag_codes = [_describe_icd10(str(c)) for c in (cdata.get("diagnosis_codes") or [])]
    proc_codes = [_describe_procedure(str(c)) for c in (cdata.get("procedure_codes") or [])]
    medical_validation = {
        "executed": bool(t3),
        "status": t3.get("status") or ("skipped" if not t3 else "unknown"),
        "valid": t3.get("valid"),
        "diagnosis_codes": diag_codes,
        "procedure_codes": proc_codes,
        "unrecognized_codes": list(t3.get("unrecognized_codes") or []),
        "inconsistent_diagnosis": bool(t3.get("inconsistent_diagnosis", False)),
        "requires_human_review": bool(t3.get("requires_human_review", False)),
        "issue_categories": list(t3.get("issue_categories") or []),
        "reasons": list(t3.get("reasons") or []),
    }

    t4 = task_outputs.get("TASK-004") or {}
    fraud_assessment = {
        "executed": bool(t4),
        "status": t4.get("status") or ("skipped" if not t4 else "unknown"),
        "risk_score": t4.get("risk_score"),
        "fraud_risk_level": t4.get("fraud_risk_level") or "not_scored",
        "indicators": list(t4.get("indicators") or []),
        "confirmed_fraud": False,
        "fraud_established": False,
        "requires_human_review": bool(t4.get("requires_human_review", False)),
        "issue_categories": list(t4.get("issue_categories") or []),
        "non_conclusive_notice": (
            "Automated fraud indicators are triage risk signals ONLY. "
            "confirmed_fraud and fraud_established remain False until investigated by an authorized human officer."
        ),
    }

    groq_raw = copy.deepcopy(assessment.get("groq_extraction") or (t1.get("groq_extraction") or {}))
    groq_telem = dict(groq_raw.get("telemetry") or {})
    groq_enabled = assessment.get("mode") in ("groq", "hybrid") or bool(groq_raw)
    groq_summary = scrub_sensitive_diagnostics(
        {
            "enabled_in_mode": groq_enabled,
            "provider": groq_raw.get("provider") or ("groq" if groq_enabled else None),
            "model": groq_raw.get("model") or groq_telem.get("model"),
            "api_called": bool(groq_raw.get("api_called", groq_telem.get("api_called", False))),
            "llm_stage_status": groq_raw.get("llm_stage_status") or ("not_used" if not groq_enabled else "unknown"),
            "fallback_used": bool(groq_raw.get("fallback_used", False)),
            "fallback_reason": groq_raw.get("fallback_reason"),
            "latency_ms": groq_telem.get("latency_ms"),
            "prompt_tokens": groq_telem.get("prompt_tokens"),
            "completion_tokens": groq_telem.get("completion_tokens"),
            "total_tokens": groq_telem.get("total_tokens"),
            "finish_reason": groq_telem.get("finish_reason"),
            "truncated": bool(groq_telem.get("truncated", False)),
            "retry_count": int(groq_telem.get("retry_count") or 0),
            "schema_valid": bool(groq_telem.get("schema_valid", False)),
            "outcome_certainty": groq_telem.get("outcome_certainty"),
            "error_category": groq_telem.get("error_category"),
            "error_message": groq_telem.get("error_message"),
            "stripped_schema_keywords": groq_telem.get("stripped_schema_keywords") or [],
            "classifications": groq_raw.get("classifications") or [],
            "advisory_inconsistencies": groq_raw.get("advisory_inconsistencies") or [],
            "advisory_uncertainties": groq_raw.get("advisory_uncertainties") or [],
            "hallucinations_detected": groq_raw.get("hallucinations_detected") or [],
        }
    )

    provenance_rows: list[dict[str, Any]] = []
    raw_prov = groq_raw.get("field_provenance") or []
    if raw_prov:
        for prow in raw_prov:
            fld = str(prow.get("field") or "")
            is_pat = fld == "patient_id"
            provenance_rows.append(
                {
                    "field": fld,
                    "ocr_value": "[SYNTHETIC_ID_REDACTED]" if is_pat and prow.get("ocr_value") is not None else prow.get("ocr_value"),
                    "groq_value": "[SYNTHETIC_ID_REDACTED]" if is_pat and prow.get("groq_value") is not None else prow.get("groq_value"),
                    "final_value": "[SYNTHETIC_ID_REDACTED]" if is_pat and prow.get("final_value") is not None else prow.get("final_value"),
                    "source": prow.get("source"),
                    "validation_status": prow.get("validation_status"),
                }
            )
    else:
        for fld, val in cdata.items():
            provenance_rows.append(
                {
                    "field": fld,
                    "ocr_value": "[SYNTHETIC_ID_REDACTED]" if fld == "patient_id" and val is not None else val,
                    "groq_value": None,
                    "final_value": "[SYNTHETIC_ID_REDACTED]" if fld == "patient_id" and val is not None else val,
                    "source": "deterministic_ocr",
                    "validation_status": "accepted_deterministic",
                }
            )

    return scrub_sensitive_diagnostics({
        "available": True,
        "claim_id": assessment.get("claim_id"),
        "mode": assessment.get("mode", "deterministic_baseline"),
        "execution_mode": trace_view.get("execution_mode", "deterministic"),
        "execution_mode_label": trace_view.get("execution_mode_label"),
        "ocr_backend": assessment.get("ocr_backend", "tesseract"),
        "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
        "final_decision": None,
        "approved_payout": None,
        "requires_human_review": True,
        "recommended_action": assessment.get("recommended_action"),
        "provisional_payout": assessment.get("provisional_payout"),
        "mean_ocr_confidence": assessment.get("mean_ocr_confidence"),
        "ocr_confidence_available": assessment.get("ocr_confidence_available", True),
        "total_pipeline_ms": trace_view.get("total_pipeline_ms"),
        "ground_truth_reference": assessment.get("ground_truth_reference"),
        "groq_summary": groq_summary,
        "field_provenance": provenance_rows,
        "planner": {
            "planner_valid": assessment.get("planner_valid", True),
            "tasks": trace_view["rows"],
            "synchronization_note": (
                "Planner DAG sets TASK-005.depends_on = ('TASK-002', 'TASK-003'); runtime execution "
                "completes TASK-004 before TASK-005 via Kahn FIFO deque (deterministic) or Stage-5 Future.result() barrier (parallel)."
            ),
            "replan_count": trace_view.get("replan_count", 0),
            "replan_events": trace_view.get("replan_events") or [],
        },
        "pipeline_stages": pipeline_stages,
        "documents_inventory": {
            "documents": docs_table,
            "document_count": len(docs_table),
            "missing_documents": list(assessment.get("missing_documents") or []),
            "duplicate_documents": list(assessment.get("duplicate_documents") or []),
            "consistency_issues": list(assessment.get("consistency_issues") or []),
            "ocr_telemetry": dict(ing.get("ocr_telemetry") or {}),
            "extracted_claim_summary": {
                "hospital_name": cdata.get("hospital_name"),
                "patient_id_redacted": "[SYNTHETIC_ID_REDACTED]" if cdata.get("patient_id") else None,
                "policy_id": cdata.get("policy_id"),
                "admission_date": cdata.get("admission_date"),
                "discharge_date": cdata.get("discharge_date"),
                "stay_days": cdata.get("stay_days"),
                "room_rent_per_day": cdata.get("room_rent_per_day"),
                "doctor_nursing": cdata.get("doctor_nursing"),
                "medicines": cdata.get("medicines"),
                "consumables": cdata.get("consumables"),
                "printed_bill_total": cdata.get("printed_bill_total"),
                "line_items_sum": cdata.get("line_items_sum"),
                "line_items_count": cdata.get("line_items_count"),
                "icu_days": cdata.get("icu_days"),
                "icu_charge_per_day": cdata.get("icu_charge_per_day"),
                "unreadable_amounts": bool(cdata.get("unreadable_amounts", False)),
            },
        },
        "policy_verification": policy_verification,
        "medical_validation": medical_validation,
        "fraud_assessment": fraud_assessment,
        "financial_breakdown": _build_financial_waterfall(assessment, task_outputs),
        "progress_events": list(assessment.get("progress_events") or []),
        "audit_events": list(assessment.get("audit_events") or []),
    })


def _status_palette(status: str) -> tuple[str, str, str]:
    """Return (fill, stroke, text_color) for a task status."""
    st = status.lower()
    if st == "success":
        return "#ECFDF5", "#059669", "#065F46"
    if "skip" in st:
        return "#FFFBEB", "#D97706", "#92400E"
    if "fail" in st:
        return "#FEF2F2", "#DC2626", "#991B1B"
    return "#F8FAFC", "#64748B", "#334155"


def build_dag_svg(monitor_view: dict[str, Any]) -> str:
    """Render a self-contained inline SVG depicting the Planner 5-task DAG and live task states."""
    if not monitor_view.get("available"):
        return ""
    stages = {s["task_id"]: s for s in (monitor_view.get("pipeline_stages") or [])}
    planner_ok = bool((monitor_view.get("planner") or {}).get("planner_valid", True))
    claim_id = html.escape(str(monitor_view.get("claim_id") or ""))

    coords = {
        "TASK-001": (30, 125, 225, 92, "Document Extraction"),
        "TASK-002": (335, 22, 235, 86, "Policy Check"),
        "TASK-003": (335, 128, 235, 86, "Medical-Code Check"),
        "TASK-004": (335, 234, 235, 86, "Fraud Assessment"),
        "TASK-005": (650, 125, 250, 92, "Payout Calculation"),
    }

    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 930 355" width="930" height="355" role="img" aria-label="Suraksha Planner 5-Task DAG">',
        '<defs>',
        '<marker id="arr-solid" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#0F766E"/></marker>',
        '<marker id="arr-dash" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 1 L 10 5 L 0 9 z" fill="#64748B"/></marker>',
        '</defs>',
        '<rect x="1" y="1" width="928" height="353" rx="12" fill="#FFFFFF" stroke="#CBD5E1" stroke-width="1.2"/>',
        f'<text x="24" y="28" font-family="Arial, sans-serif" font-size="14" font-weight="700" fill="#0F172A">Planner 5-Task DAG — {claim_id} (Kahn Acyclic Check: {"PASSED" if planner_ok else "FAILED"})</text>',
        '<text x="24" y="338" font-family="Arial, sans-serif" font-size="11" fill="#475569">Solid arrows = explicit depends_on in ExecutionPlan; dashed arrow = runtime FIFO / Stage-5 synchronization ensuring Fraud runs before Payout.</text>',
        # Solid dependency edges
        '<path d="M 255 158 C 295 158, 295 65, 332 65" fill="none" stroke="#0F766E" stroke-width="2.2" marker-end="url(#arr-solid)"/>',
        '<path d="M 255 171 L 332 171" fill="none" stroke="#0F766E" stroke-width="2.2" marker-end="url(#arr-solid)"/>',
        '<path d="M 255 184 C 295 184, 295 277, 332 277" fill="none" stroke="#0F766E" stroke-width="2.2" marker-end="url(#arr-solid)"/>',
        '<path d="M 570 65 C 610 65, 610 156, 646 156" fill="none" stroke="#0F766E" stroke-width="2.2" marker-end="url(#arr-solid)"/>',
        '<path d="M 570 171 L 646 171" fill="none" stroke="#0F766E" stroke-width="2.2" marker-end="url(#arr-solid)"/>',
        # Dashed runtime ordering edge from TASK-004 to TASK-005
        '<path d="M 570 277 C 610 277, 610 186, 646 186" fill="none" stroke="#64748B" stroke-width="1.8" stroke-dasharray="5 4" marker-end="url(#arr-dash)"/>',
    ]

    for tid, (x, y, w, h, title) in coords.items():
        st = stages.get(tid) or {}
        status = str(st.get("status") or "not_recorded")
        fill, stroke, tcol = _status_palette(status)
        deps_lbl = html.escape(str(st.get("depends_on_label") or "ROOT"))
        hl = html.escape(str(st.get("headline") or status)[:34])
        status_esc = html.escape(status.upper())
        parts.extend(
            [
                f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{stroke}" stroke-width="2"/>',
                f'<text x="{x + 12}" y="{y + 22}" font-family="Arial, sans-serif" font-size="12.5" font-weight="700" fill="{tcol}">{tid}: {html.escape(title)}</text>',
                f'<text x="{x + 12}" y="{y + 42}" font-family="Arial, sans-serif" font-size="11" fill="#334155">deps: {deps_lbl}</text>',
                f'<text x="{x + 12}" y="{y + 60}" font-family="Arial, sans-serif" font-size="11" font-weight="700" fill="{tcol}">Status: {status_esc}</text>',
                f'<text x="{x + 12}" y="{y + 77}" font-family="Arial, sans-serif" font-size="10.5" fill="#475569">{hl}</text>',
            ]
        )
    parts.append("</svg>")
    return "".join(parts)


def build_claim_timeline_svg(monitor_view: dict[str, Any]) -> str:
    """Render an uncrowded end-to-end 7-step visual pipeline timeline SVG."""
    if not monitor_view.get("available"):
        return ""
    stages = {s["task_id"]: s for s in (monitor_view.get("pipeline_stages") or [])}
    prov = monitor_view.get("provisional_payout")
    prov_lbl = f"INR {float(prov):,.0f}" if prov is not None else "N/A"
    wf = html.escape(str(monitor_view.get("workflow_status") or WORKFLOW_PENDING_HUMAN_DECISION))

    groq_sum = monitor_view.get("groq_summary") or {}
    t1_sub = "Doc Extract"
    if groq_sum.get("enabled_in_mode"):
        t1_sub = "Doc (Fallback)" if groq_sum.get("fallback_used") else "Doc (Groq LLM)"

    nodes: list[tuple[str, str, str]] = [
        ("Planner", "5-Task DAG", "success" if (monitor_view.get("planner") or {}).get("planner_valid") else "failed"),
        ("TASK-001", t1_sub, str((stages.get("TASK-001") or {}).get("status") or "pending")),
        ("TASK-002", "Policy Check", str((stages.get("TASK-002") or {}).get("status") or "pending")),
        ("TASK-003", "Medical Check", str((stages.get("TASK-003") or {}).get("status") or "pending")),
        ("TASK-004", "Fraud Risk", str((stages.get("TASK-004") or {}).get("status") or "pending")),
        ("TASK-005", f"Payout ({prov_lbl})", str((stages.get("TASK-005") or {}).get("status") or "pending")),
        ("Human Gate", "OFFICER REVIEW", "skipped"),
    ]

    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 980 120" width="980" height="120" role="img" aria-label="Claim Processing Timeline">',
        '<defs><marker id="tl-arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M 0 1 L 10 5 L 0 9 z" fill="#475569"/></marker></defs>',
        '<rect x="1" y="1" width="978" height="118" rx="10" fill="#F8FAFC" stroke="#CBD5E1" stroke-width="1"/>',
    ]
    box_w, gap, start_x, y = 118, 18, 22, 22
    for idx, (top_txt, sub_txt, st) in enumerate(nodes):
        x = start_x + idx * (box_w + gap)
        fill, stroke, tcol = _status_palette(st)
        st_badge = "HOLD / REVIEW" if top_txt == "Human Gate" else st.upper()[:14]
        parts.extend(
            [
                f'<rect x="{x}" y="{y}" width="{box_w}" height="74" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>',
                f'<text x="{x + box_w / 2}" y="{y + 21}" text-anchor="middle" font-family="Arial, sans-serif" font-size="11.5" font-weight="700" fill="{tcol}">{html.escape(top_txt)}</text>',
                f'<text x="{x + box_w / 2}" y="{y + 39}" text-anchor="middle" font-family="Arial, sans-serif" font-size="10.5" fill="#1E293B">{html.escape(sub_txt)}</text>',
                f'<text x="{x + box_w / 2}" y="{y + 59}" text-anchor="middle" font-family="Arial, sans-serif" font-size="9.5" font-weight="700" fill="{tcol}">{html.escape(st_badge)}</text>',
            ]
        )
        if idx < len(nodes) - 1:
            x1 = x + box_w
            x2 = x1 + gap - 2
            parts.append(
                f'<line x1="{x1}" y1="{y + 37}" x2="{x2}" y2="{y + 37}" stroke="#475569" stroke-width="1.8" marker-end="url(#tl-arr)"/>'
            )
    parts.append(
        f'<text x="490" y="111" text-anchor="middle" font-family="Arial, sans-serif" font-size="10" fill="#475569">Mandatory Status: {wf} (No autonomous approval or rejection)</text>'
    )
    parts.append("</svg>")
    return "".join(parts)


def _pdf_inr(val: Any) -> str:
    if val is None:
        return "N/A"
    return f"INR {float(val):,.2f}"


def build_provisional_claim_report_pdf(assessment: dict[str, Any]) -> bytes:
    """Generate a cleanly formatted PROVISIONAL PDF claim assessment report without host paths."""
    view = build_claim_monitor_view(assessment)
    if not view.get("available"):
        raise ValueError(view.get("error") or "Cannot export PDF for incomplete claim assessment.")

    buf = io.BytesIO()
    cid = str(view["claim_id"])

    def _on_page(canvas, doc_obj):
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 8.5)
        canvas.setFillColor(colors.HexColor("#991B1B"))
        canvas.drawString(0.55 * inch, A4[1] - 0.35 * inch, "PROVISIONAL AUTOMATED ASSESSMENT — PENDING_HUMAN_DECISION")
        canvas.setFont("Helvetica", 8.0)
        canvas.setFillColor(colors.HexColor("#64748B"))
        canvas.drawRightString(A4[0] - 0.55 * inch, A4[1] - 0.35 * inch, f"Claim {cid} | Synthetic Demo Only")
        canvas.drawString(0.55 * inch, 0.35 * inch, "Non-binding automated assessment. Authorized human claims officer sign-off required.")
        canvas.drawRightString(A4[0] - 0.55 * inch, 0.35 * inch, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=0.55 * inch,
        rightMargin=0.55 * inch,
        topMargin=0.58 * inch,
        bottomMargin=0.55 * inch,
        title=f"Suraksha Provisional Assessment - {cid}",
        author="Suraksha Health Insurance Planner-Executor",
    )

    base = getSampleStyleSheet()
    st_title = ParagraphStyle("STitle", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=16, textColor=colors.HexColor("#0F172A"), spaceAfter=4)
    st_sub = ParagraphStyle("SSub", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=9.5, textColor=colors.HexColor("#0F766E"), spaceAfter=8)
    st_h2 = ParagraphStyle("SH2", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=11.5, textColor=colors.HexColor("#1D4ED8"), spaceBefore=10, spaceAfter=4, keepWithNext=True)
    st_body = ParagraphStyle("SBody", parent=base["Normal"], fontName="Helvetica", fontSize=8.8, leading=12.0, textColor=colors.HexColor("#1E293B"), spaceAfter=3)
    st_cell = ParagraphStyle("SCell", parent=base["Normal"], fontName="Helvetica", fontSize=8.0, leading=10.2, textColor=colors.HexColor("#1E293B"))
    st_hdr = ParagraphStyle("SHdr", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=8.0, leading=10.2, textColor=colors.white)

    def _tbl(data: list[list[Any]], widths: list[float], hdr_hex: str = "#0F172A") -> Table:
        rows_fmt = []
        for r_idx, row in enumerate(data):
            style = st_hdr if r_idx == 0 else st_cell
            rows_fmt.append(
                [Paragraph(html.escape(str(c if c is not None else "")).replace("\n", "<br/>"), style) for c in row]
            )
        t = Table(rows_fmt, colWidths=widths, repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(hdr_hex)),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                    ("GRID", (0, 0), (-1, -1), 0.45, colors.HexColor("#CBD5E1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        return t

    usable_w = A4[0] - 1.10 * inch
    gen_ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    story: list[Any] = [
        Paragraph(f"Suraksha Health Insurance — Provisional Claim Assessment ({html.escape(cid)})", st_title),
        Paragraph(
            f"SYNTHETIC CLAIM DEMONSTRATION | PENDING_HUMAN_DECISION ENFORCED | "
            f"{'LIVE GROQ STAGE-1 INFERENCE' if (view.get('groq_summary') or {}).get('api_called') else 'LOCAL EXECUTION (ZERO CLOUD CALLS)'}",
            st_sub,
        ),
    ]

    banner = Table(
        [
            [
                Paragraph(
                    "<b>PROVISIONAL NOTICE:</b> Automated executors NEVER approve or reject claims. "
                    f"Current workflow_status = <b>{html.escape(str(view['workflow_status']))}</b>, "
                    f"final_decision = <b>None</b>, TASK-005 pre-signoff authorized payout = <b>INR 0.00</b>.",
                    st_body,
                )
            ]
        ],
        colWidths=[usable_w],
    )
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FEF2F2")),
                ("BOX", (0, 0), (-1, -1), 1.0, colors.HexColor("#B91C1C")),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(banner)
    story.append(Spacer(1, 8))

    total_ms = view.get("total_pipeline_ms")
    total_ms_str = f"{float(total_ms):.2f} ms" if total_ms is not None else "Not recorded"
    mean_conf = view.get("mean_ocr_confidence")
    mean_conf_str = f"{float(mean_conf):.4f}" if mean_conf is not None else "N/A"
    summary_rows = [
        ["Assessment Field", "Verified Runtime Value", "Assessment Field", "Verified Runtime Value"],
        ["Claim ID", cid, "Workflow Status", view["workflow_status"]],
        ["Recommended Action", view.get("recommended_action") or "N/A", "Provisional Payout", _pdf_inr(view.get("provisional_payout"))],
        ["Execution Mode", view.get("execution_mode_label") or view.get("mode"), "Generated At", gen_ts],
        ["OCR Backend / Conf.", f"{view.get('ocr_backend')} ({mean_conf_str})", "Total Pipeline Time", total_ms_str],
        ["Final Human Decision", "PENDING (None)", "Authorized Payout", "None (Awaiting Sign-Off)"],
    ]
    story.append(_tbl(summary_rows, [usable_w * 0.21, usable_w * 0.29, usable_w * 0.21, usable_w * 0.29]))

    # 1. Planner DAG & Timeline
    story.append(Paragraph("1. Planner 5-Task DAG & Execution Timeline", st_h2))
    dag_rows = [["Step", "Task ID", "Executor", "Depends On", "Status", "Duration"]]
    for st_item in view["pipeline_stages"]:
        dag_rows.append(
            [
                st_item["step_number"],
                st_item["task_id"],
                st_item["executor"],
                st_item["depends_on_label"],
                st_item["status"],
                st_item["timing_label"],
            ]
        )
    story.append(_tbl(dag_rows, [usable_w * 0.08, usable_w * 0.14, usable_w * 0.22, usable_w * 0.20, usable_w * 0.16, usable_w * 0.20], "#0F766E"))

    # 2. Document Inventory & OCR
    story.append(Paragraph("2. Document Inventory & Extraction Telemetry (TASK-001)", st_h2))
    inv = view["documents_inventory"]
    doc_rows = [["Filename", "Classified Type", "Mode", "OCR / Method", "OCR Conf.", "OCR Time"]]
    for d in inv["documents"]:
        conf_v = f"{float(d['ocr_confidence']):.4f}" if d.get("ocr_confidence") is not None else "N/A"
        lat_v = f"{float(d['ocr_latency_ms']):.2f} ms" if d.get("ocr_latency_ms") is not None else "N/A"
        doc_rows.append(
            [
                d.get("filename"),
                d.get("classified_type"),
                d.get("detected_mode"),
                d.get("ocr_backend") or d.get("extraction_method"),
                conf_v,
                lat_v,
            ]
        )
    if len(doc_rows) == 1:
        doc_rows.append(["None", "No documents ingested", "-", "-", "-", "-"])
    story.append(_tbl(doc_rows, [usable_w * 0.26, usable_w * 0.18, usable_w * 0.13, usable_w * 0.17, usable_w * 0.12, usable_w * 0.14], "#1D4ED8"))
    story.append(
        Paragraph(
            f"Missing mandatory docs: {html.escape(str(inv['missing_documents'] or []))} | "
            f"Duplicate docs: {html.escape(str(inv['duplicate_documents'] or []))} | "
            f"Consistency issues: {len(inv['consistency_issues'])}",
            st_body,
        )
    )

    gs = view.get("groq_summary") or {}
    if gs.get("enabled_in_mode"):
        story.append(Paragraph("2b. Groq LLM Extraction & Field Provenance (Redacted Diagnostics)", st_h2))
        gs_rows = [
            ["Groq Telemetry Field", "Verified Value", "Groq Telemetry Field", "Verified Value"],
            ["Provider / Model", f"{gs.get('provider')} / {gs.get('model')}", "API Requested", str(gs.get("api_called"))],
            ["LLM Stage Status", str(gs.get("llm_stage_status")), "Schema Valid", str(gs.get("schema_valid"))],
            ["Fallback Used", str(gs.get("fallback_used")), "API Latency", f"{gs.get('latency_ms')} ms" if gs.get("latency_ms") is not None else "N/A"],
            ["Prompt / Completion Tok", f"{gs.get('prompt_tokens')} / {gs.get('completion_tokens')}", "Total Tokens", str(gs.get("total_tokens"))],
        ]
        story.append(_tbl(gs_rows, [usable_w * 0.22, usable_w * 0.28, usable_w * 0.22, usable_w * 0.28], "#0F172A"))
        if gs.get("fallback_reason"):
            story.append(Paragraph(f"<b>Fallback Reason:</b> {html.escape(str(gs['fallback_reason']))}", st_body))
        if gs.get("error_message"):
            story.append(Paragraph(f"<b>LLM Error:</b> {html.escape(str(gs['error_message']))}", st_body))
        prov_rows = [["Field", "OCR Value", "Groq Value", "Final Accepted Value", "Source / Status"]]
        for pr in (view.get("field_provenance") or []):
            if pr.get("field") == "policy_record":
                continue
            prov_rows.append(
                [
                    pr.get("field"),
                    str(pr.get("ocr_value")),
                    str(pr.get("groq_value")),
                    str(pr.get("final_value")),
                    f"{pr.get('source')} ({pr.get('validation_status')})",
                ]
            )
        story.append(Spacer(1, 4))
        story.append(_tbl(prov_rows, [usable_w * 0.19, usable_w * 0.19, usable_w * 0.19, usable_w * 0.19, usable_w * 0.24], "#1D4ED8"))

    # 3. Policy, Medical & Fraud Assessment
    story.append(Paragraph("3. Policy, Medical Coding & Non-Conclusive Fraud Assessment", st_h2))
    pol = view["policy_verification"]
    med = view["medical_validation"]
    frd = view["fraud_assessment"]
    pmf_rows = [
        ["Domain", "Key Verified Findings"],
        [
            "Policy Check (TASK-002)",
            f"ID: {pol.get('policy_id') or 'N/A'} | Valid: {pol.get('valid')} ({pol.get('policy_status')}) | "
            f"Sum Insured: {_pdf_inr(pol.get('sum_insured'))} | Room Limit: {_pdf_inr(pol.get('room_rent_limit'))}/day | "
            f"Co-Pay: {pol.get('co_payment_pct')}% | Consumables Covered: {pol.get('consumables_covered')} | "
            f"Exclusions: {pol.get('exclusions') or []}",
        ],
        [
            "Medical Codes (TASK-003)",
            f"Valid: {med.get('valid')} | ICD-10: {[d['code'] + ' (' + d['description'] + ')' for d in med['diagnosis_codes']]} | "
            f"Procedures: {[p['code'] for p in med['procedure_codes']]} | Unrecognized: {med.get('unrecognized_codes')}",
        ],
        [
            "Fraud Risk (TASK-004)",
            f"Risk Level: {str(frd.get('fraud_risk_level')).upper()} (Score: {frd.get('risk_score')}) | "
            f"Indicators: {frd.get('indicators') or 'None'} | confirmed_fraud=False (non-conclusive risk signal ONLY)",
        ],
    ]
    story.append(_tbl(pmf_rows, [usable_w * 0.24, usable_w * 0.76]))

    # 4. Financial Deduction Breakdown
    story.append(Paragraph("4. Provisional Financial Deduction Breakdown (TASK-005 Deterministic Decimal)", st_h2))
    fin = view["financial_breakdown"]
    fin_rows = [["Deduction / Financial Line Item", "Amount (INR)", "Audit Note"]]
    if fin["line_items"]:
        for li in fin["line_items"]:
            fin_rows.append([li["step"], _pdf_inr(li["amount_inr"]), li.get("note") or ""])
    else:
        fin_rows.append(["Provisional Payout", _pdf_inr(view.get("provisional_payout")), "Payout skipped due to upstream extraction/gate hold"])
    story.append(_tbl(fin_rows, [usable_w * 0.38, usable_w * 0.18, usable_w * 0.44], "#0F766E"))

    if fin["deduction_explanations"] or fin["human_review_reasons"]:
        story.append(Spacer(1, 4))
        for exp in fin["deduction_explanations"]:
            story.append(Paragraph(f"• Deduction: {html.escape(str(exp))}", st_body))
        for hr in fin["human_review_reasons"]:
            story.append(Paragraph(f"• Escalation / Review Note: {html.escape(str(hr))}", st_body))

    # 5. Human Officer Sign-Off Block
    story.append(Paragraph("5. Mandatory Human Claims-Officer Sign-Off (Manual Completion Required)", st_h2))
    sign_rows = [
        ["Authorized Officer ID", "Final Decision (Select One)", "Approved Amount (INR)", "Officer Signature & Date"],
        [
            "______________________",
            "[ ] APPROVED\n[ ] APPROVED_WITH_DEDUCTIONS\n[ ] ADDITIONAL_DOCUMENTS_REQUESTED\n[ ] REJECTED",
            "__________________",
            "______________________",
        ],
    ]
    story.append(_tbl(sign_rows, [usable_w * 0.22, usable_w * 0.36, usable_w * 0.18, usable_w * 0.24], "#991B1B"))

    doc.build(story, onFirstPage=_on_page, onLaterPages=_on_page)
    return buf.getvalue()


def build_financial_analysis_view(
    repo_root: Path | None = None,
    *,
    assessment: dict[str, Any] | None = None,
    prior_utilized_sum_insured: float = 0.0,
    operating_days_per_month: int = 30,
) -> dict[str, Any]:
    """Compute C-7781 deterministic payout, active claim breakdown, and cost comparison."""
    root = (repo_root or REPO_ROOT).resolve()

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


_DASHBOARD_PKG_DIR = Path(__file__).resolve().parent
_WATCHED_BACKEND_FILES: tuple[str, ...] = ("groq_service.py", "runner.py", "orchestrator.py", "dashboard_data.py")


def compute_backend_mtimes_ns() -> tuple[int, ...]:
    """Return nanosecond mtimes of backend modules for safe live Streamlit hot-reload checks."""
    return tuple(
        (_DASHBOARD_PKG_DIR / name).stat().st_mtime_ns if (_DASHBOARD_PKG_DIR / name).exists() else 0
        for name in _WATCHED_BACKEND_FILES
    )


_MODULE_LOADED_MTIME_NS: tuple[int, ...] = compute_backend_mtimes_ns()
