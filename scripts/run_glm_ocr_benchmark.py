#!/usr/bin/env python3
"""Controlled OCR & End-to-End Pipeline Benchmark: Tesseract vs GLM-OCR (`glm-ocr:latest`).

Writes all comparison artifacts exclusively under `reports/glm_ocr/` while preserving
`reports/qwen3_8b/` and keeping all datasets and ground truth strictly read-only.

Stages:
  1. Resource probe (16 GB MacBook Air M5): measures `glm-ocr:latest`, `qwen3:8b`,
     sequential unload (`keep_alive: 0`), and brief co-residency memory via `ollama ps` + `psutil`.
  2. Independent OCR benchmark (`--run-ocr`): runs identical scanned PDFs through Tesseract
     and GLM-OCR with JSONL checkpoints, measuring CER, WER, key-token recall, structured
     field accuracy, obscured-field safety, runtime/page, failure rate, and memory.
  3. Complete pipeline benchmark (`--run-pipeline`): runs identical claims through
     (1) Tesseract + Qwen3:8B and (2) GLM-OCR + Qwen3:8B with sequential model execution.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import psutil

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
for p_ins in (REPO_ROOT, SRC_DIR):
    if str(p_ins) not in sys.path:
        sys.path.insert(0, str(p_ins))

from scripts.evaluate_pipeline import RECOMMENDED_TO_BENCHMARK_OUTCOME, compute_cer_wer  # noqa: E402
from suraksha_claim_processor.glm_ocr_adapter import (  # noqa: E402
    GlmOcrAdapter,
    GlmOcrConfig,
    unload_ollama_model,
)
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION  # noqa: E402
from suraksha_claim_processor.ingestion import (  # noqa: E402
    classify_document,
    extract_document_fields,
    extract_pdf_content,
)
from suraksha_claim_processor.llm_client import OllamaConfig  # noqa: E402
from suraksha_claim_processor.orchestrator import AgentOrchestrator  # noqa: E402

REPORTS_DIR = REPO_ROOT / "reports" / "glm_ocr"
MONITORED_FIELDS = (
    "claim_id",
    "patient_id",
    "policy_id",
    "stay_days",
    "room_rent_per_day",
    "doctor_nursing",
    "medicines",
    "consumables",
    "printed_bill_total",
    "claimed_total",
    "room_rent_limit",
    "co_payment_pct",
)
FINANCIAL_FIELDS = (
    "room_rent_per_day",
    "doctor_nursing",
    "medicines",
    "consumables",
    "printed_bill_total",
    "claimed_total",
    "room_rent_limit",
    "co_payment_pct",
)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def _ollama_ps_snapshot() -> str:
    return subprocess.run(["ollama", "ps"], capture_output=True, text=True, check=False).stdout.strip()


def _load_annotations(splits: list[str], pilot: bool = False) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for sp in splits:
        if sp == "case_study":
            p = REPO_ROOT / "data" / "case_studies" / "C-7781" / "C-7781_ground_truth.json"
            if p.exists():
                records.append(json.loads(p.read_text(encoding="utf-8")))
        else:
            for p in sorted((REPO_ROOT / "data" / "annotations" / sp).glob("*.json")):
                records.append(json.loads(p.read_text(encoding="utf-8")))

    if not pilot:
        return records

    # Balanced pilot always includes C-7781 (if in splits or prepended cleanly) plus distinct scenarios
    selected: list[dict[str, Any]] = []
    c7781 = next((r for r in records if r["claim_id"] == "C-7781"), None)
    if c7781:
        selected.append(c7781)
    target_scenarios = [
        "complete_valid",
        "room_rent_limit_exceeded",
        "missing_claim_form",
        "duplicate_bill",
        "incorrect_bill_totals",
        "policy_expired",
        "invalid_policy_number",
        "unrecognized_medical_codes",
        "suspicious_claim_patterns",
        "missing_or_unreadable_amounts",
    ]
    seen_ids = {r["claim_id"] for r in selected}
    for sc in target_scenarios:
        match = next((r for r in records if r["scenario"] == sc and r["claim_id"] not in seen_ids), None)
        if match:
            selected.append(match)
            seen_ids.add(match["claim_id"])
    return selected


def run_resource_probe(glm_cfg: GlmOcrConfig, qwen_cfg: OllamaConfig) -> dict[str, Any]:
    """Empirically measure RAM and GPU/VRAM usage on 16 GB Apple M5."""
    unload_ollama_model(glm_cfg.model, base_url=glm_cfg.base_url)
    unload_ollama_model(qwen_cfg.model, base_url=qwen_cfg.base_url)
    time.sleep(0.5)

    idle_vm = psutil.virtual_memory()._asdict()
    idle_ps = _ollama_ps_snapshot()

    # Load GLM-OCR alone on C-7781 scanned bill
    sample_pdf = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents" / "C-7781_hospital_bill.pdf"
    adapter = GlmOcrAdapter(
        GlmOcrConfig(
            base_url=glm_cfg.base_url,
            model=glm_cfg.model,
            dpi=glm_cfg.dpi,
            num_ctx=glm_cfg.num_ctx,
            num_predict=glm_cfg.num_predict,
            keep_alive="5m",
            timeout_seconds=glm_cfg.timeout_seconds,
        )
    )
    t_g0 = time.perf_counter()
    adapter.extract_pdf(sample_pdf, unload_after=False)
    glm_call_s = round(time.perf_counter() - t_g0, 2)
    glm_vm = psutil.virtual_memory()._asdict()
    glm_ps = _ollama_ps_snapshot()

    # Unload GLM-OCR before loading Qwen3:8B (sequential safe mode)
    t_ul0 = time.perf_counter()
    adapter.unload_model()
    glm_unload_s = round(time.perf_counter() - t_ul0, 2)
    after_unload_ps = _ollama_ps_snapshot()

    from suraksha_claim_processor.llm_client import OllamaClient

    q_client = OllamaClient(qwen_cfg)
    t_q0 = time.perf_counter()
    q_client.chat_json(
        claim_id="RESOURCE-PROBE",
        agent_name="probe",
        system_prompt="Return a short JSON object matching schema.",
        user_prompt='Say "ok" in ok_note.',
        schema={
            "type": "object",
            "additionalProperties": False,
            "required": ["ok_note"],
            "properties": {"ok_note": {"type": "string"}},
        },
    )
    qwen_call_s = round(time.perf_counter() - t_q0, 2)
    qwen_vm = psutil.virtual_memory()._asdict()
    qwen_ps = _ollama_ps_snapshot()

    # Co-residency test: load GLM-OCR while Qwen3:8B remains resident
    t_co0 = time.perf_counter()
    adapter.extract_pdf(sample_pdf, unload_after=False)
    co_call_s = round(time.perf_counter() - t_co0, 2)
    coresident_vm = psutil.virtual_memory()._asdict()
    coresident_ps = _ollama_ps_snapshot()

    # Leave clean unloaded state
    adapter.unload_model()
    unload_ollama_model(qwen_cfg.model, base_url=qwen_cfg.base_url)

    return {
        "total_ram_gb": round(idle_vm["total"] / (1024**3), 2),
        "idle_available_gb": round(idle_vm["available"] / (1024**3), 2),
        "idle_ollama_ps": idle_ps,
        "glm_only": {
            "sample_call_seconds": glm_call_s,
            "available_gb": round(glm_vm["available"] / (1024**3), 2),
            "used_percent": glm_vm["percent"],
            "ollama_ps": glm_ps,
        },
        "glm_unload_seconds": glm_unload_s,
        "after_glm_unload_ps": after_unload_ps,
        "qwen_only": {
            "sample_call_seconds": qwen_call_s,
            "available_gb": round(qwen_vm["available"] / (1024**3), 2),
            "used_percent": qwen_vm["percent"],
            "ollama_ps": qwen_ps,
        },
        "coresident_both_loaded": {
            "glm_call_while_qwen_loaded_seconds": co_call_s,
            "available_gb": round(coresident_vm["available"] / (1024**3), 2),
            "used_percent": coresident_vm["percent"],
            "ollama_ps": coresident_ps,
        },
    }


def _collect_scanned_docs(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for ann in claims:
        cid = ann["claim_id"]
        for d in ann["documents"]:
            if d.get("render_mode") == "scanned_pdf":
                pdf_path = (
                    REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents" / d["filename"]
                    if ann.get("is_case_study")
                    else REPO_ROOT / "data" / "generated" / ann["split"] / "claims" / cid / d["filename"]
                )
                if pdf_path.exists():
                    docs.append(
                        {
                            "claim_id": cid,
                            "split": ann["split"],
                            "scenario": ann["scenario"],
                            "filename": d["filename"],
                            "pdf_path": str(pdf_path),
                            "document_type": d["document_type"],
                            "scan_profile": d.get("scan_profile"),
                            "page_count": d.get("page_count", 1),
                            "has_intentionally_unreadable_fields": bool(d.get("has_intentionally_unreadable_fields")),
                            "printed_fields": d.get("printed_fields", {}),
                            "expected_key_tokens": d.get("expected_key_tokens", []),
                            "reference_text": d.get("reference_text", ""),
                        }
                    )
    return docs


def run_ocr_backend_benchmark(
    backend: str,
    scanned_docs: list[dict[str, Any]],
    glm_cfg: GlmOcrConfig,
    checkpoint_path: Path,
    resume: bool = False,
) -> list[dict[str, Any]]:
    done: dict[str, dict[str, Any]] = {}
    if resume and checkpoint_path.exists():
        for ln in checkpoint_path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                rec = json.loads(ln)
                done[rec["filename"]] = rec
    elif not resume and checkpoint_path.exists():
        checkpoint_path.unlink()

    adapter: GlmOcrAdapter | None = None
    if backend == "glm_ocr":
        # Keep GLM-OCR loaded during OCR-only scan batch, unload cleanly at end
        batch_cfg = GlmOcrConfig(
            base_url=glm_cfg.base_url,
            model=glm_cfg.model,
            prompt=glm_cfg.prompt,
            dpi=glm_cfg.dpi,
            image_format=glm_cfg.image_format,
            preprocess_scan=glm_cfg.preprocess_scan,
            num_ctx=glm_cfg.num_ctx,
            num_predict=glm_cfg.num_predict,
            temperature=glm_cfg.temperature,
            keep_alive="5m",
            timeout_seconds=glm_cfg.timeout_seconds,
            max_technical_retries=glm_cfg.max_technical_retries,
        )
        adapter = GlmOcrAdapter(batch_cfg, log_path=REPORTS_DIR / "glm_ocr_page_log.jsonl")

    results: list[dict[str, Any]] = []
    for idx, doc_meta in enumerate(scanned_docs, 1):
        fname = doc_meta["filename"]
        if fname in done:
            results.append(done[fname])
            continue

        t0 = time.perf_counter()
        raw = extract_pdf_content(doc_meta["pdf_path"], ocr_backend=backend, glm_ocr_adapter=adapter)
        wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        ok = raw.get("ocr_error") is None
        cls = classify_document(raw["text"], filename=fname)
        parsed = extract_document_fields(raw, cls["document_type"])

        cer, wer = compute_cer_wer(doc_meta["reference_text"], raw["text"])
        ext_low = raw["text"].lower()
        ext_nocomma = ext_low.replace(",", "")
        tokens = doc_meta["expected_key_tokens"]
        tok_hits = sum(
            1 for tok in tokens if tok.lower() in ext_low or (tok.isdigit() and tok in ext_nocomma)
        )
        tok_recall = round(tok_hits / len(tokens), 4) if tokens else 1.0

        pf = doc_meta["printed_fields"]
        field_results: dict[str, dict[str, Any]] = {}
        unreadable_doc = doc_meta["has_intentionally_unreadable_fields"]
        if unreadable_doc:
            # On obscured_amounts_scan, track which monetary fields were safely null vs wrongly guessed
            for fld in ("room_rent_per_day", "doctor_nursing", "medicines", "consumables", "printed_bill_total"):
                if fld in pf:
                    pv = parsed["fields"].get(fld)
                    gv = pf[fld]
                    exact = pv is not None and abs(float(pv) - float(gv)) <= 1.0
                    field_results[fld] = {
                        "expected": gv,
                        "predicted": pv,
                        "missing_detected": pv is None,
                        "exact_match": exact,
                        "wrong_guess": pv is not None and not exact,
                    }
        else:
            for fld in MONITORED_FIELDS:
                if fld in pf:
                    pv = parsed["fields"].get(fld)
                    gv = pf[fld]
                    if isinstance(gv, (int, float)):
                        exact = pv is not None and abs(float(pv) - float(gv)) <= 1.0
                    else:
                        exact = pv is not None and str(pv).lower() == str(gv).lower()
                    field_results[fld] = {
                        "expected": gv,
                        "predicted": pv,
                        "missing_detected": pv is None,
                        "exact_match": exact,
                        "wrong_guess": False,
                    }

        row = {
            "backend": backend,
            "claim_id": doc_meta["claim_id"],
            "split": doc_meta["split"],
            "scenario": doc_meta["scenario"],
            "filename": fname,
            "document_type": doc_meta["document_type"],
            "pred_type": cls["document_type"],
            "classification_correct": cls["document_type"] == doc_meta["document_type"],
            "scan_profile": doc_meta["scan_profile"],
            "page_count": raw.get("page_count", 1),
            "unreadable_ground_truth": unreadable_doc,
            "ok": ok,
            "ocr_error": raw.get("ocr_error"),
            "latency_ms": wall_ms,
            "latency_per_page_ms": round(wall_ms / max(1, raw.get("page_count", 1)), 2),
            "ocr_confidence": raw.get("ocr_confidence"),
            "prompt_tokens": raw.get("ocr_prompt_tokens"),
            "eval_tokens": raw.get("ocr_eval_tokens"),
            "technical_retries": raw.get("ocr_technical_retries", 0),
            "cer": cer,
            "wer": wer,
            "key_token_recall": tok_recall,
            "field_results": field_results,
            "rss_mb": round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2),
        }
        results.append(row)
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        with open(checkpoint_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

        print(
            f"[OCR:{backend}] ({idx}/{len(scanned_docs)}) {fname} [{doc_meta['scan_profile']}] "
            f"ok={ok} cer={cer} wer={wer} ms={wall_ms}",
            flush=True,
        )

    if adapter is not None:
        adapter.unload_model()
    return results


def aggregate_ocr_metrics(backend: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    total_pages = sum(r["page_count"] for r in rows)
    readable_rows = [r for r in rows if not r["unreadable_ground_truth"]]
    obscured_rows = [r for r in rows if r["unreadable_ground_truth"]]

    lats = [r["latency_ms"] for r in rows]
    page_lats = [r["latency_per_page_ms"] for r in rows]
    rss_vals = [r["rss_mb"] for r in rows]

    by_profile: dict[str, list[dict[str, Any]]] = defaultdict(list)
    field_tot: Counter[str] = Counter()
    field_hit: Counter[str] = Counter()
    field_miss: Counter[str] = Counter()
    fin_tot = 0
    fin_hit = 0

    for r in readable_rows:
        by_profile[r["scan_profile"]].append(r)
        for fld, fr in r["field_results"].items():
            field_tot[fld] += 1
            if fr["exact_match"]:
                field_hit[fld] += 1
            if fr["missing_detected"]:
                field_miss[fld] += 1
            if fld in FINANCIAL_FIELDS:
                fin_tot += 1
                if fr["exact_match"]:
                    fin_hit += 1

    obs_total_flds = sum(len(r["field_results"]) for r in obscured_rows)
    obs_missing_detected = sum(
        1 for r in obscured_rows for fr in r["field_results"].values() if fr["missing_detected"]
    )
    obs_wrong_guesses = sum(
        1 for r in obscured_rows for fr in r["field_results"].values() if fr["wrong_guess"]
    )

    profile_summary = {}
    for prof, items in sorted(by_profile.items()):
        p_tot = sum(len(i["field_results"]) for i in items)
        p_hit = sum(1 for i in items for fr in i["field_results"].values() if fr["exact_match"])
        profile_summary[prof] = {
            "documents": len(items),
            "mean_cer": round(sum(i["cer"] for i in items) / len(items), 4),
            "mean_wer": round(sum(i["wer"] for i in items) / len(items), 4),
            "mean_key_token_recall": round(sum(i["key_token_recall"] for i in items) / len(items), 4),
            "field_accuracy": round(p_hit / max(1, p_tot), 4),
            "mean_latency_ms": round(sum(i["latency_ms"] for i in items) / len(items), 2),
        }

    return {
        "backend": backend,
        "scanned_documents": n,
        "scanned_pages": total_pages,
        "readable_documents_for_cer_wer": len(readable_rows),
        "obscured_documents_excluded_from_cer_wer": len(obscured_rows),
        "failure_count": sum(1 for r in rows if not r["ok"]),
        "failure_rate": round(sum(1 for r in rows if not r["ok"]) / max(1, n), 4),
        "classification_accuracy_on_scans": round(sum(1 for r in rows if r["classification_correct"]) / max(1, n), 4),
        "mean_cer_readable": round(sum(r["cer"] for r in readable_rows) / max(1, len(readable_rows)), 4),
        "median_cer_readable": round(statistics.median(r["cer"] for r in readable_rows), 4) if readable_rows else None,
        "mean_wer_readable": round(sum(r["wer"] for r in readable_rows) / max(1, len(readable_rows)), 4),
        "median_wer_readable": round(statistics.median(r["wer"] for r in readable_rows), 4) if readable_rows else None,
        "mean_key_token_recall_readable": round(sum(r["key_token_recall"] for r in readable_rows) / max(1, len(readable_rows)), 4),
        "all_monitored_field_accuracy": round(sum(field_hit.values()) / max(1, sum(field_tot.values())), 4),
        "financial_field_accuracy": round(fin_hit / max(1, fin_tot), 4),
        "missing_field_rate_on_readable_scans": round(sum(field_miss.values()) / max(1, sum(field_tot.values())), 4),
        "obscured_scan_detection": {
            "obscured_fields_evaluated": obs_total_flds,
            "missing_flagged_null_count": obs_missing_detected,
            "wrong_hallucinated_guess_count": obs_wrong_guesses,
            "obscured_missing_detection_rate": round(obs_missing_detected / max(1, obs_total_flds), 4) if obs_total_flds else None,
        },
        "field_accuracy_by_field": {
            fld: round(field_hit[fld] / field_tot[fld], 4) for fld in sorted(field_tot.keys())
        },
        "by_scan_profile": profile_summary,
        "total_processing_seconds": round(sum(lats) / 1000.0, 2),
        "runtime_per_page_mean_ms": round(statistics.mean(page_lats), 2) if page_lats else None,
        "runtime_per_page_median_ms": round(statistics.median(page_lats), 2) if page_lats else None,
        "runtime_per_page_p95_ms": _percentile(page_lats, 95),
        "peak_process_rss_mb": max(rss_vals) if rss_vals else None,
    }


def run_pipeline_comparison(
    ocr_backend: str,
    claims: list[dict[str, Any]],
    glm_cfg: GlmOcrConfig,
    qwen_cfg: OllamaConfig,
    checkpoint_path: Path,
    resume: bool = False,
) -> list[dict[str, Any]]:
    done: dict[str, dict[str, Any]] = {}
    if resume and checkpoint_path.exists():
        for ln in checkpoint_path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                rec = json.loads(ln)
                done[rec["claim_id"]] = rec
    elif not resume and checkpoint_path.exists():
        checkpoint_path.unlink()

    # Keep sequential unload active so GLM-OCR and Qwen3:8B never stress 16 GB RAM
    orch = AgentOrchestrator(
        mode="qwen_full_agent_pipeline",
        ollama_config=qwen_cfg,
        max_replans=2,
        ocr_backend=ocr_backend,
        glm_ocr_config=glm_cfg,
        glm_ocr_log_path=REPORTS_DIR / "pipeline_glm_ocr_log.jsonl" if ocr_backend != "tesseract" else None,
        model_log_path=REPORTS_DIR / f"pipeline_qwen_log_{ocr_backend}.jsonl",
        unload_models_between_stages=(ocr_backend != "tesseract"),
    )

    rows: list[dict[str, Any]] = []
    for idx, ann in enumerate(claims, 1):
        cid = ann["claim_id"]
        if cid in done:
            rows.append(done[cid])
            continue
        doc_dir = (
            REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
            if ann.get("is_case_study")
            else REPO_ROOT / "data" / "generated" / ann["split"] / "claims" / cid
        )
        t0 = time.perf_counter()
        pred = orch.process_claim(cid, doc_dir)
        wall_s = round(time.perf_counter() - t0, 2)

        gt_out = ann["ground_truth_outcome"]
        gt_fin = ann["financial_reconciliation"]
        mapped_rec = RECOMMENDED_TO_BENCHMARK_OUTCOME.get(pred["recommended_action"], pred["recommended_action"])
        outcome_match = mapped_rec == gt_out["expected_outcome"]
        payout_err = round(abs(float(pred["provisional_payout"]) - float(gt_fin["expected_payout"])), 2)
        payout_exact = payout_err <= 1.0

        # Check Qwen document extraction field match
        task1 = pred.get("task_outputs", {}).get("TASK-001", {})
        q_hits = 0
        q_tot = 0
        if "qwen_document_interpretation" in task1 and task1["qwen_document_interpretation"].get("ok"):
            qf = task1["qwen_document_interpretation"]["llm_interpretation"]["extracted_fields"]
            gt_b = ann["billing"]
            if not any(d.get("has_intentionally_unreadable_fields") for d in ann["documents"]) and not ann["missing_documents"]:
                for gv, qv in (
                    (ann["admission"]["stay_days"], qf.get("stay_days")),
                    (gt_b["room_rent_per_day"], qf.get("room_rent_per_day")),
                    (gt_b["doctor_nursing"], qf.get("doctor_nursing")),
                    (gt_b["medicines"], qf.get("medicines")),
                    (gt_b["consumables"], qf.get("consumables")),
                    (cid, qf.get("claim_id")),
                ):
                    q_tot += 1
                    if isinstance(gv, (int, float)):
                        if qv is not None and abs(float(qv) - float(gv)) <= 1.0:
                            q_hits += 1
                    elif str(qv).upper() == str(gv).upper():
                        q_hits += 1

        row = {
            "ocr_backend": ocr_backend,
            "claim_id": cid,
            "split": ann["split"],
            "scenario": ann["scenario"],
            "planner_valid": pred["planner_valid"],
            "workflow_status": pred["workflow_status"],
            "final_decision": pred["final_decision"],
            "recommended_action": pred["recommended_action"],
            "gt_outcome": gt_out["expected_outcome"],
            "outcome_match": outcome_match,
            "provisional_payout": pred["provisional_payout"],
            "gt_payout": gt_fin["expected_payout"],
            "payout_abs_err": payout_err,
            "payout_exact": payout_exact,
            "replan_count": pred["replan_count"],
            "qwen_field_hits": q_hits,
            "qwen_field_total": q_tot,
            "agent_timings_ms": pred["agent_timings_ms"],
            "wall_clock_seconds": wall_s,
            "ocr_errors": (pred.get("ocr_telemetry") or {}).get("ocr_errors", []),
            "validation_failures": pred.get("validation_failures", []),
            "model_calls": len(pred.get("model_call_telemetry", [])),
            "rss_mb": round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2),
        }
        rows.append(row)
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        with open(checkpoint_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

        print(
            f"[PIPE:{ocr_backend}+Qwen3:8B] ({idx}/{len(claims)}) {cid} [{ann['scenario']}] -> "
            f"rec={row['recommended_action']} match={outcome_match} payout={row['provisional_payout']} "
            f"({wall_s:.1f}s)",
            flush=True,
        )

    unload_ollama_model(glm_cfg.model, base_url=glm_cfg.base_url)
    unload_ollama_model(qwen_cfg.model, base_url=qwen_cfg.base_url)
    return rows


def write_glm_ocr_reports(
    *,
    env_meta: dict[str, Any],
    resource_probe: dict[str, Any] | None,
    ocr_rows_by_backend: dict[str, list[dict[str, Any]]],
    ocr_metrics_by_backend: dict[str, dict[str, Any]],
    pipe_rows_by_backend: dict[str, list[dict[str, Any]]],
    splits: list[str],
    pilot: bool,
    commands_run: list[str],
) -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    # 1. configuration.json
    (REPORTS_DIR / "configuration.json").write_text(
        json.dumps(
            {
                "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "commands_executed": commands_run,
                "splits": splits,
                "pilot_mode": pilot,
                "environment": env_meta,
                "resource_probe_16gb_m5": resource_probe,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # 2. ocr_metrics.json
    pipe_metrics = {}
    for b, rows in pipe_rows_by_backend.items():
        n = len(rows)
        qf_tot = sum(r["qwen_field_total"] for r in rows)
        qf_hit = sum(r["qwen_field_hits"] for r in rows)
        pipe_metrics[b] = {
            "ocr_backend": b,
            "claims_evaluated": n,
            "outcome_accuracy": round(sum(1 for r in rows if r["outcome_match"]) / max(1, n), 4),
            "payout_exact_accuracy": round(sum(1 for r in rows if r["payout_exact"]) / max(1, n), 4),
            "payout_mae_inr": round(sum(r["payout_abs_err"] for r in rows) / max(1, n), 2),
            "qwen_field_extraction_accuracy": round(qf_hit / max(1, qf_tot), 4) if qf_tot else None,
            "all_pending_human_decision": all(r["workflow_status"] == WORKFLOW_PENDING_HUMAN_DECISION for r in rows),
            "autonomous_rejections": sum(1 for r in rows if r["workflow_status"] == "REJECTED" or r["final_decision"] == "REJECTED"),
            "mean_wall_seconds_per_claim": round(statistics.mean(r["wall_clock_seconds"] for r in rows), 2) if rows else None,
            "mean_ocr_ms_per_claim": round(statistics.mean(r["agent_timings_ms"].get("pdf_ocr_ingestion_ms", 0.0) for r in rows), 2) if rows else None,
            "peak_rss_mb": max((r["rss_mb"] for r in rows), default=None),
        }

    (REPORTS_DIR / "ocr_metrics.json").write_text(
        json.dumps(
            {
                "ocr_benchmarks": ocr_metrics_by_backend,
                "pipeline_comparisons": pipe_metrics,
                "resource_probe": resource_probe,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # 3. ocr_field_accuracy.csv
    with open(REPORTS_DIR / "ocr_field_accuracy.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "backend", "filename", "claim_id", "split", "scan_profile", "document_type",
                "pred_type", "classification_correct", "unreadable_ground_truth", "ok",
                "cer", "wer", "key_token_recall", "fields_checked", "fields_exact",
                "fields_missing", "latency_ms", "latency_per_page_ms", "ocr_confidence", "rss_mb",
            ],
        )
        writer.writeheader()
        for backend, rows in ocr_rows_by_backend.items():
            for r in rows:
                fr = r["field_results"]
                writer.writerow(
                    {
                        "backend": backend,
                        "filename": r["filename"],
                        "claim_id": r["claim_id"],
                        "split": r["split"],
                        "scan_profile": r["scan_profile"],
                        "document_type": r["document_type"],
                        "pred_type": r["pred_type"],
                        "classification_correct": r["classification_correct"],
                        "unreadable_ground_truth": r["unreadable_ground_truth"],
                        "ok": r["ok"],
                        "cer": r["cer"],
                        "wer": r["wer"],
                        "key_token_recall": r["key_token_recall"],
                        "fields_checked": len(fr),
                        "fields_exact": sum(1 for v in fr.values() if v["exact_match"]),
                        "fields_missing": sum(1 for v in fr.values() if v["missing_detected"]),
                        "latency_ms": r["latency_ms"],
                        "latency_per_page_ms": r["latency_per_page_ms"],
                        "ocr_confidence": r["ocr_confidence"],
                        "rss_mb": r["rss_mb"],
                    }
                )

    # 4. ocr_benchmark.md
    t_m = ocr_metrics_by_backend.get("tesseract", {})
    g_m = ocr_metrics_by_backend.get("glm_ocr", {})
    ocr_splits_actual = sorted({r["split"] for rows in ocr_rows_by_backend.values() for r in rows})
    md_ocr = [
        "# OCR Benchmark: Tesseract vs GLM-OCR (`glm-ocr:latest`)",
        "",
        f"- **Evaluated OCR Splits:** `{ocr_splits_actual}` ({t_m.get('scanned_documents', 0)} scanned PDFs per backend)",
        f"- **Model audited:** `glm-ocr:latest` (`dpi={env_meta['glm_ocr_config']['dpi']}`, `num_ctx={env_meta['glm_ocr_config']['num_ctx']}`, `preprocess_scan={env_meta['glm_ocr_config']['preprocess_scan']}`)",
        "",
        "## Ground-Truth & Measurement Limitations",
        "- Synthetic ground truth (`reference_text`) puts some label-value pairs across two lines (`Label:\\nValue`), whereas GLM-OCR sometimes keeps `Label: Value` on one line (`compute_cer_wer` normalizes whitespace so line breaks do not penalize CER/WER, while skipped header banners or em-dashes still count honestly toward CER/WER).",
        "- For `obscured_amounts_scan` (`has_intentionally_unreadable_fields=True`), `reference_text` still contains the underlying un-obscured template numbers; therefore CER/WER is measured strictly on legible scans and obscured scans are evaluated separately for safe missing/null detection without hallucination.",
        "- `glm-ocr:latest` via Ollama `/api/chat` returns `logprobs: False` and no per-word confidence scores (`ocr_confidence=None`).",
        "",
        "## Side-by-Side OCR Metrics (Identical Scanned PDFs)",
        "",
        "| Metric | Tesseract | GLM-OCR (`glm-ocr:latest`) |",
        "|---|---:|---:|",
        f"| Scanned documents evaluated | {t_m.get('scanned_documents', 'N/A')} | {g_m.get('scanned_documents', 'N/A')} |",
        f"| Scanned pages evaluated | {t_m.get('scanned_pages', 'N/A')} | {g_m.get('scanned_pages', 'N/A')} |",
        f"| Failure rate | {t_m.get('failure_rate', 'N/A')} | {g_m.get('failure_rate', 'N/A')} |",
        f"| Scan doc classification accuracy | {t_m.get('classification_accuracy_on_scans', 'N/A')} | {g_m.get('classification_accuracy_on_scans', 'N/A')} |",
        f"| Mean CER (readable scans) | {t_m.get('mean_cer_readable', 'N/A')} | {g_m.get('mean_cer_readable', 'N/A')} |",
        f"| Median CER (readable scans) | {t_m.get('median_cer_readable', 'N/A')} | {g_m.get('median_cer_readable', 'N/A')} |",
        f"| Mean WER (readable scans) | {t_m.get('mean_wer_readable', 'N/A')} | {g_m.get('mean_wer_readable', 'N/A')} |",
        f"| Median WER (readable scans) | {t_m.get('median_wer_readable', 'N/A')} | {g_m.get('median_wer_readable', 'N/A')} |",
        f"| Key-token recall (readable scans) | {t_m.get('mean_key_token_recall_readable', 'N/A')} | {g_m.get('mean_key_token_recall_readable', 'N/A')} |",
        f"| Financial field extraction accuracy | {t_m.get('financial_field_accuracy', 'N/A')} | {g_m.get('financial_field_accuracy', 'N/A')} |",
        f"| All monitored fields accuracy | {t_m.get('all_monitored_field_accuracy', 'N/A')} | {g_m.get('all_monitored_field_accuracy', 'N/A')} |",
        f"| Missing-field rate (readable scans) | {t_m.get('missing_field_rate_on_readable_scans', 'N/A')} | {g_m.get('missing_field_rate_on_readable_scans', 'N/A')} |",
        f"| Obscured-field safe null rate | {(t_m.get('obscured_scan_detection') or {}).get('obscured_missing_detection_rate', 'N/A')} | {(g_m.get('obscured_scan_detection') or {}).get('obscured_missing_detection_rate', 'N/A')} |",
        f"| Mean runtime per page (ms) | {t_m.get('runtime_per_page_mean_ms', 'N/A')} | {g_m.get('runtime_per_page_mean_ms', 'N/A')} |",
        f"| p95 runtime per page (ms) | {t_m.get('runtime_per_page_p95_ms', 'N/A')} | {g_m.get('runtime_per_page_p95_ms', 'N/A')} |",
        f"| Total OCR time (s) | {t_m.get('total_processing_seconds', 'N/A')} | {g_m.get('total_processing_seconds', 'N/A')} |",
        f"| Peak Python RSS (MB) | {t_m.get('peak_process_rss_mb', 'N/A')} | {g_m.get('peak_process_rss_mb', 'N/A')} |",
        "",
        "## Per-Scan-Profile Breakdown",
        "",
        "| Backend | Scan Profile | Docs | Mean CER | Mean WER | Key Token Recall | Field Acc | Mean ms/doc |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for b_name, m in ocr_metrics_by_backend.items():
        for prof, p_st in (m.get("by_scan_profile") or {}).items():
            md_ocr.append(
                f"| `{b_name}` | `{prof}` | {p_st['documents']} | {p_st['mean_cer']} | {p_st['mean_wer']} | "
                f"{p_st['mean_key_token_recall']} | {p_st['field_accuracy']} | {p_st['mean_latency_ms']} |"
            )
    (REPORTS_DIR / "ocr_benchmark.md").write_text("\n".join(md_ocr) + "\n", encoding="utf-8")

    # 5. pipeline_comparison.md
    tp = pipe_metrics.get("tesseract", {})
    gp = pipe_metrics.get("glm_ocr", {})
    pipe_splits_actual = sorted({r["split"] for rows in pipe_rows_by_backend.values() for r in rows})
    md_pipe = [
        "# End-to-End Pipeline Comparison: Tesseract + Qwen3:8B vs GLM-OCR + Qwen3:8B",
        "",
        f"- **Evaluated Pipeline Splits:** `{pipe_splits_actual}` (`pilot={pilot}`)",
        f"- **Sequential Model Unload Enabled for GLM-OCR:** `True` (`unload_models_between_stages=True`)",
        "",
        "| Metric | Tesseract + Qwen3:8B | GLM-OCR + Qwen3:8B |",
        "|---|---:|---:|",
        f"| Claims evaluated | {tp.get('claims_evaluated', 'N/A')} | {gp.get('claims_evaluated', 'N/A')} |",
        f"| Recommended outcome accuracy | {tp.get('outcome_accuracy', 'N/A')} | {gp.get('outcome_accuracy', 'N/A')} |",
        f"| Payout exact-match accuracy | {tp.get('payout_exact_accuracy', 'N/A')} | {gp.get('payout_exact_accuracy', 'N/A')} |",
        f"| Payout MAE (INR) | {tp.get('payout_mae_inr', 'N/A')} | {gp.get('payout_mae_inr', 'N/A')} |",
        f"| Qwen document field accuracy | {tp.get('qwen_field_extraction_accuracy', 'N/A')} | {gp.get('qwen_field_extraction_accuracy', 'N/A')} |",
        f"| All `PENDING_HUMAN_DECISION` | {tp.get('all_pending_human_decision', 'N/A')} | {gp.get('all_pending_human_decision', 'N/A')} |",
        f"| Autonomous rejections | {tp.get('autonomous_rejections', 'N/A')} | {gp.get('autonomous_rejections', 'N/A')} |",
        f"| Mean OCR ms per claim | {tp.get('mean_ocr_ms_per_claim', 'N/A')} | {gp.get('mean_ocr_ms_per_claim', 'N/A')} |",
        f"| Mean total wall s per claim | {tp.get('mean_wall_seconds_per_claim', 'N/A')} | {gp.get('mean_wall_seconds_per_claim', 'N/A')} |",
        f"| Peak Python RSS (MB) | {tp.get('peak_rss_mb', 'N/A')} | {gp.get('peak_rss_mb', 'N/A')} |",
        "",
        "## Per-Claim Comparison",
        "",
        "| Claim | Scenario | Tess Outcome / Payout (s) | GLM-OCR Outcome / Payout (s) |",
        "|---|---|---|---|",
    ]
    tess_by_cid = {r["claim_id"]: r for r in pipe_rows_by_backend.get("tesseract", [])}
    glm_by_cid = {r["claim_id"]: r for r in pipe_rows_by_backend.get("glm_ocr", [])}
    for cid in sorted(set(tess_by_cid) | set(glm_by_cid)):
        tr = tess_by_cid.get(cid)
        gr = glm_by_cid.get(cid)
        sc = (tr or gr)["scenario"]
        t_str = f"{tr['recommended_action']} / INR {tr['provisional_payout']} ({tr['wall_clock_seconds']}s, match={tr['outcome_match']})" if tr else "N/A"
        g_str = f"{gr['recommended_action']} / INR {gr['provisional_payout']} ({gr['wall_clock_seconds']}s, match={gr['outcome_match']})" if gr else "N/A"
        md_pipe.append(f"| `{cid}` | `{sc}` | {t_str} | {g_str} |")
    md_pipe.append("")
    if resource_probe:
        md_pipe.extend(
            [
                "## 16 GB Unified Memory Resource Probe",
                f"- Total system RAM: `{resource_probe['total_ram_gb']} GB` | Idle available: `{resource_probe['idle_available_gb']} GB`",
                f"- `glm-ocr:latest` alone: available `{resource_probe['glm_only']['available_gb']} GB` (`used={resource_probe['glm_only']['used_percent']}%`)",
                f"- `glm-ocr` unload (`keep_alive=0`): `{resource_probe['glm_unload_seconds']}s`",
                f"- `qwen3:8b` alone: available `{resource_probe['qwen_only']['available_gb']} GB` (`used={resource_probe['qwen_only']['used_percent']}%`)",
                f"- Both co-resident: available `{resource_probe['coresident_both_loaded']['available_gb']} GB` (`used={resource_probe['coresident_both_loaded']['used_percent']}%`), `ollama ps`:",
                "",
                "```text",
                resource_probe["coresident_both_loaded"]["ollama_ps"],
                "```",
                "",
            ]
        )
    (REPORTS_DIR / "pipeline_comparison.md").write_text("\n".join(md_pipe) + "\n", encoding="utf-8")

    # 6. failure_analysis.md
    fail_lines = ["# GLM-OCR & Pipeline Failure Analysis", ""]
    for b, rows in ocr_rows_by_backend.items():
        misses = [
            r for r in rows
            if (not r["ok"]) or (not r["classification_correct"]) or any(
                (not fr["exact_match"]) for fr in r["field_results"].values() if not r["unreadable_ground_truth"]
            )
        ]
        fail_lines.append(f"## OCR Backend `{b}`: {len(misses)} / {len(rows)} scans had OCR/field misses")
        for r in misses[:30]:
            bad_f = [k for k, v in r["field_results"].items() if not v["exact_match"]]
            fail_lines.append(
                f"- `{r['filename']}` (`{r['scan_profile']}`): ok={r['ok']} cer={r['cer']} wer={r['wer']} cls_ok={r['classification_correct']} missed_fields={bad_f} err={r['ocr_error']}"
            )
        fail_lines.append("")
    for b, rows in pipe_rows_by_backend.items():
        bad = [r for r in rows if not r["outcome_match"] or not r["payout_exact"] or r["ocr_errors"]]
        fail_lines.append(f"## Pipeline `{b} + Qwen3:8B`: {len(bad)} / {len(rows)} claims flagged")
        for r in bad[:20]:
            fail_lines.append(
                f"- `{r['claim_id']}` (`{r['scenario']}`): rec=`{r['recommended_action']}` gt=`{r['gt_outcome']}` "
                f"payout={r['provisional_payout']} (gt={r['gt_payout']}) ocr_err={r['ocr_errors']} reasons={r['validation_failures']}"
            )
        fail_lines.append("")
    (REPORTS_DIR / "failure_analysis.md").write_text("\n".join(fail_lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark Tesseract vs GLM-OCR independently and in full Qwen pipeline.")
    parser.add_argument("--splits", nargs="+", default=["case_study", "validation", "test"])
    parser.add_argument("--pilot", action="store_true", help="Run balanced 11-claim pilot (C-7781 + 10 scenarios)")
    parser.add_argument("--run-ocr", action="store_true", help="Benchmark Tesseract vs GLM-OCR on scanned PDFs")
    parser.add_argument("--run-pipeline", action="store_true", help="Benchmark full Tesseract+Qwen vs GLM-OCR+Qwen pipelines")
    parser.add_argument("--resource-probe", action="store_true", help="Measure 16 GB RAM and ollama ps behavior")
    parser.add_argument("--resume", action="store_true", help="Resume from checkpoints in reports/glm_ocr/")
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args()

    if not args.run_ocr and not args.run_pipeline and not args.resource_probe:
        args.run_ocr = True
        args.run_pipeline = True
        args.resource_probe = True

    glm_cfg = GlmOcrConfig(dpi=args.dpi, num_ctx=8192, num_predict=2048, timeout_seconds=args.timeout)
    qwen_cfg = OllamaConfig(timeout_seconds=args.timeout, num_ctx=6144, num_predict=1024, think=False)
    claims = _load_annotations(args.splits, pilot=args.pilot)
    scanned_docs = _collect_scanned_docs(claims)

    env_meta = {
        "os": platform.platform(),
        "cpu_cores": os.cpu_count(),
        "ollama_version": subprocess.run(["ollama", "--version"], capture_output=True, text=True, check=False).stdout.strip(),
        "glm_ocr_config": glm_cfg.to_dict(),
        "qwen_config": qwen_cfg.to_dict(),
        "claims_selected": len(claims),
        "scanned_pdfs_selected": len(scanned_docs),
    }

    cfg_path = REPORTS_DIR / "configuration.json"
    if args.resource_probe:
        resource_probe = run_resource_probe(glm_cfg, qwen_cfg)
    elif cfg_path.exists():
        resource_probe = json.loads(cfg_path.read_text(encoding="utf-8")).get("resource_probe_16gb_m5")
    else:
        resource_probe = None

    ocr_rows_by_backend: dict[str, list[dict[str, Any]]] = {}
    ocr_metrics_by_backend: dict[str, dict[str, Any]] = {}
    for b in ("tesseract", "glm_ocr"):
        ckpt = REPORTS_DIR / f"checkpoint_ocr_{b}.jsonl"
        if args.run_ocr:
            rows = run_ocr_backend_benchmark(b, scanned_docs, glm_cfg, ckpt, resume=args.resume)
        elif ckpt.exists():
            rows = [json.loads(ln) for ln in ckpt.read_text(encoding="utf-8").splitlines() if ln.strip()]
        else:
            rows = []
        if rows:
            ocr_rows_by_backend[b] = rows
            ocr_metrics_by_backend[b] = aggregate_ocr_metrics(b, rows)

    pipe_rows_by_backend: dict[str, list[dict[str, Any]]] = {}
    for b in ("tesseract", "glm_ocr"):
        ckpt = REPORTS_DIR / f"checkpoint_pipe_{b}.jsonl"
        if args.run_pipeline:
            pipe_rows_by_backend[b] = run_pipeline_comparison(
                b, claims, glm_cfg, qwen_cfg, ckpt, resume=args.resume
            )
        elif ckpt.exists():
            pipe_rows = [json.loads(ln) for ln in ckpt.read_text(encoding="utf-8").splitlines() if ln.strip()]
            if pipe_rows:
                pipe_rows_by_backend[b] = pipe_rows

    write_glm_ocr_reports(
        env_meta=env_meta,
        resource_probe=resource_probe,
        ocr_rows_by_backend=ocr_rows_by_backend,
        ocr_metrics_by_backend=ocr_metrics_by_backend,
        pipe_rows_by_backend=pipe_rows_by_backend,
        splits=args.splits,
        pilot=args.pilot,
        commands_run=[" ".join(sys.argv)],
    )
    print(json.dumps({"ocr": ocr_metrics_by_backend, "resource_probe": resource_probe}, indent=2))


if __name__ == "__main__":
    main()
