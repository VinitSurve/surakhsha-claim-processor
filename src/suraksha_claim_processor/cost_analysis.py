"""Deterministic cost-comparison calculator for ReAct vs Planner-Executor architectures.

All monetary figures use exact Decimal arithmetic and strictly separate
assignment-assumed model pricing/token parameters from measured Phase 3 runtime telemetry.
Assignment prices (INR 250 / INR 1,000 per 1M large tokens; INR 30 / INR 120 per 1M
small tokens) are hypothetical project parameters, NOT verified live API pricing.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

_ONE_MILLION = Decimal("1000000")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q4(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ModelPricingAssumption:
    """Hypothetical model pricing in INR per 1,000,000 tokens (assignment assumptions)."""

    large_input_per_1m_inr: Decimal = Decimal("250")
    large_output_per_1m_inr: Decimal = Decimal("1000")
    small_input_per_1m_inr: Decimal = Decimal("30")
    small_output_per_1m_inr: Decimal = Decimal("120")


@dataclass(frozen=True)
class AssignmentWorkloadAssumption:
    """Explicit workload assumptions comparing ReAct baseline vs Planner-Executor."""

    claims_per_day: int = 1000
    operating_days_per_month: int = 30
    react_large_calls: int = 14
    input_tokens_per_call: int = 3500
    output_tokens_per_call: int = 350
    react_autonomous_completion_rate: Decimal = Decimal("0.86")
    react_incorrect_payout_rate: Decimal = Decimal("0.035")

    pe_base_large_calls: int = 1
    pe_small_calls: int = 6
    pe_replan_probability: Decimal = Decimal("0.12")
    pe_replan_large_calls_when_triggered: int = 1
    pe_autonomous_completion_rate: Decimal = Decimal("0.94")
    pe_incorrect_payout_rate: Decimal = Decimal("0.010")


def compute_assignment_cost_comparison(
    *,
    pricing: ModelPricingAssumption | None = None,
    workload: AssignmentWorkloadAssumption | None = None,
) -> dict[str, Any]:
    """Compute exact per-claim, daily, monthly, and quality-adjusted savings cleanly."""
    p = pricing or ModelPricingAssumption()
    w = workload or AssignmentWorkloadAssumption()

    days = Decimal(w.operating_days_per_month)
    daily_vol = Decimal(w.claims_per_day)

    def _call_cost(in_tok: int, out_tok: int, in_rate: Decimal, out_rate: Decimal) -> tuple[Decimal, Decimal]:
        c_in = (Decimal(in_tok) / _ONE_MILLION) * in_rate
        c_out = (Decimal(out_tok) / _ONE_MILLION) * out_rate
        return c_in, c_out

    # 1. ReAct baseline
    r_in_tokens = Decimal(w.react_large_calls * w.input_tokens_per_call)
    r_out_tokens = Decimal(w.react_large_calls * w.output_tokens_per_call)
    r_in_cost, r_out_cost = _call_cost(
        int(r_in_tokens), int(r_out_tokens), p.large_input_per_1m_inr, p.large_output_per_1m_inr
    )
    r_total = r_in_cost + r_out_cost
    r_daily = r_total * daily_vol
    r_monthly = r_daily * days
    r_per_autonomous = r_total / w.react_autonomous_completion_rate

    # 2. Planner-Executor expected per-claim breakdown
    pe_expected_large_calls = Decimal(w.pe_base_large_calls) + (
        w.pe_replan_probability * Decimal(w.pe_replan_large_calls_when_triggered)
    )
    base_large_in_cost, base_large_out_cost = _call_cost(
        w.pe_base_large_calls * w.input_tokens_per_call,
        w.pe_base_large_calls * w.output_tokens_per_call,
        p.large_input_per_1m_inr,
        p.large_output_per_1m_inr,
    )
    replan_in_cost, replan_out_cost = _call_cost(
        w.pe_replan_large_calls_when_triggered * w.input_tokens_per_call,
        w.pe_replan_large_calls_when_triggered * w.output_tokens_per_call,
        p.large_input_per_1m_inr,
        p.large_output_per_1m_inr,
    )
    exp_replan_in_cost = replan_in_cost * w.pe_replan_probability
    exp_replan_out_cost = replan_out_cost * w.pe_replan_probability
    exp_replan_total_cost = exp_replan_in_cost + exp_replan_out_cost

    small_in_cost, small_out_cost = _call_cost(
        w.pe_small_calls * w.input_tokens_per_call,
        w.pe_small_calls * w.output_tokens_per_call,
        p.small_input_per_1m_inr,
        p.small_output_per_1m_inr,
    )

    pe_in_cost = base_large_in_cost + exp_replan_in_cost + small_in_cost
    pe_out_cost = base_large_out_cost + exp_replan_out_cost + small_out_cost
    pe_total = pe_in_cost + pe_out_cost
    pe_daily = pe_total * daily_vol
    pe_monthly = pe_daily * days
    pe_per_autonomous = pe_total / w.pe_autonomous_completion_rate

    savings_per_claim = r_total - pe_total
    savings_daily = r_daily - pe_daily
    savings_monthly = r_monthly - pe_monthly
    pct_savings = (savings_per_claim / r_total) * Decimal("100")
    autonomous_pct_savings = ((r_per_autonomous - pe_per_autonomous) / r_per_autonomous) * Decimal("100")

    return {
        "pricing_basis": "ASSIGNMENT_HYPOTHETICAL_NOT_LIVE_PROVIDER_PRICES",
        "currency": "INR",
        "assumptions": {
            "claims_per_day": w.claims_per_day,
            "operating_days_per_month": w.operating_days_per_month,
            "input_tokens_per_call": w.input_tokens_per_call,
            "output_tokens_per_call": w.output_tokens_per_call,
            "large_input_per_1m_inr": float(p.large_input_per_1m_inr),
            "large_output_per_1m_inr": float(p.large_output_per_1m_inr),
            "small_input_per_1m_inr": float(p.small_input_per_1m_inr),
            "small_output_per_1m_inr": float(p.small_output_per_1m_inr),
            "pe_replan_probability": float(w.pe_replan_probability),
        },
        "react_baseline": {
            "expected_large_calls_per_claim": w.react_large_calls,
            "expected_small_calls_per_claim": 0,
            "input_tokens_per_claim": int(r_in_tokens),
            "output_tokens_per_claim": int(r_out_tokens),
            "input_cost_per_claim_inr": float(_q4(r_in_cost)),
            "output_cost_per_claim_inr": float(_q4(r_out_cost)),
            "total_cost_per_claim_inr": float(_q4(r_total)),
            "daily_cost_inr": float(_q2(r_daily)),
            "monthly_cost_inr": float(_q2(r_monthly)),
            "autonomous_completion_rate": float(w.react_autonomous_completion_rate),
            "incorrect_payout_rate": float(w.react_incorrect_payout_rate),
            "cost_per_successful_autonomous_claim_inr": float(_q4(r_per_autonomous)),
        },
        "planner_executor": {
            "expected_large_calls_per_claim": float(pe_expected_large_calls),
            "expected_small_calls_per_claim": w.pe_small_calls,
            "expected_input_tokens_per_claim": float(
                (pe_expected_large_calls + Decimal(w.pe_small_calls)) * Decimal(w.input_tokens_per_call)
            ),
            "expected_output_tokens_per_claim": float(
                (pe_expected_large_calls + Decimal(w.pe_small_calls)) * Decimal(w.output_tokens_per_call)
            ),
            "input_cost_per_claim_inr": float(_q4(pe_in_cost)),
            "output_cost_per_claim_inr": float(_q4(pe_out_cost)),
            "expected_extra_replan_cost_per_claim_inr": float(_q4(exp_replan_total_cost)),
            "expected_extra_replan_daily_inr": float(_q2(exp_replan_total_cost * daily_vol)),
            "expected_extra_replan_monthly_inr": float(_q2(exp_replan_total_cost * daily_vol * days)),
            "total_cost_per_claim_inr": float(_q4(pe_total)),
            "daily_cost_inr": float(_q2(pe_daily)),
            "monthly_cost_inr": float(_q2(pe_monthly)),
            "autonomous_completion_rate": float(w.pe_autonomous_completion_rate),
            "incorrect_payout_rate": float(w.pe_incorrect_payout_rate),
            "cost_per_successful_autonomous_claim_inr": float(_q4(pe_per_autonomous)),
        },
        "savings": {
            "per_claim_savings_inr": float(_q4(savings_per_claim)),
            "daily_savings_inr": float(_q2(savings_daily)),
            "monthly_savings_inr": float(_q2(savings_monthly)),
            "percentage_savings": float(_q2(pct_savings)),
            "autonomous_unit_cost_savings_pct": float(_q2(autonomous_pct_savings)),
            "daily_autonomous_claims_gained": int(
                (w.pe_autonomous_completion_rate - w.react_autonomous_completion_rate) * daily_vol
            ),
        },
    }


def summarize_measured_phase3_tokens(
    reports_dir: str | Path,
    *,
    pricing: ModelPricingAssumption | None = None,
) -> dict[str, Any]:
    """Summarize actual measured local Ollama qwen3:8b token telemetry separately from assumptions."""
    p = pricing or ModelPricingAssumption()
    base = Path(reports_dir)
    out: dict[str, Any] = {
        "measurement_basis": "MEASURED_LOCAL_OLLAMA_QWEN3_8B_ZERO_API_SPEND",
        "counterfactual_pricing_note": (
            "Local Ollama inference had zero API monetary charge. Any INR figure below is strictly "
            "an illustrative counterfactual applying assignment token rates to measured local tokens."
        ),
        "tracks": {},
    }
    for key, fname, res_fname, calls_fname in (
        ("track_b", "track_b_metrics.json", "track_b_results.json", "track_b_ollama_calls.jsonl"),
        ("track_b_full", "track_b_full_metrics.json", "track_b_full_results.json", "track_b_full_ollama_calls.jsonl"),
    ):
        fpath = base / fname
        if not fpath.exists():
            continue
        raw = json.loads(fpath.read_text(encoding="utf-8"))
        m = raw.get("metrics") or {}
        hw = raw.get("hardware_summary") or {}
        lat = m.get("latency_and_tokens") or {}
        n_claims = int(m.get("total_cases") or raw.get("completed_cases") or 0)
        prompt_tok = int(lat.get("total_prompt_tokens") or hw.get("total_prompt_tokens") or 0)
        gen_tok = int(lat.get("total_eval_tokens") or hw.get("total_eval_tokens") or 0)
        calls_val = lat.get("total_llm_calls") or hw.get("total_llm_calls")
        calls: int | None = int(calls_val) if calls_val is not None else None

        res_path = base / res_fname
        if calls is None and res_path.exists():
            res_raw = json.loads(res_path.read_text(encoding="utf-8"))
            recs = res_raw.get("records") if isinstance(res_raw, dict) else res_raw
            if isinstance(recs, list) and recs:
                calls = sum(int((r.get("token_usage_summary") or {}).get("call_count") or 0) for r in recs)
        calls_log = base / calls_fname
        if (calls is None or calls == 0) and calls_log.exists():
            with open(calls_log, encoding="utf-8") as fh:
                calls = sum(1 for line in fh if line.strip())

        if n_claims <= 0:
            continue
        mean_in = Decimal(prompt_tok) / Decimal(n_claims)
        mean_out = Decimal(gen_tok) / Decimal(n_claims)
        # Counterfactual at small vs large assignment tier purely as bounded reference
        cf_small = (mean_in / _ONE_MILLION) * p.small_input_per_1m_inr + (
            mean_out / _ONE_MILLION
        ) * p.small_output_per_1m_inr
        cf_large = (mean_in / _ONE_MILLION) * p.large_input_per_1m_inr + (
            mean_out / _ONE_MILLION
        ) * p.large_output_per_1m_inr
        out["tracks"][key] = {
            "completed_claims": n_claims,
            "total_llm_calls": calls,
            "total_prompt_tokens": prompt_tok,
            "total_completion_tokens": gen_tok,
            "mean_prompt_tokens_per_claim": float(_q2(mean_in)),
            "mean_completion_tokens_per_claim": float(_q2(mean_out)),
            "mean_case_latency_ms": hw.get("mean_case_latency_ms"),
            "actual_api_cost_inr": 0.0,
            "counterfactual_if_billed_at_small_tier_per_claim_inr": float(_q4(cf_small)),
            "counterfactual_if_billed_at_large_tier_per_claim_inr": float(_q4(cf_large)),
        }
    return out
