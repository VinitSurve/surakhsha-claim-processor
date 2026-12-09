"""Deterministic financial, INR currency, multi-claim shared policy, cost, and audit security tests."""

from __future__ import annotations

import stat
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

from suraksha_claim_processor.cost_analysis import (
    compute_assignment_cost_comparison,
    summarize_measured_phase3_tokens,
)
from suraksha_claim_processor.executors import (
    FraudScoreExecutor,
    MedicalCodeCheckExecutor,
    PayoutCalculatorExecutor,
    PolicyCheckExecutor,
)
from suraksha_claim_processor.financials import (
    calculate_payout,
    calculate_shared_policy_payouts,
    parse_inr_amount,
)
from suraksha_claim_processor.human_review import (
    WORKFLOW_PENDING_HUMAN_DECISION,
    HumanDecisionAuditLog,
    HumanDecisionType,
    RecommendedAction,
)
from suraksha_claim_processor.llm_client import OllamaClient, OllamaConfig

REPO_ROOT = Path(__file__).resolve().parent.parent


def _fraction_reference_payout(
    *,
    stay_days: int,
    room_rent_per_day: float,
    doctor_nursing: float,
    medicines: float,
    consumables: float,
    sum_insured: float,
    room_rent_limit: float,
    co_payment_pct: float,
    consumables_covered: bool,
    policy_status: str = "active",
    prior_utilized_sum_insured: float = 0.0,
) -> float:
    """Independent exact rational reference calculation using fractions.Fraction."""
    if policy_status != "active":
        return 0.0
    f_room = Fraction(str(room_rent_per_day))
    f_limit = Fraction(str(room_rent_limit))
    f_doc = Fraction(str(doctor_nursing))
    f_med = Fraction(str(medicines))
    f_cons = Fraction(str(consumables))
    f_days = Fraction(stay_days)
    if f_limit > 0 and f_room > f_limit:
        allowed_room = f_limit * f_days
        allowed_doc = f_doc * (f_limit / f_room)
    else:
        allowed_room = f_room * f_days
        allowed_doc = f_doc
    allowed_cons = f_cons if consumables_covered else Fraction(0)
    raw_elig = max(Fraction(0), allowed_room + allowed_doc + f_med + allowed_cons)
    avail_si = max(Fraction(0), Fraction(str(sum_insured)) - Fraction(str(prior_utilized_sum_insured)))
    capped = min(raw_elig, avail_si)
    net = capped * (Fraction(1) - Fraction(str(co_payment_pct)) / Fraction(100))
    return round(float(net), 2)


class TestFinancialsComprehensive(unittest.TestCase):
    """Comprehensive exact arithmetic, Fraction verification, parsing, and shared policy tests."""

    def test_c7781_exact_fraction_and_decimal_parity(self) -> None:
        res = calculate_payout(
            stay_days=4,
            room_rent_per_day=8000.0,
            doctor_nursing=40000.0,
            medicines=25000.0,
            consumables=6000.0,
            sum_insured=500000.0,
            room_rent_limit=5000.0,
            co_payment_pct=10.0,
            consumables_covered=False,
            policy_status="active",
        )
        self.assertEqual(res["room_rent_total"], 32000.0)
        self.assertEqual(res["reconciled_line_items_total"], 103000.0)
        self.assertEqual(res["room_rent_excess_deduction"], 12000.0)
        self.assertEqual(res["proportionate_deduction"], 15000.0)
        self.assertEqual(res["excluded_consumables_deduction"], 6000.0)
        self.assertEqual(res["expected_eligible_amount"], 70000.0)
        self.assertEqual(res["co_payment_deduction"], 7000.0)
        self.assertEqual(res["expected_deductions"], 40000.0)
        self.assertEqual(res["expected_payout"], 63000.0)
        ref = _fraction_reference_payout(
            stay_days=4,
            room_rent_per_day=8000.0,
            doctor_nursing=40000.0,
            medicines=25000.0,
            consumables=6000.0,
            sum_insured=500000.0,
            room_rent_limit=5000.0,
            co_payment_pct=10.0,
            consumables_covered=False,
        )
        self.assertEqual(res["expected_payout"], ref)

    def test_parameterized_fraction_parity_and_boundary_conditions(self) -> None:
        scenarios = [
            # (days, room, doc, meds, cons, si, limit, copay, cons_cov, status, prior)
            (1, 5000.0, 10000.0, 2000.0, 500.0, 500000.0, 5000.0, 0.0, True, "active", 0.0),
            (5, 7500.0, 33333.33, 12000.55, 2100.12, 300000.0, 5000.0, 15.0, False, "active", 0.0),
            (3, 4000.0, 25000.0, 10000.0, 5000.0, 50000.0, 5000.0, 20.0, True, "active", 40000.0),
            (3, 4000.0, 25000.0, 10000.0, 5000.0, 50000.0, 5000.0, 20.0, True, "active", 50000.0),
            (3, 4000.0, 25000.0, 10000.0, 5000.0, 50000.0, 5000.0, 20.0, True, "active", 80000.0),
            (2, 3000.0, 10000.0, 5000.0, 1000.0, 100000.0, 5000.0, 100.0, False, "active", 0.0),
            (4, 5000.0, 20000.0, 10000.0, 2000.0, 500000.0, 5000.0, 10.0, True, "expired", 0.0),
            (2, 5000.0, 0.0, 0.0, 0.0, 100000.0, 0.0, 0.0, True, "active", 0.0),
        ]
        for args in scenarios:
            res = calculate_payout(
                stay_days=args[0],
                room_rent_per_day=args[1],
                doctor_nursing=args[2],
                medicines=args[3],
                consumables=args[4],
                sum_insured=args[5],
                room_rent_limit=args[6],
                co_payment_pct=args[7],
                consumables_covered=args[8],
                policy_status=args[9],
                prior_utilized_sum_insured=args[10],
            )
            ref = _fraction_reference_payout(
                stay_days=args[0],
                room_rent_per_day=args[1],
                doctor_nursing=args[2],
                medicines=args[3],
                consumables=args[4],
                sum_insured=args[5],
                room_rent_limit=args[6],
                co_payment_pct=args[7],
                consumables_covered=args[8],
                policy_status=args[9],
                prior_utilized_sum_insured=args[10],
            )
            self.assertGreaterEqual(res["expected_payout"], 0.0)
            self.assertAlmostEqual(res["expected_payout"], ref, delta=0.05, msg=f"args={args}")

    def test_currency_parsing_never_invents_missing_or_ambiguous_values(self) -> None:
        self.assertEqual(parse_inr_amount("₹63,000.00"), 63000.0)
        self.assertEqual(parse_inr_amount("INR 5,00,000"), 500000.0)
        self.assertEqual(parse_inr_amount("Rs. 1,250.555"), 1250.56)
        self.assertEqual(parse_inr_amount(0), 0.0)
        self.assertIsNone(parse_inr_amount(0, allow_zero=False))
        for bad in (None, True, False, "", "   ", "ambiguous", "N/A", "-500", "₹-100", "INR 10.2.3"):
            self.assertIsNone(parse_inr_amount(bad), msg=f"bad={bad!r}")

    def test_zero_negative_and_invalid_configurations_raise_explicitly(self) -> None:
        base = {
            "stay_days": 2,
            "room_rent_per_day": 3000.0,
            "doctor_nursing": 10000.0,
            "medicines": 5000.0,
            "consumables": 1000.0,
            "sum_insured": 100000.0,
            "room_rent_limit": 5000.0,
            "co_payment_pct": 10.0,
            "consumables_covered": True,
        }
        for bad_field, bad_val in (
            ("stay_days", 0),
            ("stay_days", -1),
            ("stay_days", True),
            ("room_rent_per_day", -1.0),
            ("doctor_nursing", -100.0),
            ("co_payment_pct", 101.0),
            ("prior_utilized_sum_insured", -5.0),
        ):
            kw = dict(base)
            kw[bad_field] = bad_val  # type: ignore[assignment]
            with self.assertRaises(ValueError, msg=f"{bad_field}={bad_val!r}"):
                calculate_payout(**kw)  # type: ignore[arg-type]

        zero_bill = dict(base)
        zero_bill.update({"room_rent_per_day": 0.0, "doctor_nursing": 0.0, "medicines": 0.0, "consumables": 0.0})
        with self.assertRaises(ValueError):
            calculate_payout(**zero_bill)  # type: ignore[arg-type]

    def test_shared_policy_multi_claim_exhaustion_sequence(self) -> None:
        settled = calculate_shared_policy_payouts(
            claims=[
                {
                    "claim_id": "CLM-S1",
                    "stay_days": 2,
                    "room_rent_per_day": 5000.0,
                    "doctor_nursing": 30000.0,
                    "medicines": 15000.0,
                    "consumables": 5000.0,
                },
                {
                    "claim_id": "CLM-S2",
                    "stay_days": 2,
                    "room_rent_per_day": 5000.0,
                    "doctor_nursing": 40000.0,
                    "medicines": 10000.0,
                    "consumables": 0.0,
                },
                {
                    "claim_id": "CLM-S3",
                    "stay_days": 1,
                    "room_rent_per_day": 4000.0,
                    "doctor_nursing": 5000.0,
                    "medicines": 2000.0,
                    "consumables": 0.0,
                },
            ],
            annual_sum_insured=100000.0,
            room_rent_limit=5000.0,
            co_payment_pct=0.0,
            consumables_covered=True,
        )
        c1, c2, c3 = settled["claim_results"]
        self.assertEqual(c1["remaining_sum_insured_before"], 100000.0)
        self.assertEqual(c1["expected_payout"], 60000.0)
        self.assertEqual(c1["remaining_sum_insured_after"], 40000.0)

        self.assertEqual(c2["remaining_sum_insured_before"], 40000.0)
        self.assertEqual(c2["expected_payout"], 40000.0)
        self.assertEqual(c2["sum_insured_cap_deduction"], 20000.0)
        self.assertEqual(c2["remaining_sum_insured_after"], 0.0)

        self.assertTrue(c3["sum_insured_exhausted_before"])
        self.assertEqual(c3["expected_payout"], 0.0)
        self.assertEqual(settled["final_remaining_sum_insured"], 0.0)

    def test_duplicate_line_items_and_bad_bill_total_escalate_zero_payout(self) -> None:
        claim_data = {
            "admission_date": "2026-01-12",
            "stay_days": 2,
            "room_rent_per_day": 4000.0,
            "doctor_nursing": 20000.0,
            "medicines": 5000.0,
            "consumables": 1000.0,
            "printed_bill_total": 45000.0,  # Component sum is 34,000
            "duplicate_procedure_codes": ["PROC-PULM-118"],
            "diagnosis_codes": ["J18.9"],
            "procedure_codes": ["PROC-PULM-118"],
            "policy_record": {
                "policy_id": "SUR-HLT-2025-8888",
                "policy_status": "active",
                "policy_start_date": "2025-04-01",
                "policy_end_date": "2026-03-31",
                "sum_insured": 500000.0,
                "room_rent_limit": 5000.0,
                "co_payment_pct": 0.0,
                "consumables_covered": True,
                "exclusions": [],
            },
        }
        pol = PolicyCheckExecutor().execute(claim_data)
        med = MedicalCodeCheckExecutor().execute(["J18.9"], ["PROC-PULM-118"])
        fraud = FraudScoreExecutor().execute(claim_data)
        pay = PayoutCalculatorExecutor().execute(claim_data, pol, med, fraud)
        self.assertEqual(pay["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
        self.assertEqual(pay["recommended_action"], RecommendedAction.RECOMMEND_ESCALATION.value)
        self.assertEqual(pay["provisional_payout"], 0.0)
        self.assertFalse(fraud["confirmed_fraud"])


class TestCostAnalysis(unittest.TestCase):
    """Verify exact ReAct vs Planner-Executor assignment cost and measured telemetry separation."""

    def test_assignment_cost_comparison_exact_values(self) -> None:
        rep = compute_assignment_cost_comparison()
        self.assertEqual(rep["pricing_basis"], "ASSIGNMENT_HYPOTHETICAL_NOT_LIVE_PROVIDER_PRICES")
        react = rep["react_baseline"]
        pe = rep["planner_executor"]
        sav = rep["savings"]

        self.assertAlmostEqual(react["input_cost_per_claim_inr"], 12.25, places=4)
        self.assertAlmostEqual(react["output_cost_per_claim_inr"], 4.90, places=4)
        self.assertAlmostEqual(react["total_cost_per_claim_inr"], 17.15, places=4)
        self.assertAlmostEqual(react["daily_cost_inr"], 17150.0, places=2)
        self.assertAlmostEqual(react["monthly_cost_inr"], 514500.0, places=2)

        self.assertAlmostEqual(pe["expected_large_calls_per_claim"], 1.12, places=4)
        self.assertAlmostEqual(pe["expected_extra_replan_cost_per_claim_inr"], 0.147, places=4)
        self.assertAlmostEqual(pe["total_cost_per_claim_inr"], 2.254, places=4)
        self.assertAlmostEqual(pe["daily_cost_inr"], 2254.0, places=2)
        self.assertAlmostEqual(pe["monthly_cost_inr"], 67620.0, places=2)
        self.assertAlmostEqual(sav["percentage_savings"], 86.86, places=2)
        self.assertAlmostEqual(sav["daily_savings_inr"], 14896.0, places=2)
        self.assertAlmostEqual(sav["monthly_savings_inr"], 446880.0, places=2)
        self.assertEqual(sav["daily_autonomous_claims_gained"], 80)

    def test_measured_phase3_tokens_kept_strictly_separate(self) -> None:
        p3_dir = REPO_ROOT / "reports" / "phase3_semantic_evaluation"
        if not (p3_dir / "track_b_full_metrics.json").exists():
            self.skipTest("Phase 3 metrics directory unavailable")
        measured = summarize_measured_phase3_tokens(p3_dir)
        self.assertEqual(measured["measurement_basis"], "MEASURED_LOCAL_OLLAMA_QWEN3_8B_ZERO_API_SPEND")
        self.assertEqual(measured["tracks"]["track_b"]["total_prompt_tokens"], 17814)
        self.assertEqual(measured["tracks"]["track_b"]["total_completion_tokens"], 21878)
        if measured["tracks"]["track_b"]["total_llm_calls"] is not None:
            self.assertEqual(measured["tracks"]["track_b"]["total_llm_calls"], 76)
        self.assertEqual(measured["tracks"]["track_b"]["actual_api_cost_inr"], 0.0)
        self.assertEqual(measured["tracks"]["track_b_full"]["total_prompt_tokens"], 153781)
        self.assertEqual(measured["tracks"]["track_b_full"]["total_completion_tokens"], 65513)
        if measured["tracks"]["track_b_full"]["total_llm_calls"] is not None:
            self.assertEqual(measured["tracks"]["track_b_full"]["total_llm_calls"], 315)
        self.assertEqual(measured["tracks"]["track_b_full"]["actual_api_cost_inr"], 0.0)


class TestSecurityHumanAuthorityAndFilePermissions(unittest.TestCase):
    """Verify non-human actor blocking with hyphen/underscore and 0o600 log permissions."""

    def test_non_human_actor_blocked_and_audit_logs_restricted_to_0600(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit_path = Path(tmp) / "human_audit.jsonl"
            log = HumanDecisionAuditLog(
                authorized_officers={"OFFICER-101", "AUTO_1", "SYSTEM-1"},
                log_path=audit_path,
            )
            sample = {"claim_id": "CLM-SEC", "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION, "provisional_payout": 0.0}
            for actor in ("AUTO_1", "SYSTEM-1"):
                with self.assertRaises(PermissionError, msg=actor):
                    log.apply_decision(
                        sample,
                        officer_id=actor,
                        decision=HumanDecisionType.REJECT,
                        decision_reason="Attempted non-human rejection",
                    )

            log.apply_decision(
                sample,
                officer_id="OFFICER-101",
                decision=HumanDecisionType.REJECT,
                decision_reason="Verified expired policy",
            )
            self.assertEqual(stat.S_IMODE(audit_path.stat().st_mode), 0o600)

            model_log = Path(tmp) / "model_calls.jsonl"
            client = OllamaClient(
                OllamaConfig(),
                log_path=model_log,
                transport=lambda *_: {"message": {"content": '{"ok": true}'}, "prompt_eval_count": 5, "eval_count": 3},
            )
            res = client.chat_json(
                claim_id="CLM-SEC",
                agent_name="test",
                system_prompt="s",
                user_prompt="u",
                schema={"type": "object", "required": ["ok"], "properties": {"ok": {"type": "boolean"}}},
            )
            self.assertTrue(res["ok"])
            self.assertEqual(stat.S_IMODE(model_log.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
