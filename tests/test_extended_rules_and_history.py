"""Regression tests for 100% co-payment parsing, extended-policy rules, ClaimHistoryStore, and fraud guards."""

from __future__ import annotations

import unittest

from suraksha_claim_processor.executors import (
    FraudScoreExecutor,
    MedicalCodeCheckExecutor,
    PayoutCalculatorExecutor,
    PolicyCheckExecutor,
)
from suraksha_claim_processor.financials import calculate_payout
from suraksha_claim_processor.history import ClaimHistoryStore
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION, RecommendedAction
from suraksha_claim_processor.ingestion import extract_document_fields, parse_percentage


class TestExtendedRulesAndHistoryRegression(unittest.TestCase):
    def test_percentage_parser_100_pct_ocr_and_bounds(self) -> None:
        self.assertEqual(parse_percentage("0%"), 0.0)
        self.assertEqual(parse_percentage("10%"), 10.0)
        self.assertEqual(parse_percentage("12.5%"), 12.5)
        self.assertEqual(parse_percentage("100%"), 100.0)
        self.assertEqual(parse_percentage("100.0%"), 100.0)
        self.assertEqual(parse_percentage("100 %"), 100.0)
        self.assertEqual(parse_percentage("1OO%"), 100.0)
        self.assertEqual(parse_percentage("O%"), 0.0)
        self.assertIsNone(parse_percentage("TBD"))
        self.assertIsNone(parse_percentage("150%"))
        self.assertIsNone(parse_percentage("-10%"))
        self.assertIsNone(parse_percentage(True))

        pol_ext = extract_document_fields(
            {
                "text": (
                    "SURAKSHA HEALTH INSURANCE POLICY SCHEDULE\n"
                    "Policy Number: SUR-HLT-2026-09999\n"
                    "Policy Status: ACTIVE\n"
                    "Sum Insured: Rs. 3,00,000.00\n"
                    "Room Rent Limit: Rs. 4,000.00 per day\n"
                    "Co-Payment Percentage: 100%\n"
                    "Annual Deductible: Rs. 15,000.00\n"
                    "ICU Room Limit: Rs. 8,000.00 per day\n"
                    "Disease Sub-Limit: Rs. 40,000.00\n"
                ),
                "ocr_confidence": 1.0,
                "tables": [],
            },
            "policy_schedule",
        )
        f = pol_ext["fields"]
        self.assertEqual(f["co_payment_pct"], 100.0)
        self.assertEqual(f["deductible"], 15000.0)
        self.assertEqual(f["icu_limit_per_day"], 8000.0)
        self.assertEqual(f["disease_sublimit"], 40000.0)

    def test_deductible_icu_limit_and_disease_sublimit_end_to_end(self) -> None:
        calc = calculate_payout(
            stay_days=3,
            room_rent_per_day=3000.0,
            doctor_nursing=25000.0,
            medicines=15000.0,
            consumables=4000.0,
            sum_insured=500000.0,
            room_rent_limit=5000.0,
            co_payment_pct=0.0,
            consumables_covered=True,
            deductible=10000.0,
            icu_excess_deduction=9000.0,
            disease_sublimit=30000.0,
        )
        # Reconciled = 9000 + 25000 + 15000 + 4000 = 53000
        # After ICU excess (9000) = 44000 -> after deductible (10000) = 34000 -> capped at disease_sublimit (30000)
        self.assertEqual(calc["icu_excess_deduction"], 9000.0)
        self.assertEqual(calc["deductible_deduction"], 10000.0)
        self.assertEqual(calc["disease_sublimit_deduction"], 4000.0)
        self.assertEqual(calc["expected_payout"], 30000.0)

        bill_ext = extract_document_fields(
            {
                "text": (
                    "FINAL ITEMIZED HOSPITAL BILL\n"
                    "Room Rent Per Day: Rs. 3,000.00\n"
                    "ICU Stay Days: 1 Days\n"
                    "ICU Charge Per Day: Rs. 17,000.00\n"
                    "GRAND TOTAL (INR): Rs. 53,000.00\n"
                ),
                "ocr_confidence": 1.0,
                "tables": [],
            },
            "hospital_bill",
        )
        self.assertEqual(bill_ext["fields"]["icu_days"], 1)
        self.assertEqual(bill_ext["fields"]["icu_charge_per_day"], 17000.0)

        pol_res = PolicyCheckExecutor().execute(
            {
                "admission_date": "2026-01-10",
                "room_rent_per_day": 3000.0,
                "icu_days": 1,
                "icu_charge_per_day": 17000.0,
                "policy_record": {
                    "policy_id": "SUR-HLT-2026-01001",
                    "policy_status": "active",
                    "policy_start_date": "2025-04-01",
                    "policy_end_date": "2026-03-31",
                    "sum_insured": 500000.0,
                    "room_rent_limit": 5000.0,
                    "icu_limit_per_day": 8000.0,
                    "deductible": 10000.0,
                    "disease_sublimit": 30000.0,
                    "co_payment_pct": 0.0,
                    "consumables_covered": True,
                    "exclusions": ["Cosmetic & Experimental Treatments"],
                },
            }
        )
        self.assertTrue(pol_res["valid"])
        self.assertEqual(pol_res["icu_excess_deduction"], 9000.0)
        med = MedicalCodeCheckExecutor().execute(["J18.9"], ["PROC-PULM-118"])
        pay = PayoutCalculatorExecutor().execute(
            {
                "stay_days": 3,
                "room_rent_per_day": 3000.0,
                "doctor_nursing": 25000.0,
                "medicines": 15000.0,
                "consumables": 4000.0,
                "printed_bill_total": 53000.0,
            },
            pol_res,
            med,
        )
        self.assertEqual(pay["provisional_payout"], 30000.0)
        self.assertEqual(pay["recommended_action"], RecommendedAction.RECOMMEND_APPROVAL_WITH_DEDUCTIONS.value)

    def test_waiting_period_and_explicit_exclusion_vs_ped_and_cosmetic_boilerplate(self) -> None:
        base_claim = {
            "admission_date": "2025-07-15",
            "room_rent_per_day": 3500.0,
            "stay_days": 3,
            "doctor_nursing": 20000.0,
            "medicines": 10000.0,
            "consumables": 2000.0,
            "printed_bill_total": 42500.0,
        }
        med = MedicalCodeCheckExecutor().execute(["J18.9"], ["PROC-PULM-118"])

        # 30-day initial waiting period violated (14 days elapsed) -> RECOMMEND_REJECTION
        pol_wait = PolicyCheckExecutor().execute(
            {
                **base_claim,
                "policy_record": {
                    "policy_id": "SUR-HLT-2026-01111",
                    "policy_status": "active",
                    "policy_start_date": "2025-07-01",
                    "policy_end_date": "2026-06-30",
                    "sum_insured": 500000.0,
                    "room_rent_limit": 5000.0,
                    "co_payment_pct": 0.0,
                    "consumables_covered": True,
                    "exclusions": ["Cosmetic & Experimental Treatments", "30-Day Initial Waiting Period"],
                },
            }
        )
        self.assertFalse(pol_wait["valid"])
        self.assertFalse(pol_wait["ped_review_required"])
        self.assertTrue(pol_wait["waiting_period_violated"])
        pay_wait = PayoutCalculatorExecutor().execute(base_claim, pol_wait, med)
        self.assertEqual(pay_wait["recommended_action"], RecommendedAction.RECOMMEND_REJECTION.value)
        self.assertEqual(pay_wait["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)

        # PED waiting period remains escalated for human adjudication
        pol_ped = PolicyCheckExecutor().execute(
            {
                **base_claim,
                "policy_record": {
                    "policy_id": "SUR-HLT-2026-01112",
                    "policy_status": "active",
                    "policy_start_date": "2025-07-01",
                    "policy_end_date": "2026-06-30",
                    "sum_insured": 500000.0,
                    "room_rent_limit": 5000.0,
                    "co_payment_pct": 0.0,
                    "consumables_covered": True,
                    "exclusions": ["Cosmetic & Experimental Treatments", "24-Month Waiting Period on Pre-Existing Conditions (PED)"],
                },
            }
        )
        self.assertTrue(pol_ped["valid"])
        self.assertTrue(pol_ped["ped_review_required"])
        pay_ped = PayoutCalculatorExecutor().execute(base_claim, pol_ped, med)
        self.assertEqual(pay_ped["recommended_action"], RecommendedAction.RECOMMEND_ESCALATION.value)

        # Explicit procedure exclusion (even when wrapped across two lines with trailing colon) -> RECOMMEND_REJECTION
        wrapped_excl = extract_document_fields(
            {
                "text": (
                    "SURAKSHA HEALTH INSURANCE POLICY SCHEDULE\n"
                    "Policy Number: SUR-HLT-2026-01113\n"
                    "Policy Status: ACTIVE\n"
                    "Sum Insured: Rs. 5,00,000.00\n"
                    "Room Rent Limit: Rs. 5,000.00 per day\n"
                    "Co-Payment Percentage: 0%\n"
                    "Policy Exclusions:\n"
                    "Cosmetic & Experimental Treatments; Explicit Policy Exclusion:\n"
                    "Unproven / Non-Payable Elective Procedure\n"
                ),
                "ocr_confidence": 1.0,
                "tables": [],
            },
            "policy_schedule",
        )
        self.assertTrue(
            any("explicit policy exclusion" in e.lower() for e in wrapped_excl["fields"].get("exclusions", []))
        )

        # Explicit procedure exclusion -> RECOMMEND_REJECTION (unlike benign Cosmetic boilerplate alone)
        pol_excl = PolicyCheckExecutor().execute(
            {
                **base_claim,
                "policy_record": {
                    "policy_id": "SUR-HLT-2026-01113",
                    "policy_status": "active",
                    "policy_start_date": "2025-01-01",
                    "policy_end_date": "2025-12-31",
                    "sum_insured": 500000.0,
                    "room_rent_limit": 5000.0,
                    "co_payment_pct": 0.0,
                    "consumables_covered": True,
                    "exclusions": ["Cosmetic & Experimental Treatments", "Explicit Policy Exclusion: Unproven / Non-Payable Elective Procedure"],
                },
            }
        )
        self.assertFalse(pol_excl["valid"])
        self.assertTrue(pol_excl["non_covered_exclusion"])
        pay_excl = PayoutCalculatorExecutor().execute(base_claim, pol_excl, med)
        self.assertEqual(pay_excl["recommended_action"], RecommendedAction.RECOMMEND_REJECTION.value)

    def test_claim_history_store_duplicate_overlap_and_cumulative_si(self) -> None:
        store = ClaimHistoryStore()
        store.seed_policy_utilization("SUR-HLT-2026-01325", 250000.0)
        self.assertEqual(store.get_utilized_sum_insured("SUR-HLT-2026-01325"), 250000.0)

        store.record_claim(
            claim_id="CLM-1",
            patient_id="PAT-1325",
            policy_id="SUR-HLT-2026-01325",
            admission_date="2025-06-10",
            discharge_date="2025-06-14",
            provisional_payout=50000.0,
        )
        self.assertEqual(store.get_utilized_sum_insured("SUR-HLT-2026-01325"), 300000.0)
        self.assertEqual(store.get_utilized_sum_insured("SUR-HLT-2026-01325", exclude_claim_id="CLM-1"), 250000.0)

        # Idempotent re-record does not double-count
        store.record_claim(
            claim_id="CLM-1",
            patient_id="PAT-1325",
            policy_id="SUR-HLT-2026-01325",
            admission_date="2025-06-10",
            discharge_date="2025-06-14",
            provisional_payout=50000.0,
        )
        self.assertEqual(store.get_utilized_sum_insured("SUR-HLT-2026-01325"), 300000.0)

        overlaps = store.find_overlapping_claims(
            patient_id="PAT-1325",
            admission_date="2025-06-12",
            discharge_date="2025-06-15",
            exclude_claim_id="CLM-2",
        )
        self.assertEqual(len(overlaps), 1)
        fraud = FraudScoreExecutor().execute({"stay_days": 3}, overlapping_claims=overlaps)
        self.assertEqual(fraud["fraud_risk_level"], "high")
        self.assertIn("overlapping_admission_duplicate_claim_attempt", fraud["indicators"])
        self.assertFalse(fraud["confirmed_fraud"])

    def test_fraud_unreadable_amounts_guard_preserves_legitimate_fraud_rules(self) -> None:
        # Unreadable obscured bill must not false-trigger consumables ratio on partial totals
        unreadable_res = FraudScoreExecutor().execute(
            {
                "stay_days": 3,
                "room_rent_per_day": 0.0,
                "doctor_nursing": 0.0,
                "medicines": 0.0,
                "consumables": 4500.0,
                "unreadable_amounts": True,
            },
            consistency_issues=[{"issue_type": "unreadable_bill_amounts", "details": "Obscured"}],
        )
        self.assertEqual(unreadable_res["fraud_risk_level"], "low")
        self.assertEqual(unreadable_res["indicators"], [])

        # Legitimate readable >30% + exact 5000 multiples still triggers high fraud risk
        legit_fraud = FraudScoreExecutor().execute(
            {
                "stay_days": 2,
                "room_rent_per_day": 5000.0,
                "doctor_nursing": 65000.0,
                "medicines": 25000.0,
                "consumables": 60000.0,
                "diagnosis_codes": ["A97.1"],
            }
        )
        self.assertEqual(legit_fraud["fraud_risk_level"], "high")
        self.assertIn("high_consumables_ratio_over_30pct", legit_fraud["indicators"])


if __name__ == "__main__":
    unittest.main()
