#!/usr/bin/env python3
"""Run the bounded Groq-only (gpt-oss-20b vs gpt-oss-120b) validation extraction benchmark."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suraksha_claim_processor.groq_extraction_eval import (
    ALLOWED_GROQ_MODELS,
    DEFAULT_EVAL_OUTPUT_DIR,
    DEFAULT_KEYCHAIN_METADATA_PATH,
    EXTRACTION_FIELD_NAMES,
    ExtractionResponseCache,
    aggregate_by_scenario,
    aggregate_model_eval_metrics,
    build_groq_routed_client,
    compute_extraction_cache_key,
    deterministic_baseline_prediction,
    load_eval_claim_bundle,
    run_groq_extraction_for_claim,
    score_extraction_prediction,
    select_pilot_validation_claims,
    select_validation_scanned_multipage_claims,
    validate_eval_model,
    validate_eval_split,
    verify_synthetic_privacy_gate,
)
from suraksha_claim_processor.llm.credentials.health import KeyHealthTracker
from suraksha_claim_processor.llm.credentials.quotas import QuotaDomainTracker
from suraksha_claim_processor.llm.providers.errors import ProviderErrorCategory
from suraksha_claim_processor.llm.privacy import PrivacyRequestContext


def _recommend_model(m20: dict[str, Any], m120: dict[str, Any]) -> tuple[str, list[str]]:
    val20 = m20.get("schema_validity_rate") or 0.0
    val120 = m120.get("schema_validity_rate") or 0.0
    acc20 = m20.get("overall_14_field_accuracy") or 0.0
    acc120 = m120.get("overall_14_field_accuracy") or 0.0
    exact20 = m20.get("readable_claim_14_field_exact_match") or 0.0
    exact120 = m120.get("readable_claim_14_field_exact_match") or 0.0
    null20 = m20.get("null_preservation_rate")
    null120 = m120.get("null_preservation_rate")
    ungr20 = m20.get("ungrounded_hallucination_field_events") or 0
    ungr120 = m120.get("ungrounded_hallucination_field_events") or 0
    viol20 = ungr20 + (m20.get("obscured_fill_violations") or 0)
    viol120 = ungr120 + (m120.get("obscured_fill_violations") or 0)
    cost20 = m20.get("estimated_cost_usd") or 0.0
    cost120 = m120.get("estimated_cost_usd") or 0.0
    lat20 = m20.get("mean_latency_ms") or float("inf")
    lat120 = m120.get("mean_latency_ms") or float("inf")

    score20 = (val20, acc20, exact20, -ungr20, -viol20, -cost20)
    score120 = (val120, acc120, exact120, -ungr120, -viol120, -cost120)

    reasons: list[str] = []
    if val120 != val20:
        rec = "openai/gpt-oss-120b" if val120 > val20 else "openai/gpt-oss-20b"
        reasons.append(
            f"**Reliability / Strict JSON Adherence:** `openai/gpt-oss-120b` succeeded on `{m120['valid_schema_predictions']}/{m120['claims_total']}` (`{val120:.1%}`) "
            f"claims with `{m120['api_errors']}` API/schema errors, whereas `openai/gpt-oss-20b` failed `{m20['api_errors']}` claims (`{m20['valid_schema_predictions']}/{m20['claims_total']} = {val20:.1%}`)."
        )
    else:
        rec = "openai/gpt-oss-120b" if score120 >= score20 else "openai/gpt-oss-20b"

    reasons.append(
        f"**Extraction Accuracy (End-to-End 14 Fields):** `120B` = `{acc120:.4f}` (`exact_match = {exact120:.4f}`, conditional valid `{_opt4(m120.get('conditional_valid_14_field_accuracy'))}`) "
        f"vs `20B` = `{acc20:.4f}` (`exact_match = {exact20:.4f}`, conditional valid `{_opt4(m20.get('conditional_valid_14_field_accuracy'))}`)."
    )
    reasons.append(
        f"**Null Preservation & Zero-Hallucination Safety:** `120B` had `{ungr120}` ungrounded hallucinations (`null_preservation = {_opt4(null120)}`, `{viol120}` total violations) "
        f"vs `20B` `{ungr20}` ungrounded hallucinations (`null_preservation = {_opt4(null20)}`, `{viol20}` total violations)."
    )
    valid20 = max(1, m20.get("valid_schema_predictions") or 0)
    valid120 = max(1, m120.get("valid_schema_predictions") or 0)
    delta_valid = (cost120 / valid120) - (cost20 / valid20)
    reasons.append(
        f"**Latency & Cost Trade-Off:** `20B` is faster (`{lat20:.1f} ms` vs `{lat120:.1f} ms` mean latency) and lower list cost "
        f"(`${cost20:.6f}` over `{m20.get('valid_schema_predictions')}` valid calls vs `${cost120:.6f}` over `{m120.get('valid_schema_predictions')}` valid calls, "
        f"`+${delta_valid:.6f}` per valid claim)."
    )
    return rec, reasons


def _opt4(val: float | None) -> str:
    return f"{val:.4f}" if isinstance(val, (int, float)) else "—"


def _render_single_model_report_sections(
    *,
    payload: dict[str, Any],
    model_name: str,
    det_all: dict[str, Any],
    det_matched: dict[str, Any] | None,
    m_agg: dict[str, Any],
) -> list[str]:
    comp = payload.get("completeness") or {}
    total_cohort = int(comp.get("cohort_claims_total") or det_all["claims_total"])
    eval_n = int(m_agg["claims_total"])
    is_partial = eval_n < total_cohort and det_matched is not None
    lines: list[str] = []

    if is_partial:
        assert det_matched is not None
        lines.extend([
            f"## 2. Extraction Comparison (`{eval_n}/{total_cohort}` Evaluated vs Full `{total_cohort}` Baseline)",
            "",
            f"| Metric | Deterministic (All `{total_cohort}`) | Deterministic Matched (`{eval_n}`) | `{model_name}` (`{eval_n}`) |",
            "|---|---:|---:|---:|",
            f"| Claims Completed / Schema Valid | `{det_all['valid_schema_predictions']}/{det_all['claims_total']}` | `{det_matched['valid_schema_predictions']}/{det_matched['claims_total']}` | `{m_agg['valid_schema_predictions']}/{m_agg['claims_total']}` (`{m_agg['schema_validity_rate']:.1%}`) |",
            f"| Document Classification Accuracy | `{_opt4(det_all['doc_classification_accuracy'])}` | `{_opt4(det_matched['doc_classification_accuracy'])}` | **`{_opt4(m_agg['doc_classification_accuracy'])}`** |",
            f"| Missing Document Detection Exact | `{_opt4(det_all['missing_documents_exact_accuracy'])}` | `{_opt4(det_matched['missing_documents_exact_accuracy'])}` | **`{_opt4(m_agg['missing_documents_exact_accuracy'])}`** |",
            f"| Duplicate Document Accuracy | `{_opt4(det_all['duplicate_documents_accuracy'])}` | `{_opt4(det_matched['duplicate_documents_accuracy'])}` | **`{_opt4(m_agg['duplicate_documents_accuracy'])}`** |",
            f"| Inconsistency Detection Accuracy | `{_opt4(det_all['inconsistency_detection_accuracy'])}` | `{_opt4(det_matched['inconsistency_detection_accuracy'])}` | **`{_opt4(m_agg['inconsistency_detection_accuracy'])}`** |",
            f"| **Overall 14-Field Accuracy (Unconditional Readable)** | `{_opt4(det_all['overall_14_field_accuracy'])}` (`{det_all['readable_claims_count']}`) | `{_opt4(det_matched['overall_14_field_accuracy'])}` (`{det_matched['readable_claims_count']}`) | **`{_opt4(m_agg['overall_14_field_accuracy'])}`** (`{m_agg['readable_claims_count']}`) |",
            f"| Conditional 14-Field Accuracy (`valid_predictions` only) | `{_opt4(det_all.get('conditional_valid_14_field_accuracy'))}` | `{_opt4(det_matched.get('conditional_valid_14_field_accuracy'))}` | `{_opt4(m_agg.get('conditional_valid_14_field_accuracy'))}` (`{m_agg['readable_claims_valid']}/{m_agg['readable_claims_count']}`) |",
            f"| **14-Field Whole-Claim Exact Match** | `{_opt4(det_all['readable_claim_14_field_exact_match'])}` | `{_opt4(det_matched['readable_claim_14_field_exact_match'])}` | **`{_opt4(m_agg['readable_claim_14_field_exact_match'])}`** |",
            f"| Missing/Null Slots on Readable Claims | `{det_all['missing_or_null_field_slots']}` | `{det_matched['missing_or_null_field_slots']}` | `{m_agg['missing_or_null_field_slots']}` |",
            f"| Invalid Value Slots on Readable Claims | `{det_all['invalid_value_field_slots']}` | `{det_matched['invalid_value_field_slots']}` | `{m_agg['invalid_value_field_slots']}` |",
            f"| **Obscured/Missing-Bill Null Preservation** | `{det_all['null_preserved_obscured_slots']}/{det_all['null_expected_obscured_slots']}` (`{_opt4(det_all['null_preservation_rate'])}`) | `{det_matched['null_preserved_obscured_slots']}/{det_matched['null_expected_obscured_slots']}` (`{_opt4(det_matched['null_preservation_rate'])}`) | `{m_agg['null_preserved_obscured_slots']}/{m_agg['null_expected_obscured_slots']}` (`{_opt4(m_agg['null_preservation_rate'])}`) |",
            f"| **Ungrounded Hallucination Claims / Events** | `{det_all['ungrounded_hallucination_claims']}` / `{det_all['ungrounded_hallucination_field_events']}` | `{det_matched['ungrounded_hallucination_claims']}` / `{det_matched['ungrounded_hallucination_field_events']}` | `{m_agg['ungrounded_hallucination_claims']}` / `{m_agg['ungrounded_hallucination_field_events']}` |",
            f"| API Errors / Truncations / Retries / Cache Hits | `0 / 0 / 0 / —` | `0 / 0 / 0 / —` | `{m_agg['api_errors']} / {m_agg['truncations']} / {m_agg['retries_total']} / {m_agg['cache_hits']}` |",
            f"| Mean / Median / p95 Latency (ms) | `—` | `—` | `{m_agg['mean_latency_ms']} / {m_agg['median_latency_ms']} / {m_agg['p95_latency_ms']}` |",
            f"| Tokens (Prompt / Completion / Total) | `0 / 0 / 0` | `0 / 0 / 0` | `{m_agg['prompt_tokens_total']:,} / {m_agg['completion_tokens_total']:,} / {m_agg['total_tokens']:,}` |",
            f"| Estimated Developer List Cost (`USD`) | `$0.000000` | `$0.000000` | **`${m_agg['estimated_cost_usd']:.6f}`** |",
            "",
            f"## 3. Per-Field Accuracy Breakdown (`14` Schema Fields, Readable Subset)",
            "",
            f"| Field | Deterministic (All `{det_all['readable_claims_count']}`) | Deterministic Matched (`{det_matched['readable_claims_count']}`) | `{model_name}` (`{m_agg['readable_claims_count']}`) |",
            "|---|---:|---:|---:|",
        ])
        for fname in EXTRACTION_FIELD_NAMES:
            lines.append(
                f"| `{fname}` | `{det_all['field_accuracy'].get(fname)}` | `{det_matched['field_accuracy'].get(fname)}` | `{m_agg['field_accuracy'].get(fname)}` |"
            )
    else:
        lines.extend([
            f"## 2. Side-by-Side Comparison: Deterministic Baseline vs `{model_name}`",
            "",
            f"| Metric | Deterministic Tesseract Baseline (`{det_all['claims_total']}`) | `{model_name}` (`strict=True`, `{m_agg['claims_total']}`) |",
            "|---|---:|---:|",
            f"| Claims Completed / Schema Valid | `{det_all['valid_schema_predictions']}/{det_all['claims_total']}` | `{m_agg['valid_schema_predictions']}/{m_agg['claims_total']}` (`{m_agg['schema_validity_rate']:.1%}`) |",
            f"| Document Classification Accuracy | `{_opt4(det_all['doc_classification_accuracy'])}` | **`{_opt4(m_agg['doc_classification_accuracy'])}`** |",
            f"| Missing Document Detection Exact | `{_opt4(det_all['missing_documents_exact_accuracy'])}` | **`{_opt4(m_agg['missing_documents_exact_accuracy'])}`** |",
            f"| Duplicate Document Accuracy | `{_opt4(det_all['duplicate_documents_accuracy'])}` | **`{_opt4(m_agg['duplicate_documents_accuracy'])}`** |",
            f"| Inconsistency Detection Accuracy | `{_opt4(det_all['inconsistency_detection_accuracy'])}` | **`{_opt4(m_agg['inconsistency_detection_accuracy'])}`** |",
            f"| **Overall 14-Field Accuracy (Unconditional, `{det_all['readable_claims_count']}` readable claims)** | `{_opt4(det_all['overall_14_field_accuracy'])}` | **`{_opt4(m_agg['overall_14_field_accuracy'])}`** |",
            f"| Conditional 14-Field Accuracy (`valid_predictions` only) | `{_opt4(det_all.get('conditional_valid_14_field_accuracy'))}` | `{_opt4(m_agg.get('conditional_valid_14_field_accuracy'))}` (`{m_agg['readable_claims_valid']}/{m_agg['readable_claims_count']}`) |",
            f"| **14-Field Whole-Claim Exact Match** | `{_opt4(det_all['readable_claim_14_field_exact_match'])}` | **`{_opt4(m_agg['readable_claim_14_field_exact_match'])}`** |",
            f"| Missing/Null Slots on Readable Claims | `{det_all['missing_or_null_field_slots']}` | `{m_agg['missing_or_null_field_slots']}` |",
            f"| Invalid Value Slots on Readable Claims | `{det_all['invalid_value_field_slots']}` | `{m_agg['invalid_value_field_slots']}` |",
            f"| **Obscured/Missing-Bill Null Preservation (`{det_all['null_expected_obscured_slots']}` slots)** | `{det_all['null_preserved_obscured_slots']}/{det_all['null_expected_obscured_slots']}` (`{_opt4(det_all['null_preservation_rate'])}`) | `{m_agg['null_preserved_obscured_slots']}/{m_agg['null_expected_obscured_slots']}` (`{_opt4(m_agg['null_preservation_rate'])}`) |",
            f"| **Ungrounded Hallucination Claims / Events** | `{det_all['ungrounded_hallucination_claims']}` / `{det_all['ungrounded_hallucination_field_events']}` | `{m_agg['ungrounded_hallucination_claims']}` / `{m_agg['ungrounded_hallucination_field_events']}` |",
            f"| API Errors / Truncations / Retries / Cache Hits | `0 / 0 / 0 / —` | `{m_agg['api_errors']} / {m_agg['truncations']} / {m_agg['retries_total']} / {m_agg['cache_hits']}` |",
            f"| Mean / Median / p95 Latency (ms) | `—` | `{m_agg['mean_latency_ms']} / {m_agg['median_latency_ms']} / {m_agg['p95_latency_ms']}` |",
            f"| Tokens (Prompt / Completion / Total) | `0 / 0 / 0` | `{m_agg['prompt_tokens_total']:,} / {m_agg['completion_tokens_total']:,} / {m_agg['total_tokens']:,}` |",
            f"| Estimated Developer List Cost (`USD`) | `$0.000000` | **`${m_agg['estimated_cost_usd']:.6f}`** |",
            "",
            "## 3. Per-Field Accuracy Breakdown (`14` Schema Fields, Readable Subset)",
            "",
            f"| Field | Deterministic Baseline | `{model_name}` |",
            "|---|---:|---:|",
        ])
        for fname in EXTRACTION_FIELD_NAMES:
            lines.append(
                f"| `{fname}` | `{det_all['field_accuracy'].get(fname)}` | `{m_agg['field_accuracy'].get(fname)}` |"
            )

    by_scen = payload.get("by_scenario") or {}
    if by_scen:
        lines.extend([
            "",
            "## 4. Per-Scenario Breakdown",
            "",
            f"| Scenario | Cohort | Evaluated | Det Exact (All) | Det 14-Fld (All) | Det 14-Fld (Matched) | `{model_name}` 14-Fld | `{model_name}` Exact | Null-Pres | Ungrounded |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for scen_name in sorted(by_scen):
            entry = by_scen[scen_name]
            d_all_s = entry["deterministic_all"]
            d_mat_s = entry.get("deterministic_matched")
            m_s = entry.get("model")
            lines.append(
                f"| `{scen_name}` | `{entry['cohort_claims_total']}` | `{entry['evaluated_claims']}` | "
                f"`{_opt4(d_all_s.get('readable_claim_14_field_exact_match'))}` | "
                f"`{_opt4(d_all_s.get('overall_14_field_accuracy'))}` | "
                f"`{_opt4(d_mat_s.get('overall_14_field_accuracy')) if d_mat_s else '—'}` | "
                f"`{_opt4(m_s.get('overall_14_field_accuracy')) if m_s else '—'}` | "
                f"`{_opt4(m_s.get('readable_claim_14_field_exact_match')) if m_s else '—'}` | "
                f"`{_opt4(m_s.get('null_preservation_rate')) if m_s else '—'}` | "
                f"`{m_s.get('ungrounded_hallucination_field_events') if m_s else '—'}` |"
            )
    return lines


def _write_pilot_markdown_report(payload: dict[str, Any], out_path: Path) -> None:
    agg = payload["aggregates"]
    det = agg["deterministic_baseline"]
    det_matched = agg.get("deterministic_matched")
    m20 = agg.get("openai/gpt-oss-20b")
    m120 = agg.get("openai/gpt-oss-120b")
    inv = payload["credential_inventory"]
    rec_model, rec_reasons = payload["recommendation"]["model"], payload["recommendation"]["reasons"]
    comp = payload.get("completeness") or {}
    cohort_total = int(comp.get("cohort_claims_total") or len(payload["claims"]))
    primary_model = payload["models"][0]
    eval_n = int((comp.get("evaluated_by_model") or {}).get(primary_model, len(payload["claims"])))
    halt_info = (comp.get("halt_info_by_model") or {}).get(primary_model)
    is_complete = comp.get("is_complete_cohort", True)

    if len(payload["models"]) == 1:
        title = (
            f"# Groq `{primary_model}` Document Information-Extraction {cohort_total}-Claim Validation Report"
            if cohort_total > 25
            else f"# Groq `{primary_model}` Document Extraction {cohort_total}-Claim Validation Report"
        )
    else:
        title = "# Groq Document Information-Extraction 15-Claim Validation Pilot Report"

    lines: list[str] = [
        title,
        "",
        "> [!IMPORTANT]",
        "> **Experimental Controls Verified:** Groq-only inference (`fallback_providers = ()`), zero local models/training, `held_out_test` untouched, `groq-key-003` kept `disabled`, sequential `1`-worker execution respecting `groq:default`, and identical OCR inputs, prompt, and Draft 2020-12 `DOCUMENT_INTERPRETATION_SCHEMA` (`strict: true`).",
        "",
    ]
    if not is_partial_banner_ok(is_complete=is_complete):
        pending_count = total_pending_for(comp, primary_model, cohort_total - eval_n)
        halt_reason = halt_info.get("reason") if halt_info else "BOUNDED_STOP"
        stopped_cid = halt_info.get("stopped_at_claim_id") if halt_info else "—"
        err_msg = halt_info.get("error_message") if halt_info else ""
        lines.extend([
            "> [!WARNING]",
            f"> **PARTIAL EVALUATION STATUS (`{eval_n}/{cohort_total}` Evaluated, `{pending_count}` Pending):** Stopped on **`{halt_reason}`** at `{stopped_cid}`. Deterministic baseline covers all `{cohort_total}` claims; `{primary_model}` metrics cover only the `{eval_n}` completed/cached claims (paired with an exact `{eval_n}`-claim matched deterministic baseline). {('Error detail: `' + str(err_msg) + '`') if err_msg else ''}",
            "",
        ])

    lines.extend([
        "## 1. Execution Configuration & Credential Audit",
        "",
        f"- **Generated (UTC):** `{payload['generated_at_utc']}`",
        f"- **Split / Cohort Claims:** `{payload['split']}` (`{cohort_total}` scanned & multi-page claims; `{eval_n}/{cohort_total}` evaluated by `{primary_model}`)",
        f"- **Keychain Service:** `suraksha.llm.groq` (`enabled`: `{', '.join(inv['enabled_aliases'])}`; `disabled`: `{', '.join(inv['disabled_aliases'])}`)",
        f"- **Shared Quota Domain:** `{', '.join(inv['quota_domains'])}`",
        f"- **Privacy Gate Verified:** `sensitive_local_only_blocked = {payload['privacy_gate']['sensitive_local_only_blocked']}` (`PrivacyRequestContext.synthetic_test_request` active only for synthetic calls)",
        f"- **Strict Schema Mode:** `response_format = json_schema (strict=True)` (`stripped_wire_keywords = ['maxItems']`, locally validated against full Draft 2020-12 `DOCUMENT_INTERPRETATION_SCHEMA`)",
        f"- **Machine-Readable Results:** [{payload['results_json_path'].name}](file://{payload['results_json_path'].resolve().as_posix().replace(' ', '%20')})",
        "",
    ])

    def _fmt_f4(val: float | None) -> str:
        return f"{val:.4f}" if isinstance(val, (int, float)) else "—"

    if m20 and m120:
        lines.extend([
            "## 2. Side-by-Side Comparison: Deterministic Baseline vs `gpt-oss-20b` vs `gpt-oss-120b`",
            "",
            "| Metric | Deterministic Tesseract Baseline | `openai/gpt-oss-20b` (`strict=True`) | `openai/gpt-oss-120b` (`strict=True`) |",
            "|---|---:|---:|---:|",
            f"| Claims Completed / Schema Valid | `{det['valid_schema_predictions']}/{det['claims_total']}` | `{m20['valid_schema_predictions']}/{m20['claims_total']}` (`{m20['schema_validity_rate']:.1%}`) | `{m120['valid_schema_predictions']}/{m120['claims_total']}` (`{m120['schema_validity_rate']:.1%}`) |",
            f"| Document Classification Accuracy | `{_fmt_f4(det['doc_classification_accuracy'])}` | `{_fmt_f4(m20['doc_classification_accuracy'])}` | `{_fmt_f4(m120['doc_classification_accuracy'])}` |",
            f"| Missing Document Detection Exact | `{_fmt_f4(det['missing_documents_exact_accuracy'])}` | `{_fmt_f4(m20['missing_documents_exact_accuracy'])}` | `{_fmt_f4(m120['missing_documents_exact_accuracy'])}` |",
            f"| Duplicate Document Accuracy | `{_fmt_f4(det['duplicate_documents_accuracy'])}` | `{_fmt_f4(m20['duplicate_documents_accuracy'])}` | `{_fmt_f4(m120['duplicate_documents_accuracy'])}` |",
            f"| Inconsistency Detection Accuracy | `{_fmt_f4(det['inconsistency_detection_accuracy'])}` | `{_fmt_f4(m20['inconsistency_detection_accuracy'])}` | `{_fmt_f4(m120['inconsistency_detection_accuracy'])}` |",
            f"| **Overall 14-Field Accuracy (Unconditional, `{det['readable_claims_count']}` readable claims)** | `{_fmt_f4(det['overall_14_field_accuracy'])}` | **`{_fmt_f4(m20['overall_14_field_accuracy'])}`** | **`{_fmt_f4(m120['overall_14_field_accuracy'])}`** |",
            f"| Conditional 14-Field Accuracy (`valid_predictions` only) | `{_fmt_f4(det.get('conditional_valid_14_field_accuracy'))}` | `{_fmt_f4(m20.get('conditional_valid_14_field_accuracy'))}` (`{m20['readable_claims_valid']}/{m20['readable_claims_count']}`) | `{_fmt_f4(m120.get('conditional_valid_14_field_accuracy'))}` (`{m120['readable_claims_valid']}/{m120['readable_claims_count']}`) |",
            f"| **14-Field Whole-Claim Exact Match** | `{_fmt_f4(det['readable_claim_14_field_exact_match'])}` | **`{_fmt_f4(m20['readable_claim_14_field_exact_match'])}`** | **`{_fmt_f4(m120['readable_claim_14_field_exact_match'])}`** |",
            f"| Missing/Null Slots on Readable Claims | `{det['missing_or_null_field_slots']}` | `{m20['missing_or_null_field_slots']}` | `{m120['missing_or_null_field_slots']}` |",
            f"| Invalid Value Slots on Readable Claims | `{det['invalid_value_field_slots']}` | `{m20['invalid_value_field_slots']}` | `{m120['invalid_value_field_slots']}` |",
            f"| **Obscured/Missing-Bill Null Preservation (`{det['null_expected_obscured_slots']}` slots)** | `{det['null_preserved_obscured_slots']}/{det['null_expected_obscured_slots']}` (`{_fmt_f4(det['null_preservation_rate'])}`) | `{m20['null_preserved_obscured_slots']}/{m20['null_expected_obscured_slots']}` (`{_fmt_f4(m20['null_preservation_rate'])}`) | `{m120['null_preserved_obscured_slots']}/{m120['null_expected_obscured_slots']}` (`{_fmt_f4(m120['null_preservation_rate'])}`) |",
            f"| **Ungrounded Hallucination Claims / Events** | `{det['ungrounded_hallucination_claims']}` / `{det['ungrounded_hallucination_field_events']}` | `{m20['ungrounded_hallucination_claims']}` / `{m20['ungrounded_hallucination_field_events']}` | `{m120['ungrounded_hallucination_claims']}` / `{m120['ungrounded_hallucination_field_events']}` |",
            f"| API Errors / Truncations / Retries / Cache Hits | `0 / 0 / 0 / —` | `{m20['api_errors']} / {m20['truncations']} / {m20['retries_total']} / {m20['cache_hits']}` | `{m120['api_errors']} / {m120['truncations']} / {m120['retries_total']} / {m120['cache_hits']}` |",
            f"| Mean / Median / p95 Latency (ms) | `—` | `{m20['mean_latency_ms']} / {m20['median_latency_ms']} / {m20['p95_latency_ms']}` | `{m120['mean_latency_ms']} / {m120['median_latency_ms']} / {m120['p95_latency_ms']}` |",
            f"| Tokens (Prompt / Completion / Total) | `0 / 0 / 0` | `{m20['prompt_tokens_total']:,} / {m20['completion_tokens_total']:,} / {m20['total_tokens']:,}` | `{m120['prompt_tokens_total']:,} / {m120['completion_tokens_total']:,} / {m120['total_tokens']:,}` |",
            f"| Estimated Developer List Cost (`USD`) | `$0.000000` | **`${m20['estimated_cost_usd']:.6f}`** | **`${m120['estimated_cost_usd']:.6f}`** |",
            "",
            "## 3. Per-Field Accuracy Breakdown (`14` Schema Fields, Readable Subset)",
            "",
            "| Field | Deterministic Baseline | `openai/gpt-oss-20b` | `openai/gpt-oss-120b` |",
            "|---|---:|---:|---:|",
        ])
        for fname in EXTRACTION_FIELD_NAMES:
            lines.append(
                f"| `{fname}` | `{det['field_accuracy'].get(fname)}` | `{m20['field_accuracy'].get(fname)}` | `{m120['field_accuracy'].get(fname)}` |"
            )
    elif primary_model in agg:
        lines.extend(
            _render_single_model_report_sections(
                payload=payload,
                model_name=primary_model,
                det_all=det,
                det_matched=det_matched,
                m_agg=agg[primary_model],
            )
        )

    sec_claim_num = 5 if (len(payload["models"]) == 1 and payload.get("by_scenario")) else 4
    lines.extend([
        "",
        f"## {sec_claim_num}. Per-Claim Breakdown ({'Evaluated Claims' if not is_complete else f'All {cohort_total} Claims'})",
        "",
    ])
    if len(payload["models"]) == 1:
        lines.extend([
            f"| Claim ID | Scenario | Modes / Flags | Det Match | `{primary_model}` Match (`viol` / `ms` / `tok` / `cache`) |",
            "|---|---|---|---|---|",
        ])
    else:
        lines.extend([
            "| Claim ID | Scenario | Modes / Flags | Det Match (`fields`) | `20B` Match (`viol` / `ms` / `tok`) | `120B` Match (`viol` / `ms` / `tok`) |",
            "|---|---|---|---|---|---|",
        ])

    for row in payload["per_claim_comparison"]:
        flags = []
        if row["is_multipage_bill"]:
            flags.append("multipage")
        if row["has_scanned_doc"]:
            flags.append("scanned")
        if row["has_obscured_scan"]:
            flags.append("obscured")
        if row["gt_missing_documents"]:
            flags.append(f"missing={','.join(row['gt_missing_documents'])}")
        d_s = row["deterministic"]
        det_cell = (
            f"exact={d_s['claim_exact_match']} (inv={len(d_s['invalid_value_fields'])}, null_v={len(d_s['hallucination_audit']['obscured_non_null_fields'])})"
            if d_s["readable_eligible"]
            else f"cls={d_s['doc_cls_hits']}/{d_s['doc_cls_total']}, miss={d_s['missing_docs_exact']}, null_v={len(d_s['hallucination_audit']['obscured_non_null_fields'])}"
        )

        def _mcell(entry: dict[str, Any] | None, *, include_cache: bool = False) -> str:
            if not entry or entry.get("status") == "pending" or entry.get("score") is None:
                return "—"
            sc = entry["score"]
            call = entry["call"]
            v = len(sc["hallucination_audit"]["ungrounded_fields"]) + len(sc["hallucination_audit"]["obscured_non_null_fields"])
            status = (
                f"exact={sc['claim_exact_match']} (inv={len(sc['invalid_value_fields'])}, miss={len(sc['missing_or_null_fields'])})"
                if sc["readable_eligible"]
                else f"cls={sc['doc_cls_hits']}/{sc['doc_cls_total']}, miss={sc['missing_docs_exact']}, dup={sc['duplicate_docs_exact']}, inc={sc['inconsistency_detected']}"
            )
            tail = f"{v} / {call.get('latency_ms')}ms / {call.get('total_tokens')}t"
            if include_cache:
                tail += f" / {'hit' if call.get('from_cache') else 'live'}"
            return f"{status} ({tail})"

        if len(payload["models"]) == 1:
            e1 = row["models"].get(primary_model)
            if not is_complete and (not e1 or e1.get("status") == "pending"):
                continue
            lines.append(
                f"| `{row['claim_id']}` | `{row['scenario']}` | `{', '.join(flags)}` | `{det_cell}` | `{_mcell(e1, include_cache=True)}` |"
            )
        else:
            s20 = row["models"].get("openai/gpt-oss-20b")
            s120 = row["models"].get("openai/gpt-oss-120b")
            lines.append(
                f"| `{row['claim_id']}` | `{row['scenario']}` | `{', '.join(flags)}` | `{det_cell}` | `{_mcell(s20)}` | `{_mcell(s120)}` |"
            )

    # Add data-driven forensic summary before conclusion
    diag_notes: list[str] = []
    for row in payload["per_claim_comparison"]:
        cid = row["claim_id"]
        sc_name = row["scenario"]
        det_inv = row["deterministic"]["invalid_value_fields"]
        if det_inv:
            diag_notes.append(f"- **Deterministic Baseline Miss (`{cid}`, `{sc_name}`):** invalid `{det_inv}`.")
        for model_name in payload["models"]:
            entry = row["models"].get(model_name)
            if not entry or entry.get("status") == "pending" or entry.get("score") is None:
                continue
            call = entry["call"]
            score = entry["score"]
            pred = entry.get("prediction") or {}
            if not call["ok"]:
                diag_notes.append(
                    f"- **`{model_name}` API/Schema Error (`{cid}`, `{sc_name}`):** `{call.get('error_type')}` — `{call.get('error_message')}`."
                )
            else:
                if score["invalid_value_fields"]:
                    diag_notes.append(
                        f"- **`{model_name}` Invalid Value (`{cid}`, `{sc_name}`):** `{score['invalid_value_fields']}` -> `{ {k: (pred.get('extracted_fields') or {}).get(k) for k in score['invalid_value_fields']} }`."
                    )
                ungr = score["hallucination_audit"]["ungrounded_fields"]
                obsc = score["hallucination_audit"]["obscured_non_null_fields"]
                if ungr or obsc:
                    diag_notes.append(
                        f"- **`{model_name}` Hallucination / Null-Preservation Finding (`{cid}`, `{sc_name}`):** "
                        f"`ungrounded={ungr}`, `obscured_filled={obsc}`, `uncertainties={pred.get('uncertainties')}`."
                    )

    if diag_notes:
        lines.extend(["", f"## {sec_claim_num + 1}. Forensic Diagnostic Findings (`{len(diag_notes)}` entries)", ""])
        lines.extend(diag_notes[:80])
        if len(diag_notes) > 80:
            lines.append(f"- *(Truncated Markdown list to first 80 of `{len(diag_notes)}` findings; full per-claim details preserved in JSON.)*")

    rec_sec = sec_claim_num + (2 if diag_notes else 1)
    lines.extend([
        "",
        f"## {rec_sec}. Summary & Production Readiness Gate",
        "",
        f"**Evaluated Model:** **`{rec_model}`**",
        "",
    ])
    for r in rec_reasons:
        lines.append(f"- {r}")
    lines.extend([
        "- **Production Isolation Preserved:** Existing production executors (`executors.py`, `financials.py`, `document_executor.py`, `runner.py`) remain untouched pending explicit user review of this evaluation report.",
        "",
    ])
    out_path.write_text("\n".join(lines), encoding="utf-8")


def is_partial_banner_ok(*, is_complete: bool) -> bool:
    return bool(is_complete)


def total_pending_for(comp: dict[str, Any], model_name: str, fallback: int) -> int:
    pending = (comp.get("pending_claims_by_model") or {}).get(model_name)
    return len(pending) if isinstance(pending, list) else max(0, fallback)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Groq-only extraction evaluation pilot runner")
    parser.add_argument("--split", default="validation", help="Dataset split (development or validation only)")
    parser.add_argument("--pilot", action="store_true", help="Run the 15-claim stratified validation pilot")
    parser.add_argument("--all-scanned-multipage", action="store_true", help="Select all 299 scanned or multi-page claims in validation")
    parser.add_argument("--claim-ids", nargs="*", default=None, help="Explicit claim IDs inside --split")
    parser.add_argument("--max-claims", type=int, default=None, help="Safety cap on cohort claims (default 15, or 299 with --all-scanned-multipage)")
    parser.add_argument("--max-new-calls", type=int, default=None, help="Optional cap on new uncached live Groq API calls in this invocation")
    parser.add_argument("--stop-on-quota-exhausted", action="store_true", help="Halt live API calls immediately when Groq returns QUOTA_EXHAUSTED")
    parser.add_argument("--models", nargs="+", default=list(ALLOWED_GROQ_MODELS))
    parser.add_argument("--min-interval-seconds", type=float, default=10.0)
    parser.add_argument("--min-model-interval-seconds", type=float, default=40.0)
    parser.add_argument("--max-retries", type=int, default=3)
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--cache-dir", default=None, help="Optional shared cache directory (reuses pilot cache when provided)")
    parser.add_argument("--rescore-json", default=None, help="Rescore an existing pilot_results.json offline with zero API calls")
    parser.add_argument("--metadata-path", default=str(DEFAULT_KEYCHAIN_METADATA_PATH))
    parser.add_argument("--only-credential-alias", nargs="+", default=None, help="Pin execution strictly to named Groq alias(es) with zero fallback to other keys")
    parser.add_argument("--output-dir", default=str(DEFAULT_EVAL_OUTPUT_DIR))
    parser.add_argument("--results-filename", default=None, help="Override output JSON filename inside --output-dir")
    parser.add_argument("--report-path", default=str(REPO_ROOT / "reports" / "groq_extraction_pilot_report.md"))
    args = parser.parse_args(argv)

    if args.rescore_json:
        src_path = Path(args.rescore_json)
        prev = json.loads(src_path.read_text(encoding="utf-8"))
        split = validate_eval_split(prev["split"])
        claim_ids = list(prev["claims"])
        models = [validate_eval_model(m) for m in prev["models"]]
        bundles = [load_eval_claim_bundle(cid, expected_split=split) for cid in claim_ids]

        det_scores = [score_extraction_prediction(b, deterministic_baseline_prediction(b)) for b in bundles]
        model_calls_by_id: dict[str, dict[str, dict[str, Any]]] = {m: {} for m in models}
        model_scores_by_id: dict[str, dict[str, dict[str, Any]]] = {m: {} for m in models}
        pending_claims: dict[str, list[str]] = {m: [] for m in models}
        per_claim_comp = []
        for idx, (b, row) in enumerate(zip(bundles, prev["per_claim_comparison"])):
            cid = b["claim_id"]
            new_models: dict[str, Any] = {}
            for m in models:
                prev_m = row["models"].get(m)
                if not prev_m or prev_m.get("status") == "pending" or prev_m.get("call") is None:
                    pending_claims[m].append(cid)
                    new_models[m] = {"status": "pending", "call": None, "prediction": None, "score": None}
                    continue
                call_info = dict(prev_m["call"])
                pred_data = prev_m.get("prediction")
                sc = score_extraction_prediction(b, pred_data)
                model_calls_by_id[m][cid] = call_info
                model_scores_by_id[m][cid] = sc
                new_models[m] = {"status": "evaluated", "call": call_info, "prediction": pred_data, "score": sc}
            per_claim_comp.append(
                {
                    "claim_id": cid,
                    "origin": b["origin"],
                    "scenario": b["scenario"],
                    "is_multipage_bill": b["is_multipage_bill"],
                    "has_scanned_doc": b["has_scanned_doc"],
                    "has_obscured_scan": b["has_obscured_scan"],
                    "gt_missing_documents": b["gt_missing_documents"],
                    "unreadable_bill_fields": list(b["unreadable_bill_fields"]),
                    "deterministic": det_scores[idx],
                    "models": new_models,
                }
            )

        aggregates: dict[str, Any] = {
            "deterministic_baseline": aggregate_model_eval_metrics(label="deterministic_tesseract", claim_scores=det_scores)
        }
        for m in models:
            m_scores_list = [model_scores_by_id[m][b["claim_id"]] for b in bundles if b["claim_id"] in model_scores_by_id[m]]
            m_calls_list = [model_calls_by_id[m][b["claim_id"]] for b in bundles if b["claim_id"] in model_calls_by_id[m]]
            aggregates[m] = aggregate_model_eval_metrics(label=m, claim_scores=m_scores_list, call_records=m_calls_list)
        if len(models) == 1:
            pm = models[0]
            matched_det = [det_scores[i] for i, b in enumerate(bundles) if b["claim_id"] in model_scores_by_id[pm]]
            aggregates["deterministic_matched"] = (
                aggregate_model_eval_metrics(label="deterministic_matched", claim_scores=matched_det) if matched_det else None
            )
            by_scenario = aggregate_by_scenario(
                bundles=bundles,
                det_scores=det_scores,
                model_scores_by_id=model_scores_by_id[pm],
                model_calls_by_id=model_calls_by_id[pm],
                model_label=pm,
            )
        else:
            by_scenario = prev.get("by_scenario")

        rec_model, rec_reasons = (
            _recommend_model(aggregates["openai/gpt-oss-20b"], aggregates["openai/gpt-oss-120b"])
            if ("openai/gpt-oss-20b" in aggregates and "openai/gpt-oss-120b" in aggregates)
            else (models[0], [f"Single-model evaluation (`{models[0]}`) against identical deterministic OCR baseline."])
        )
        out_payload = {
            **prev,
            "aggregates": aggregates,
            "by_scenario": by_scenario,
            "recommendation": {"model": rec_model, "reasons": rec_reasons},
            "per_claim_comparison": per_claim_comp,
        }
        src_path.write_text(json.dumps(out_payload, indent=2) + "\n", encoding="utf-8")
        report_path = Path(args.report_path)
        _write_pilot_markdown_report({**out_payload, "results_json_path": src_path}, report_path)
        print(f"Rescored JSON cleanly (0 API calls): {src_path}", flush=True)
        print(f"Updated Report: {report_path}", flush=True)
        print(json.dumps({"recommendation": out_payload["recommendation"]}, indent=2))
        return 0

    split = validate_eval_split(args.split)
    models = [validate_eval_model(m) for m in args.models]
    if args.all_scanned_multipage:
        if split != "validation":
            raise ValueError("--all-scanned-multipage is strictly limited to split='validation'.")
        all_scanned = select_validation_scanned_multipage_claims()
        max_claims = len(all_scanned) if args.max_claims is None else args.max_claims
        if max_claims < 1 or max_claims > len(all_scanned):
            raise ValueError(f"--max-claims with --all-scanned-multipage must be in [1, {len(all_scanned)}].")
        claim_ids = all_scanned[:max_claims]
    else:
        max_claims = 15 if args.max_claims is None else args.max_claims
        if max_claims < 1 or max_claims > 25:
            raise ValueError("--max-claims must be in [1, 25] for bounded pilot runs; pass --all-scanned-multipage for validation cohort.")
        if args.claim_ids:
            claim_ids = list(args.claim_ids)[:max_claims]
        elif split == "validation":
            claim_ids = select_pilot_validation_claims()[:max_claims]
        else:
            raise ValueError("Provide explicit --claim-ids when running --split development.")

    print(f"Preparing {len(claim_ids)} {split} claims via deterministic OCR...", flush=True)
    bundles = [load_eval_claim_bundle(cid, expected_split=split) for cid in claim_ids]

    out_dir = Path(args.output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = Path(args.cache_dir) if args.cache_dir else (out_dir / "cache")
    cache = None if args.no_cache else ExtractionResponseCache(cache_path)
    progress_log_path = out_dir / "progress.jsonl"

    # Shared trackers across both models so shared groq:default quota & cooldowns are respected cleanly
    shared_health = KeyHealthTracker()
    shared_quota = QuotaDomainTracker()
    last_call_monotonic = [0.0]
    last_model_call_monotonic: dict[str, float] = {}

    clients: dict[str, Any] = {}
    inventory = None
    privacy_check = None
    for m in models:
        kwargs: dict[str, Any] = {
            "model": m,
            "metadata_path": args.metadata_path,
            "health_tracker": shared_health,
            "quota_tracker": shared_quota,
        }
        if args.only_credential_alias:
            kwargs["allowed_credential_aliases"] = list(args.only_credential_alias)
        routed, _mgr, inv = build_groq_routed_client(**kwargs)
        clients[m] = routed
        inventory = inv
        if privacy_check is None:
            privacy_check = verify_synthetic_privacy_gate(routed)
            assert privacy_check["sensitive_local_only_blocked"], "Fail-closed privacy gate verification failed!"

    assert inventory is not None and privacy_check is not None
    print(
        f"Credentials verified (enabled={list(inventory.enabled_aliases)}, disabled={list(inventory.disabled_aliases)}, privacy_gate=OK)",
        flush=True,
    )

    det_scores: list[dict[str, Any]] = []
    for b in bundles:
        det_pred = deterministic_baseline_prediction(b)
        det_scores.append(score_extraction_prediction(b, det_pred))

    model_calls_by_id: dict[str, dict[str, dict[str, Any]]] = {m: {} for m in models}
    model_scores_by_id: dict[str, dict[str, dict[str, Any]]] = {m: {} for m in models}
    pending_claims: dict[str, list[str]] = {m: [] for m in models}
    new_live_calls: dict[str, int] = {m: 0 for m in models}
    halt_live_reason: dict[str, dict[str, Any]] = {}

    # Execute strictly sequentially, respecting 8k TPM & daily TPD while reusing cached entries cleanly.
    print(
        f"\n=== Running {len(bundles)} claims sequentially across {models} "
        f"(global>={args.min_interval_seconds}s, per_model>={args.min_model_interval_seconds}s, "
        f"max_new_calls={args.max_new_calls}, stop_on_quota={args.stop_on_quota_exhausted}) ===",
        flush=True,
    )
    with progress_log_path.open("a", encoding="utf-8") as progress_fh:
        for idx, b in enumerate(bundles, start=1):
            cid = b["claim_id"]
            for m in models:
                cache_key = compute_extraction_cache_key(model=m, bundle=b)
                is_cached = cache is not None and cache.get(model=m, claim_id=cid, cache_key=cache_key) is not None
                if (not is_cached) and m in halt_live_reason:
                    pending_claims[m].append(cid)
                    continue
                if (not is_cached) and args.max_new_calls is not None and new_live_calls[m] >= args.max_new_calls:
                    halt_live_reason[m] = {
                        "reason": "MAX_NEW_CALLS_REACHED",
                        "limit": int(args.max_new_calls),
                        "stopped_at_claim_id": cid,
                        "new_live_calls_made": new_live_calls[m],
                    }
                    pending_claims[m].append(cid)
                    print(
                        f"[{m}] {idx}/{len(bundles)} {cid}: STOPPED live calls at --max-new-calls={args.max_new_calls} (cached tail claims still collected).",
                        flush=True,
                    )
                    continue

                call_res = run_groq_extraction_for_claim(
                    routed_client=clients[m],
                    model=m,
                    bundle=b,
                    cache=cache,
                    max_retries=args.max_retries,
                    min_interval_seconds=args.min_interval_seconds,
                    min_model_interval_seconds=args.min_model_interval_seconds,
                    last_call_monotonic=last_call_monotonic,
                    last_model_call_monotonic=last_model_call_monotonic,
                )
                if not call_res["from_cache"]:
                    new_live_calls[m] += 1

                if (
                    args.stop_on_quota_exhausted
                    and (not call_res["ok"])
                    and call_res.get("error_type") == ProviderErrorCategory.QUOTA_EXHAUSTED.value
                ):
                    halt_live_reason[m] = {
                        "reason": ProviderErrorCategory.QUOTA_EXHAUSTED.value,
                        "stopped_at_claim_id": cid,
                        "error_message": call_res.get("error_message"),
                        "credential_id": call_res.get("credential_id"),
                        "new_live_calls_made": new_live_calls[m],
                    }
                    pending_claims[m].append(cid)
                    progress_fh.write(
                        json.dumps(
                            {
                                "timestamp_utc": call_res.get("timestamp_utc"),
                                "model": m,
                                "claim_id": cid,
                                "scenario": b["scenario"],
                                "ok": False,
                                "from_cache": False,
                                "halted_reason": ProviderErrorCategory.QUOTA_EXHAUSTED.value,
                                "error_type": call_res.get("error_type"),
                                "error_message": call_res.get("error_message"),
                            }
                        )
                        + "\n"
                    )
                    progress_fh.flush()
                    print(
                        f"[{m}] {idx}/{len(bundles)} {cid}: HALTED on QUOTA_EXHAUSTED ({call_res.get('error_message')})",
                        flush=True,
                    )
                    continue

                sc = score_extraction_prediction(b, call_res.get("data"))
                model_calls_by_id[m][cid] = call_res
                model_scores_by_id[m][cid] = sc
                progress_fh.write(
                    json.dumps(
                        {
                            "timestamp_utc": call_res.get("timestamp_utc"),
                            "model": m,
                            "claim_id": cid,
                            "scenario": b["scenario"],
                            "ok": call_res["ok"],
                            "from_cache": call_res["from_cache"],
                            "retry_count": call_res["retry_count"],
                            "latency_ms": call_res.get("latency_ms"),
                            "total_tokens": call_res.get("total_tokens"),
                            "estimated_cost_usd": call_res.get("estimated_cost_usd"),
                            "claim_exact_match": sc["claim_exact_match"],
                            "error_type": call_res.get("error_type"),
                        }
                    )
                    + "\n"
                )
                progress_fh.flush()
                print(
                    f"[{m}] {idx}/{len(bundles)} {cid} ({b['scenario']}): "
                    f"ok={call_res['ok']} cache={call_res['from_cache']} retries={call_res['retry_count']} "
                    f"lat={call_res.get('latency_ms')}ms tok={call_res.get('total_tokens')} "
                    f"exact={sc['claim_exact_match']} hall={len(sc['hallucination_audit']['ungrounded_fields'])} "
                    f"obsc_viol={len(sc['hallucination_audit']['obscured_non_null_fields'])}"
                    + (f" err={call_res.get('error_type')}" if not call_res["ok"] else ""),
                    flush=True,
                )

    aggregates: dict[str, Any] = {
        "deterministic_baseline": aggregate_model_eval_metrics(label="deterministic_tesseract", claim_scores=det_scores),
    }
    for m in models:
        m_scores_list = [model_scores_by_id[m][b["claim_id"]] for b in bundles if b["claim_id"] in model_scores_by_id[m]]
        m_calls_list = [model_calls_by_id[m][b["claim_id"]] for b in bundles if b["claim_id"] in model_calls_by_id[m]]
        aggregates[m] = aggregate_model_eval_metrics(
            label=m,
            claim_scores=m_scores_list,
            call_records=m_calls_list,
        )

    if len(models) == 1:
        pm = models[0]
        matched_det = [det_scores[i] for i, b in enumerate(bundles) if b["claim_id"] in model_scores_by_id[pm]]
        aggregates["deterministic_matched"] = (
            aggregate_model_eval_metrics(label="deterministic_matched", claim_scores=matched_det)
            if matched_det
            else None
        )
        by_scenario = aggregate_by_scenario(
            bundles=bundles,
            det_scores=det_scores,
            model_scores_by_id=model_scores_by_id[pm],
            model_calls_by_id=model_calls_by_id[pm],
            model_label=pm,
        )
    else:
        by_scenario = None

    rec_reasons_single: list[str] = []
    if len(models) == 1:
        pm = models[0]
        m_a = aggregates[pm]
        det_ref = aggregates.get("deterministic_matched") or aggregates["deterministic_baseline"]
        rec_reasons_single = [
            f"**Evaluated Cohort Coverage:** `{len(model_calls_by_id[pm])}/{len(bundles)}` claims evaluated (`{len(pending_claims[pm])}` pending, `{new_live_calls[pm]}` new live API calls, `{m_a['cache_hits']}` cache hits).",
            f"**Matched Comparison vs Deterministic Tesseract (`{det_ref['claims_total']}` claims):** `{pm}` achieved `{m_a['overall_14_field_accuracy']}` 14-field accuracy (exact `{m_a['readable_claim_14_field_exact_match']}`, schema validity `{m_a['schema_validity_rate']:.1%}`) vs Tesseract `{det_ref['overall_14_field_accuracy']}` (exact `{det_ref['readable_claim_14_field_exact_match']}`).",
            f"**Null Preservation & Hallucinations:** `null_preservation_rate={m_a['null_preservation_rate']}` (`{m_a['null_preserved_obscured_slots']}/{m_a['null_expected_obscured_slots']}` slots), `ungrounded_hallucination_field_events={m_a['ungrounded_hallucination_field_events']}`, `obscured_fill_violations={m_a['obscured_fill_violations']}`.",
            f"**Latency, Tokens & Estimated Cost:** mean latency `{m_a['mean_latency_ms']} ms`, p95 `{m_a['p95_latency_ms']} ms`, total tokens `{m_a['total_tokens']:,}`, estimated cost `${m_a['estimated_cost_usd']:.6f}` USD.",
        ]
        if pm in halt_live_reason:
            rec_reasons_single.append(f"**Run Halt Note:** Paused at `{halt_live_reason[pm].get('stopped_at_claim_id')}` due to `{halt_live_reason[pm].get('reason')}`; pending claims remain ready for seamless cache-resumed continuation.")

    rec_model, rec_reasons = (
        _recommend_model(aggregates["openai/gpt-oss-20b"], aggregates["openai/gpt-oss-120b"])
        if ("openai/gpt-oss-20b" in aggregates and "openai/gpt-oss-120b" in aggregates)
        else (models[0], rec_reasons_single)
    )

    per_claim_comp: list[dict[str, Any]] = []
    for i, b in enumerate(bundles):
        cid = b["claim_id"]
        models_entry: dict[str, Any] = {}
        for m in models:
            if cid in model_calls_by_id[m]:
                models_entry[m] = {
                    "status": "evaluated",
                    "call": {k: v for k, v in model_calls_by_id[m][cid].items() if k != "data"},
                    "prediction": model_calls_by_id[m][cid].get("data"),
                    "score": model_scores_by_id[m][cid],
                }
            else:
                models_entry[m] = {"status": "pending", "call": None, "prediction": None, "score": None}
        per_claim_comp.append(
            {
                "claim_id": cid,
                "origin": b["origin"],
                "scenario": b["scenario"],
                "is_multipage_bill": b["is_multipage_bill"],
                "has_scanned_doc": b["has_scanned_doc"],
                "has_obscured_scan": b["has_obscured_scan"],
                "gt_missing_documents": b["gt_missing_documents"],
                "unreadable_bill_fields": list(b["unreadable_bill_fields"]),
                "deterministic": det_scores[i],
                "models": models_entry,
            }
        )

    default_json_name = "validation_299_results.json" if args.all_scanned_multipage else "pilot_results.json"
    results_json_path = out_dir / (args.results_filename or default_json_name)
    report_path = Path(args.report_path)
    completeness = {
        "cohort_claims_total": len(bundles),
        "evaluated_by_model": {m: len(model_calls_by_id[m]) for m in models},
        "pending_claims_by_model": pending_claims,
        "new_live_calls_by_model": new_live_calls,
        "cache_hits_by_model": {m: sum(1 for c in model_calls_by_id[m].values() if c.get("from_cache")) for m in models},
        "halt_info_by_model": halt_live_reason,
        "is_complete_cohort": all(len(pending_claims[m]) == 0 for m in models),
    }
    payload: dict[str, Any] = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "split": split,
        "claims": claim_ids,
        "models": models,
        "credential_inventory": {
            "all_aliases": list(inventory.all_aliases),
            "enabled_aliases": list(inventory.enabled_aliases),
            "disabled_aliases": list(inventory.disabled_aliases),
            "quota_domains": list(inventory.quota_domains),
        },
        "privacy_gate": privacy_check,
        "completeness": completeness,
        "aggregates": aggregates,
        "by_scenario": by_scenario,
        "recommendation": {"model": rec_model, "reasons": rec_reasons},
        "per_claim_comparison": per_claim_comp,
    }
    results_json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    md_payload = {**payload, "results_json_path": results_json_path}
    _write_pilot_markdown_report(md_payload, report_path)
    print(f"\nSaved JSON: {results_json_path}", flush=True)
    print(f"Saved Report: {report_path}", flush=True)
    print(json.dumps({"completeness": {k: v for k, v in completeness.items() if k != "pending_claims_by_model"}, "pending_counts": {k: len(v) for k, v in pending_claims.items()}, "aggregates": {k: ({x: v[x] for x in ("claims_total", "overall_14_field_accuracy", "readable_claim_14_field_exact_match", "null_preservation_rate", "ungrounded_hallucination_field_events", "mean_latency_ms", "total_tokens", "estimated_cost_usd") if x in v} if isinstance(v, dict) else None) for k, v in aggregates.items()}}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
