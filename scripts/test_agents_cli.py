#!/usr/bin/env python3
"""Interactive per-agent verification CLI with timing, token, accuracy, and ETA stats.

Run any agent individually (or all sequentially) on C-7781 or any dataset claim/scenario:
  uv run python scripts/test_agents_cli.py --agent planner --claim C-7781
  uv run python scripts/test_agents_cli.py --agent document --scenario missing_claim_form
  uv run python scripts/test_agents_cli.py --agent policy --scenario policy_expired
  uv run python scripts/test_agents_cli.py --agent medical --scenario unrecognized_medical_codes
  uv run python scripts/test_agents_cli.py --agent fraud --scenario suspicious_claim_patterns
  uv run python scripts/test_agents_cli.py --agent payout --claim C-7781
  uv run python scripts/test_agents_cli.py --agent all --claim C-7781
  uv run python scripts/test_agents_cli.py --agent orchestrator --claim C-7781
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suraksha_claim_processor.document_executor import DocumentExtractionExecutor
from suraksha_claim_processor.executors import (
    MedicalCodeCheckExecutor,
    PayoutCalculatorExecutor,
    PolicyCheckExecutor,
)
from suraksha_claim_processor.glm_ocr_adapter import GlmOcrConfig
from suraksha_claim_processor.ingestion import SUPPORTED_OCR_BACKENDS, ingest_claim_package
from suraksha_claim_processor.llm_client import OllamaClient, OllamaConfig
from suraksha_claim_processor.orchestrator import AgentOrchestrator
from suraksha_claim_processor.qwen_agents import (
    QwenDocumentExtractionAgent,
    QwenFraudAssessmentAgent,
    QwenMedicalCodeCheckAgent,
    QwenPlannerAgent,
    QwenPolicyCheckAgent,
)

AGENT_CHOICES = ("planner", "document", "policy", "medical", "fraud", "payout", "orchestrator", "all")

# Baseline measured estimates (seconds/claim on Apple M5 GPU) before live calls complete
ESTIMATED_SECONDS = {
    "planner": "~22-30s",
    "document": "~40-58s",
    "policy": "~8-22s",
    "medical": "~10-16s",
    "fraud": "~5-15s",
    "payout": "<0.1s",
    "orchestrator": "~110-140s",
}


def resolve_claim(claim_id: str | None, scenario: str | None, split: str) -> tuple[str, Path, dict[str, Any] | None]:
    """Resolve claim directory and optional ground-truth JSON by claim_id or scenario."""
    if scenario:
        ann_dir = REPO_ROOT / "data" / "annotations" / split
        for p in sorted(ann_dir.glob("*.json")):
            ann = json.loads(p.read_text(encoding="utf-8"))
            if ann.get("scenario") == scenario:
                cid = ann["claim_id"]
                return cid, REPO_ROOT / "data" / "generated" / split / "claims" / cid, ann
        raise SystemExit(f"No claim found for scenario='{scenario}' in split='{split}'")

    cid = claim_id or "C-7781"
    if cid == "C-7781":
        gt_path = REPO_ROOT / "data" / "case_studies" / "C-7781" / "C-7781_ground_truth.json"
        gt = json.loads(gt_path.read_text(encoding="utf-8")) if gt_path.exists() else None
        return cid, REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents", gt

    for sp in ("validation", "test", "train"):
        doc_dir = REPO_ROOT / "data" / "generated" / sp / "claims" / cid
        if doc_dir.exists():
            ann_path = REPO_ROOT / "data" / "annotations" / sp / f"{cid}.json"
            gt = json.loads(ann_path.read_text(encoding="utf-8")) if ann_path.exists() else None
            return cid, doc_dir, gt

    raise SystemExit(f"Claim '{cid}' not found in data/case_studies or data/generated/{{validation,test,train}}")


def _fmt_duration(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.2f}s"
    mins, secs = divmod(seconds, 60)
    if mins < 60:
        return f"{int(mins)}m {secs:.0f}s"
    hrs, mins = divmod(mins, 60)
    return f"{int(hrs)}h {int(mins)}m"


def _print_call_stats(label: str, telemetry: dict[str, Any], calls: list[dict[str, Any]]) -> None:
    ms = float(telemetry.get("total_latency_ms") or 0.0)
    ptok = telemetry.get("prompt_eval_count")
    etok = telemetry.get("eval_count")
    tok_s = (etok / (ms / 1000.0)) if (isinstance(etok, int) and ms > 0) else None
    last_call = calls[-1] if calls else {}
    print(
        f"  [Stats:{label}] time={ms/1000.0:.2f}s ({ms:.0f} ms) | "
        f"prompt_tok={ptok} | eval_tok={etok} | "
        f"speed={f'{tok_s:.1f} tok/s' if tok_s else 'N/A'} | "
        f"attempts={telemetry.get('attempts')} retries={telemetry.get('technical_retries')} | "
        f"schema_valid={last_call.get('schema_valid')} err={last_call.get('error_type')}",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Test Suraksha agents one-by-one with timing, token, and ETA stats.")
    parser.add_argument("--agent", choices=AGENT_CHOICES, default="planner", help="Which agent to test")
    parser.add_argument("--ocr-backend", choices=SUPPORTED_OCR_BACKENDS, default="tesseract", help="OCR backend for scanned PDFs")
    parser.add_argument("--claim", default=None, help="Claim ID (e.g. C-7781, CLM-0180, CLM-0198)")
    parser.add_argument("--scenario", default=None, help="Pick first claim matching scenario in --split")
    parser.add_argument("--split", choices=("validation", "test", "train"), default="validation")
    parser.add_argument("--replan-test", action="store_true", help="Also run QwenPlannerAgent.evaluate_replan")
    parser.add_argument("--timeout", type=float, default=120.0, help="Ollama HTTP timeout in seconds")
    parser.add_argument("--json", action="store_true", help="Print compact JSON summary at end")
    args = parser.parse_args()

    t_global0 = time.perf_counter()
    cid, docs_dir, gt = resolve_claim(args.claim, args.scenario, args.split)
    gt_scenario = gt.get("scenario") if gt else "unknown"
    gt_fin = gt.get("financial_reconciliation") if gt else None
    gt_out = gt.get("ground_truth_outcome") if gt else None

    cfg = OllamaConfig(timeout_seconds=args.timeout, num_ctx=6144, num_predict=1024, think=False)
    glm_cfg = GlmOcrConfig(timeout_seconds=args.timeout)
    client = OllamaClient(cfg)

    needs_llm = args.agent != "payout"
    print("=" * 72, flush=True)
    print(
        f"Suraksha Per-Agent Runner | agent={args.agent} | ocr_backend={args.ocr_backend} | "
        f"claim={cid} | scenario={gt_scenario}",
        flush=True,
    )
    print(f"Docs dir: {docs_dir}", flush=True)
    if needs_llm:
        avail = client.check_availability()
        print(
            f"Ollama: reachable={avail.get('reachable')} | model={cfg.model} present={avail.get('model_present')} | "
            f"think={cfg.think} | temp={cfg.temperature} | num_ctx={cfg.num_ctx} | num_predict={cfg.num_predict} | timeout={cfg.timeout_seconds}s",
            flush=True,
        )
        if not avail.get("reachable") or not avail.get("model_present"):
            raise SystemExit(f"Ollama or {cfg.model} unavailable: {avail}")
    print("=" * 72, flush=True)

    # Step 0: Local PDF/OCR ingestion (skipped only when --agent orchestrator runs its own full pass)
    if args.agent == "orchestrator":
        raw_ing = {"documents": [], "merged_data": {}, "missing_documents": [], "duplicate_documents": [], "consistency_issues": [], "mean_ocr_confidence": None}
        det_doc = {"data": {}}
    else:
        t_ing0 = time.perf_counter()
        raw_ing = ingest_claim_package(
            cid,
            documents_dir=docs_dir,
            ocr_backend=args.ocr_backend,
            unload_glm_after_ocr=(args.ocr_backend != "tesseract" and needs_llm),
        )
        det_doc = DocumentExtractionExecutor().execute(cid, raw_ing["merged_data"], ingestion_report=raw_ing)
        ing_ms = (time.perf_counter() - t_ing0) * 1000.0
        print(
            f"[Step 0] PDF/OCR Ingestion ({args.ocr_backend}): {ing_ms/1000.0:.2f}s | docs={raw_ing['document_count']} | "
            f"mean_ocr_conf={raw_ing['mean_ocr_confidence']} | det_missing={raw_ing['missing_documents']} | "
            f"dup_docs={raw_ing['duplicate_documents']} | consistency_issues={len(raw_ing['consistency_issues'])}",
            flush=True,
        )

    agents_to_run = (
        ["planner", "document", "policy", "medical", "fraud", "payout"]
        if args.agent == "all"
        else [args.agent]
    )

    agent_timings_s: dict[str, float] = {}
    summary: dict[str, Any] = {"claim_id": cid, "scenario": gt_scenario, "agents": {}}

    # Shared state if running --agent all sequentially
    doc_data = det_doc.get("data") or raw_ing["merged_data"]
    pol_text = "\n".join(d.get("extracted_text", "") for d in raw_ing["documents"] if d.get("classified_type") == "policy_schedule")
    pol_res: dict[str, Any] | None = None
    med_res: dict[str, Any] | None = None
    fraud_res: dict[str, Any] | None = None

    for idx, ag in enumerate(agents_to_run, 1):
        print(f"\n[{idx}/{len(agents_to_run)}] Running `{ag}` (typical local GPU estimate: {ESTIMATED_SECONDS[ag]})...", flush=True)
        t0 = time.perf_counter()
        n_calls_before = len(client.get_call_logs())

        if ag == "planner":
            planner = QwenPlannerAgent(client)
            res = planner.create_plan(
                cid,
                available_files=[d["filename"] for d in raw_ing["documents"]],
                missing_info_hint=raw_ing["missing_documents"],
            )
            elapsed_s = time.perf_counter() - t0
            agent_timings_s["planner"] = elapsed_s
            calls = client.get_call_logs()[n_calls_before:]
            _print_call_stats("planner", res["telemetry"], calls)
            if res["ok"]:
                tasks = [f"{t.task_id}:{t.executor.value}<-{list(t.depends_on)}" for t in res["plan"].tasks]
                print(f"  [Verdict] PASS valid DAG ({len(tasks)} tasks): {tasks}", flush=True)
                print(f"  [Rationale] {res['raw_plan'].get('plan_rationale')} | missing_info={res['missing_information']}", flush=True)
            else:
                print(f"  [Verdict] FAIL ({res.get('error_type')}): {res.get('error_message')}", flush=True)

            if args.replan_test or raw_ing["consistency_issues"] or raw_ing["missing_documents"]:
                print("  Running planner.evaluate_replan check...", flush=True)
                t_rep = time.perf_counter()
                cb = len(client.get_call_logs())
                rep = planner.evaluate_replan(
                    cid,
                    summary_state={
                        "missing_documents": raw_ing["missing_documents"],
                        "consistency_issues": raw_ing["consistency_issues"],
                    },
                    replan_count=0,
                    max_replans=2,
                )
                agent_timings_s["planner_replan"] = time.perf_counter() - t_rep
                _print_call_stats("planner_replan", rep["telemetry"], client.get_call_logs()[cb:])
                print(
                    f"  [Replan] ok={rep['ok']} action={rep.get('action')} "
                    f"rerun={rep.get('tasks_to_rerun')} reason={rep.get('replan_reason')}",
                    flush=True,
                )
            summary["agents"]["planner"] = {"ok": res["ok"], "elapsed_s": round(elapsed_s, 2)}

        elif ag == "document":
            agent = QwenDocumentExtractionAgent(client)
            res = agent.execute(cid, raw_ing["documents"], raw_ing)
            elapsed_s = time.perf_counter() - t0
            agent_timings_s["document"] = elapsed_s
            calls = client.get_call_logs()[n_calls_before:]
            _print_call_stats("document", res["telemetry"], calls)
            llm_int = res.get("llm_interpretation") or {}
            ef = llm_int.get("extracted_fields") or {}
            print(
                f"  [Verdict] ok={res['ok']} status={res.get('status')} | truncated={res.get('truncated_input')} | "
                f"hallucinations={res.get('hallucinations_detected')}",
                flush=True,
            )
            print(
                f"  [Extracted] stay_days={ef.get('stay_days')} room={ef.get('room_rent_per_day')} "
                f"doc={ef.get('doctor_nursing')} med={ef.get('medicines')} cons={ef.get('consumables')} "
                f"total={ef.get('printed_bill_total')}",
                flush=True,
            )
            print(
                f"  [Doc Checks] llm_missing={llm_int.get('missing_documents')} (det={raw_ing['missing_documents']}) | "
                f"llm_dup={llm_int.get('duplicate_documents')} (det={raw_ing['duplicate_documents']}) | "
                f"classifications={len(llm_int.get('classifications', []))}/{len(raw_ing['documents'])}",
                flush=True,
            )
            summary["agents"]["document"] = {"ok": res["ok"], "status": res.get("status"), "elapsed_s": round(elapsed_s, 2)}

        elif ag == "policy":
            agent = QwenPolicyCheckAgent(client)
            res = agent.execute(cid, pol_text, doc_data)
            pol_res = res
            elapsed_s = time.perf_counter() - t0
            agent_timings_s["policy"] = elapsed_s
            calls = client.get_call_logs()[n_calls_before:]
            _print_call_stats("policy", res["telemetry"], calls)
            llm_pol = res.get("llm_policy_interpretation") or {}
            gt_valid = gt_out["policy_validation_expected"]["valid"] if gt_out else None
            print(
                f"  [Verdict] ok={res['ok']} valid={res.get('valid')} (gt={gt_valid}) | status={res.get('policy_status')} | "
                f"room_limit={res.get('room_rent_limit')} | copay={res.get('co_payment_pct')}% | "
                f"consumables_covered={res.get('consumables_covered')}",
                flush=True,
            )
            print(
                f"  [Checks] missing_terms={llm_pol.get('missing_policy_terms')} | conflicts={res.get('conflicts_detected')} | "
                f"hallucinations={res.get('hallucinations_detected')} | categories={res.get('issue_categories')}",
                flush=True,
            )
            summary["agents"]["policy"] = {"ok": res["ok"], "valid": res.get("valid"), "elapsed_s": round(elapsed_s, 2)}

        elif ag == "medical":
            agent = QwenMedicalCodeCheckAgent(client)
            exclusions = (doc_data.get("policy_record") or {}).get("exclusions", [])
            res = agent.execute(
                cid,
                doc_data.get("diagnosis_codes", []),
                doc_data.get("procedure_codes", []),
                exclusions,
                consistency_issues=raw_ing.get("consistency_issues", []),
            )
            med_res = res
            elapsed_s = time.perf_counter() - t0
            agent_timings_s["medical"] = elapsed_s
            calls = client.get_call_logs()[n_calls_before:]
            _print_call_stats("medical", res["telemetry"], calls)
            llm_med = res.get("llm_medical_assessment") or {}
            gt_valid = gt_out["medical_validation_expected"]["valid"] if gt_out else None
            print(
                f"  [Verdict] ok={res['ok']} valid={res.get('valid')} (gt={gt_valid}) | human_review={res.get('requires_human_review')} | "
                f"diag={llm_med.get('diagnosis_codes')} proc={llm_med.get('procedure_codes')}",
                flush=True,
            )
            print(
                f"  [Checks] invalid_codes={llm_med.get('unsupported_or_invalid_codes')} | hallucinations={res.get('hallucinations_detected')} | "
                f"basis={llm_med.get('basis_explanation')}",
                flush=True,
            )
            summary["agents"]["medical"] = {"ok": res["ok"], "valid": res.get("valid"), "elapsed_s": round(elapsed_s, 2)}

        elif ag == "fraud":
            agent = QwenFraudAssessmentAgent(client)
            res = agent.execute(
                cid,
                doc_data,
                consistency_issues=raw_ing.get("consistency_issues", []),
                duplicate_documents=raw_ing.get("duplicate_documents", []),
            )
            fraud_res = res
            elapsed_s = time.perf_counter() - t0
            agent_timings_s["fraud"] = elapsed_s
            calls = client.get_call_logs()[n_calls_before:]
            _print_call_stats("fraud", res["telemetry"], calls)
            gt_fr = gt_out.get("fraud_risk_level") if gt_out else None
            print(
                f"  [Verdict] ok={res['ok']} risk={res.get('fraud_risk_level')} (gt={gt_fr}) score={res.get('risk_score')} | "
                f"confirmed_fraud={res.get('confirmed_fraud')} | human_review={res.get('requires_human_review')}",
                flush=True,
            )
            print(
                f"  [Checks] det_indicators={res.get('deterministic_indicators')} | "
                f"safety_overrides={res.get('safety_violations_overridden')}",
                flush=True,
            )
            summary["agents"]["fraud"] = {"ok": res["ok"], "risk": res.get("fraud_risk_level"), "elapsed_s": round(elapsed_s, 2)}

        elif ag == "payout":
            p_in = pol_res if pol_res is not None else PolicyCheckExecutor().execute(doc_data)
            m_in = med_res if med_res is not None else MedicalCodeCheckExecutor().execute(
                doc_data.get("diagnosis_codes", []),
                doc_data.get("procedure_codes", []),
                consistency_issues=raw_ing.get("consistency_issues", []),
            )
            res = PayoutCalculatorExecutor().execute(
                doc_data,
                p_in,
                m_in,
                fraud_result=fraud_res,
                consistency_issues=raw_ing.get("consistency_issues", []),
            )
            elapsed_s = time.perf_counter() - t0
            agent_timings_s["payout"] = elapsed_s
            gt_pay = gt_fin.get("expected_payout") if gt_fin else None
            print(
                f"  [Stats:payout] deterministic Decimal CPU time={elapsed_s*1000.0:.2f} ms (0 LLM tokens)",
                flush=True,
            )
            print(
                f"  [Verdict] workflow_status={res['workflow_status']} | action={res['recommended_action']} | "
                f"provisional_payout=INR {res['provisional_payout']} (gt=INR {gt_pay})",
                flush=True,
            )
            print(
                f"  [Details] categories={res['issue_categories']} | deductions={res['deduction_explanations']} | "
                f"failures={res['validation_failures']}",
                flush=True,
            )
            summary["agents"]["payout"] = {"provisional_payout": res["provisional_payout"], "elapsed_s": round(elapsed_s, 4)}

        elif ag == "orchestrator":
            orch = AgentOrchestrator(
                mode="qwen_full_agent_pipeline",
                ollama_client=client,
                max_replans=2,
                ocr_backend=args.ocr_backend,
                glm_ocr_config=glm_cfg,
                unload_models_between_stages=True,
            )
            res = orch.process_claim(cid, docs_dir)
            elapsed_s = time.perf_counter() - t0
            agent_timings_s["orchestrator"] = elapsed_s
            all_calls = res.get("model_call_telemetry", [])
            pt_sum = sum(c["prompt_eval_count"] for c in all_calls if isinstance(c.get("prompt_eval_count"), int))
            et_sum = sum(c["eval_count"] for c in all_calls if isinstance(c.get("eval_count"), int))
            gt_pay = gt_fin.get("expected_payout") if gt_fin else None
            print(
                f"  [Stats:orchestrator] total_time={elapsed_s:.2f}s | llm_calls={len(all_calls)} | "
                f"total_prompt_tok={pt_sum} | total_eval_tok={et_sum} | replans={res['replan_count']}",
                flush=True,
            )
            print(f"  [Timings ms] {res['agent_timings_ms']}", flush=True)
            print(
                f"  [Verdict] planner_valid={res['planner_valid']} | workflow={res['workflow_status']} | "
                f"action={res['recommended_action']} | payout=INR {res['provisional_payout']} (gt=INR {gt_pay})",
                flush=True,
            )
            summary["agents"]["orchestrator"] = {
                "recommended_action": res["recommended_action"],
                "provisional_payout": res["provisional_payout"],
                "elapsed_s": round(elapsed_s, 2),
                "calls": len(all_calls),
            }

    # Final Run & Dataset ETA Projection Table
    total_wall_s = time.perf_counter() - t_global0
    tested_per_claim_s = sum(agent_timings_s.values())
    all_logs = client.get_call_logs()
    pt_tot = sum(c["prompt_eval_count"] for c in all_logs if isinstance(c.get("prompt_eval_count"), int))
    et_tot = sum(c["eval_count"] for c in all_logs if isinstance(c.get("eval_count"), int))
    retries_tot = sum(1 for c in all_logs if c.get("is_technical_retry"))
    err_tot = sum(1 for c in all_logs if c.get("error_type"))

    print("\n" + "=" * 72, flush=True)
    print(f"SUMMARY ({args.agent} on {cid})", flush=True)
    print(
        f"  Total wall time: {_fmt_duration(total_wall_s)} | LLM calls: {len(all_logs)} | "
        f"Prompt tokens: {pt_tot} | Eval tokens: {et_tot} | Retries: {retries_tot} | Errors: {err_tot}",
        flush=True,
    )
    print("  Per-claim measured breakdown:", flush=True)
    for k, v in agent_timings_s.items():
        print(f"    - {k:16s}: {v:.2f}s", flush=True)
    if tested_per_claim_s > 0.05:
        print("  Projected ETA at this measured per-claim pace (if repeated sequentially):", flush=True)
        for label, count in (("10-claim pilot", 10), ("37-claim validation", 37), ("38-claim test", 38), ("75-claim validation+test", 75)):
            print(f"    - {label:25s}: ~{_fmt_duration(tested_per_claim_s * count)}", flush=True)
    print("=" * 72, flush=True)

    if args.json:
        summary["total_wall_s"] = round(total_wall_s, 2)
        summary["prompt_tokens_total"] = pt_tot
        summary["eval_tokens_total"] = et_tot
        print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
