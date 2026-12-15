"""Specialized Executors for the Suraksha Planner-Executor pipeline.

Implements the four downstream executors defined in ExecutorName:
  - PolicyCheckExecutor
  - MedicalCodeCheckExecutor
  - FraudScoreExecutor
  - PayoutCalculatorExecutor

Automated executors never issue final claim approvals or rejections. They
surface distinct diagnostic flags, provisional payout calculations, deduction
explanations, and supporting evidence under ``PENDING_HUMAN_DECISION``.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from suraksha_claim_processor.financials import (
    TEMPLATE_BY_ICD10,
    VALID_ICD10_CODES,
    VALID_PROCEDURE_CODES,
    calculate_payout,
)
from suraksha_claim_processor.human_review import (
    WORKFLOW_PENDING_HUMAN_DECISION,
    IssueCategory,
    RecommendedAction,
)


def _dedup_preserve(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


class PolicyCheckExecutor:
    """Validate policy eligibility, active dates, room limits, co-pay, and exclusions."""

    POLICY_ID_RE = re.compile(r"^SUR-HLT-\d{4}-\d{3,6}$")

    def execute(
        self,
        claim_data: dict[str, Any],
        policy_record: dict[str, Any] | None = None,
        *,
        prior_utilized_sum_insured: float | None = None,
    ) -> dict[str, Any]:
        policy = policy_record if policy_record is not None else (claim_data.get("policy_record") or {})
        if not isinstance(policy, dict) or not policy:
            return {
                "status": "failed",
                "executor": "policy_check",
                "valid": False,
                "policy_status": "missing",
                "policy_id": "",
                "sum_insured": 0.0,
                "prior_utilized_sum_insured": 0.0,
                "room_rent_limit": 0.0,
                "icu_limit_per_day": None,
                "icu_excess_deduction": 0.0,
                "disease_sublimit": None,
                "deductible": 0.0,
                "co_payment_pct": 0.0,
                "consumables_covered": False,
                "exclusions": [],
                "ped_review_required": False,
                "waiting_period_violated": False,
                "non_covered_exclusion": False,
                "issue_categories": [
                    IssueCategory.MISSING_POLICY_INFORMATION.value,
                    IssueCategory.POLICY_VALIDATION_FAILED.value,
                ],
                "reasons": ["Missing policy record information"],
            }

        policy_id = str(policy.get("policy_id") or claim_data.get("policy_id") or "").strip()
        policy_status = str(policy.get("policy_status") or "").lower().strip()
        adm_date_str = claim_data.get("admission_date")
        pol_start_str = policy.get("policy_start_date")
        pol_end_str = policy.get("policy_end_date")

        reasons: list[str] = []
        issue_categories: list[str] = []
        valid = True
        is_expired = False
        is_missing = False
        parsed_adm_date: dt.date | None = None
        parsed_p_start: dt.date | None = None

        if not policy_id:
            valid = False
            is_missing = True
            reasons.append("Missing policy identifier")
        elif not self.POLICY_ID_RE.match(policy_id) or policy_status == "invalid":
            valid = False
            reasons.append("Policy number format or status is invalid")

        if policy_status == "expired":
            valid = False
            is_expired = True
            reasons.append("Policy coverage status is expired")
        elif not policy_status:
            valid = False
            is_missing = True
            reasons.append("Missing policy coverage status")
        elif policy_status not in ("active", "expired", "invalid"):
            valid = False
            reasons.append(f"Unrecognized policy coverage status: {policy_status}")

        if not pol_start_str or not pol_end_str:
            valid = False
            is_missing = True
            reasons.append("Missing policy coverage start/end dates")
        elif adm_date_str:
            try:
                adm = dt.date.fromisoformat(adm_date_str)
                p_start = dt.date.fromisoformat(pol_start_str)
                p_end = dt.date.fromisoformat(pol_end_str)
                parsed_adm_date = adm
                parsed_p_start = p_start
                if adm > p_end:
                    valid = False
                    is_expired = True
                    reasons.append(
                        f"Admission date {adm_date_str} occurred after policy expiry ({pol_end_str})"
                    )
                elif adm < p_start:
                    valid = False
                    reasons.append(
                        f"Admission date {adm_date_str} precedes policy start date ({pol_start_str})"
                    )
            except ValueError:
                valid = False
                reasons.append("Unable to parse policy/admission dates cleanly")

        raw_si = policy.get("sum_insured")
        raw_rl = policy.get("room_rent_limit")
        raw_cp = policy.get("co_payment_pct")
        if raw_si is None or raw_rl is None or raw_cp is None:
            valid = False
            is_missing = True
            reasons.append("Missing sum_insured / room_rent_limit / co_payment_pct")
        elif float(raw_si) <= 0 or float(raw_rl) <= 0:
            valid = False
            reasons.append("Non-positive sum_insured or room_rent_limit")

        room_limit = float(raw_rl) if raw_rl is not None else 0.0
        room_rent = float(claim_data.get("room_rent_per_day") or 0.0)
        co_pay = float(raw_cp) if raw_cp is not None else 0.0
        consumables_covered = bool(policy.get("consumables_covered", True))
        exclusions = [str(x) for x in (policy.get("exclusions") or [])]

        deductible = float(policy.get("deductible") or 0.0)
        icu_limit = float(policy["icu_limit_per_day"]) if policy.get("icu_limit_per_day") is not None else None
        disease_sublimit = float(policy["disease_sublimit"]) if policy.get("disease_sublimit") is not None else None
        prior_si = (
            float(prior_utilized_sum_insured)
            if prior_utilized_sum_insured is not None
            else float(policy.get("prior_utilized_sum_insured") or claim_data.get("prior_utilized_sum_insured") or 0.0)
        )
        icu_days = int(claim_data.get("icu_days") or 0)
        icu_charge_per_day = float(claim_data.get("icu_charge_per_day") or 0.0)
        icu_excess = (
            round((icu_charge_per_day - icu_limit) * icu_days, 2)
            if valid and icu_limit is not None and icu_days > 0 and icu_charge_per_day > icu_limit
            else 0.0
        )

        # Initial waiting-period enforcement (distinct from PED escalation)
        waiting_period_violated = bool(policy.get("waiting_period_violated", False))
        has_initial_wait = any(
            "initial waiting period" in ex.lower() or "30-day" in ex.lower()
            for ex in exclusions
        )
        if has_initial_wait and parsed_adm_date is not None and parsed_p_start is not None:
            elapsed_days = (parsed_adm_date - parsed_p_start).days
            if 0 <= elapsed_days < 30:
                waiting_period_violated = True
        if waiting_period_violated:
            valid = False
            days_note = (
                f"{(parsed_adm_date - parsed_p_start).days} days"
                if parsed_adm_date is not None and parsed_p_start is not None
                else "under 30 days"
            )
            reasons.append(f"30-day initial waiting period violated (elapsed: {days_note})")

        # Explicit procedure/treatment exclusion (distinct from standard consumables/cosmetic boilerplate)
        explicit_excl_matches = [
            ex for ex in exclusions
            if any(tok in ex.lower() for tok in ("explicit policy exclusion", "non-payable elective", "unproven"))
        ]
        non_covered_excl = bool(explicit_excl_matches)
        if non_covered_excl:
            valid = False
            reasons.append(f"Excluded non-covered treatment: {'; '.join(explicit_excl_matches)}")

        if valid and room_limit > 0 and room_rent > room_limit:
            reasons.append(
                f"Room rent INR {room_rent:,.2f}/day exceeds limit INR {room_limit:,.2f}/day; proportionate deduction applies"
            )
        if valid and icu_excess > 0 and icu_limit is not None:
            reasons.append(
                f"ICU charge INR {icu_charge_per_day:,.2f}/day exceeds limit INR {icu_limit:,.2f}/day ({icu_days} day(s))"
            )
        if valid and deductible > 0:
            reasons.append(f"Annual deductible of INR {deductible:,.2f} applies")
        if valid and disease_sublimit is not None:
            reasons.append(f"Disease sub-limit cap of INR {disease_sublimit:,.2f} applies")
        if valid and prior_si > 0 and raw_si is not None:
            rem_si = max(0.0, float(raw_si) - prior_si)
            reasons.append(f"Prior utilized sum insured INR {prior_si:,.2f} leaves remaining balance INR {rem_si:,.2f}")
        if valid and co_pay > 0:
            reasons.append(f"Co-payment of {co_pay:.0f}% applies")
        if valid and not consumables_covered:
            reasons.append("Non-medical consumables excluded per policy schedule")

        ped_review = any(
            "ped" in ex.lower()
            or "pre-existing" in ex.lower()
            or ("waiting period" in ex.lower() and "initial" not in ex.lower() and "30-day" not in ex.lower())
            for ex in exclusions
        )
        if ped_review:
            reasons.append("Policy carries PED waiting period requiring human adjudication")

        if is_missing:
            issue_categories.append(IssueCategory.MISSING_POLICY_INFORMATION.value)
        if is_expired:
            issue_categories.append(IssueCategory.POLICY_EXPIRED.value)
        if not valid:
            issue_categories.append(IssueCategory.POLICY_VALIDATION_FAILED.value)

        effective_status = (
            "active"
            if valid
            else ("expired" if is_expired else ("missing" if is_missing else "invalid"))
        )

        return {
            "status": "success",
            "executor": "policy_check",
            "valid": valid,
            "policy_status": effective_status,
            "policy_id": policy_id,
            "sum_insured": float(raw_si) if raw_si is not None else 0.0,
            "prior_utilized_sum_insured": prior_si,
            "room_rent_limit": room_limit,
            "icu_limit_per_day": icu_limit,
            "icu_excess_deduction": icu_excess,
            "disease_sublimit": disease_sublimit,
            "deductible": deductible,
            "co_payment_pct": co_pay,
            "consumables_covered": consumables_covered,
            "exclusions": exclusions,
            "ped_review_required": ped_review,
            "waiting_period_violated": waiting_period_violated,
            "non_covered_exclusion": non_covered_excl,
            "issue_categories": _dedup_preserve(issue_categories),
            "reasons": reasons,
        }


class MedicalCodeCheckExecutor:
    """Validate ICD-10 diagnosis codes, procedure codes, and clinical consistency."""

    def execute(
        self,
        diagnosis_codes: list[str],
        procedure_codes: list[str],
        consistency_issues: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        unrecognized_diag = [c for c in diagnosis_codes if c not in VALID_ICD10_CODES]
        unrecognized_proc = [c for c in procedure_codes if c not in VALID_PROCEDURE_CODES]
        inconsistent_diag = any(
            issue.get("issue_type") == "diagnosis_mismatch"
            for issue in (consistency_issues or [])
        )

        valid = not unrecognized_diag and not unrecognized_proc and not inconsistent_diag
        reasons: list[str] = []
        if unrecognized_diag:
            reasons.append(f"Unrecognized ICD-10 diagnosis codes: {unrecognized_diag}")
        if unrecognized_proc:
            reasons.append(f"Unrecognized procedure codes: {unrecognized_proc}")
        if inconsistent_diag:
            reasons.append("Diagnosis codes conflict across submitted claim documents")

        return {
            "status": "success",
            "executor": "medical_code_check",
            "valid": valid,
            "unrecognized_codes": unrecognized_diag + unrecognized_proc,
            "inconsistent_diagnosis": inconsistent_diag,
            "requires_human_review": not valid,
            "issue_categories": [] if valid else [IssueCategory.MEDICAL_VALIDATION_FAILED.value],
            "reasons": reasons,
        }


class FraudScoreExecutor:
    """Assess non-conclusive fraud-risk indicators without establishing confirmed fraud."""

    def execute(
        self,
        claim_data: dict[str, Any],
        consistency_issues: list[dict[str, Any]] | None = None,
        duplicate_documents: list[str] | None = None,
        *,
        overlapping_claims: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        indicators: list[str] = []
        score = 0.0

        issues = consistency_issues or []
        issue_types = {i.get("issue_type") for i in issues}
        is_unreadable = bool(claim_data.get("unreadable_amounts")) or ("unreadable_bill_amounts" in issue_types)

        if "hospital_bill" in (duplicate_documents or []) or "duplicate_bill" in issue_types:
            indicators.append("duplicate_hospital_bill_submitted")
            score += 0.35

        if overlapping_claims:
            indicators.append("overlapping_admission_duplicate_claim_attempt")
            score += 0.65

        if claim_data.get("duplicate_procedure_codes") or "duplicate_procedure_line_item" in issue_types:
            indicators.append("duplicate_procedure_line_item")
            score += 0.30

        if "bill_total_mismatch" in issue_types:
            indicators.append("bill_arithmetic_discrepancy")
            score += 0.25

        cross_doc_types = {
            "patient_id_mismatch",
            "policy_id_mismatch",
            "date_conflict",
            "hospital_name_mismatch",
            "stay_days_mismatch",
            "diagnosis_mismatch",
        }
        if issue_types & cross_doc_types:
            indicators.append("cross_document_discrepancy")
            score += 0.25

        room_per_day = float(claim_data.get("room_rent_per_day") or 0.0)
        stay_days = int(claim_data.get("stay_days") or 1)
        doc_nurs = float(claim_data.get("doctor_nursing") or 0.0)
        meds = float(claim_data.get("medicines") or 0.0)
        cons = float(claim_data.get("consumables") or 0.0)
        reconciled = room_per_day * stay_days + doc_nurs + meds + cons

        # Guard monetary benchmark / ratio / rounding heuristics when core bill amounts are unreadable
        if not is_unreadable:
            diag_codes = claim_data.get("diagnosis_codes") or []
            if diag_codes and diag_codes[0] in TEMPLATE_BY_ICD10:
                tpl = TEMPLATE_BY_ICD10[diag_codes[0]]
                expected_typical = (
                    tpl.typical_room_rate * stay_days
                    + tpl.typical_doctor_nursing
                    + tpl.typical_medicines
                    + tpl.typical_consumables
                )
                if reconciled >= expected_typical * 2.1:
                    indicators.append("statistical_billing_outlier_above_benchmark")
                    score += 0.45

            if reconciled > 0 and (cons / reconciled) > 0.30:
                indicators.append("high_consumables_ratio_over_30pct")
                score += 0.35

            monetary_vals = [room_per_day, doc_nurs, meds, cons]
            if all(v >= 5000 and abs(v % 5000) < 1e-6 for v in monetary_vals):
                indicators.append("exact_round_thousand_amounts")
                score += 0.25

        score = round(min(1.0, score), 3)
        if score >= 0.55:
            risk_level = "high"
        elif score >= 0.25:
            risk_level = "medium"
        else:
            risk_level = "low"

        flagged = risk_level in ("medium", "high")
        return {
            "status": "success",
            "executor": "fraud_score",
            "risk_score": score,
            "fraud_risk_level": risk_level,
            "indicators": indicators,
            "confirmed_fraud": False,  # Risk indicators never assert or establish verified fraud
            "fraud_established": False,
            "requires_human_review": flagged,
            "issue_categories": [IssueCategory.FRAUD_RISK_FLAGGED.value] if flagged else [],
        }


def _explain_deductions(
    calc: dict[str, float],
    policy_result: dict[str, Any],
) -> list[str]:
    explanations: list[str] = []
    if calc["room_rent_excess_deduction"] > 0:
        explanations.append(
            f"Room rent excess deduction: INR {calc['room_rent_excess_deduction']:,.2f} "
            f"(exceeds limit of INR {float(policy_result.get('room_rent_limit') or 0):,.2f}/day)"
        )
    if calc["proportionate_deduction"] > 0:
        explanations.append(
            f"Proportionate deduction on doctor/nursing charges: INR {calc['proportionate_deduction']:,.2f}"
        )
    if calc["excluded_consumables_deduction"] > 0:
        explanations.append(
            f"Non-medical consumables excluded: INR {calc['excluded_consumables_deduction']:,.2f}"
        )
    if calc.get("icu_excess_deduction", 0.0) > 0:
        explanations.append(
            f"ICU sub-limit excess deduction: INR {calc['icu_excess_deduction']:,.2f}"
        )
    if calc.get("deductible_deduction", 0.0) > 0:
        explanations.append(
            f"Annual policy deductible applied: INR {calc['deductible_deduction']:,.2f}"
        )
    if calc.get("disease_sublimit_deduction", 0.0) > 0:
        explanations.append(
            f"Disease sub-limit cap deduction: INR {calc['disease_sublimit_deduction']:,.2f}"
        )
    if calc["sum_insured_cap_deduction"] > 0:
        explanations.append(
            f"Sum insured cap deduction: INR {calc['sum_insured_cap_deduction']:,.2f}"
        )
    if calc["co_payment_deduction"] > 0:
        explanations.append(
            f"Co-payment deduction ({float(policy_result.get('co_payment_pct') or 0):.0f}%): "
            f"INR {calc['co_payment_deduction']:,.2f}"
        )
    return explanations


class PayoutCalculatorExecutor:
    """Compute provisional payout, explain deductions, and prepare evidence for human decision.

    This executor never independently approves or rejects a claim. Its workflow
    outcome is always ``PENDING_HUMAN_DECISION`` until an authorized human claims
    officer records an explicit ``HumanDecision``.
    """

    _BILL_ISSUE_TYPES = {
        "bill_total_mismatch",
        "duplicate_bill",
        "duplicate_procedure_line_item",
        "unreadable_bill_amounts",
        "stay_days_mismatch",
    }

    def execute(
        self,
        claim_data: dict[str, Any],
        policy_result: dict[str, Any],
        medical_result: dict[str, Any],
        fraud_result: dict[str, Any] | None = None,
        consistency_issues: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        issues = consistency_issues or []
        fraud_res = fraud_result or {}
        issue_categories: list[str] = []
        validation_failures: list[str] = []

        # Collect upstream validation & risk categories
        issue_categories.extend(policy_result.get("issue_categories") or [])
        if not policy_result.get("valid", False):
            for r in policy_result.get("reasons") or []:
                validation_failures.append(r)

        if not medical_result.get("valid", True):
            issue_categories.append(IssueCategory.MEDICAL_VALIDATION_FAILED.value)
            validation_failures.extend(medical_result.get("reasons") or ["Medical validation failed"])

        if fraud_res.get("requires_human_review"):
            issue_categories.append(IssueCategory.FRAUD_RISK_FLAGGED.value)

        # Verify mandatory policy fields before computing provisional payout
        required_policy_keys = (
            "valid",
            "policy_status",
            "sum_insured",
            "room_rent_limit",
            "co_payment_pct",
            "consumables_covered",
        )
        missing_policy_keys = [k for k in required_policy_keys if k not in policy_result]
        if missing_policy_keys or policy_result.get("policy_status") == "missing":
            if IssueCategory.MISSING_POLICY_INFORMATION.value not in issue_categories:
                issue_categories.append(IssueCategory.MISSING_POLICY_INFORMATION.value)
            if IssueCategory.POLICY_VALIDATION_FAILED.value not in issue_categories:
                issue_categories.append(IssueCategory.POLICY_VALIDATION_FAILED.value)
            issue_categories.append(IssueCategory.HUMAN_DECISION_PENDING.value)
            msg = f"Missing policy information: {missing_policy_keys or ['policy_record']}"
            if msg not in validation_failures:
                validation_failures.append(msg)
            return {
                "status": "failed",
                "executor": "payout_calculator",
                "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
                "outcome": WORKFLOW_PENDING_HUMAN_DECISION,
                "final_decision": None,
                "recommended_action": RecommendedAction.RECOMMEND_ESCALATION.value,
                "requires_human_review": True,
                "issue_categories": _dedup_preserve(issue_categories),
                "validation_failures": validation_failures,
                "deduction_explanations": [],
                "human_review_reasons": validation_failures,
                "provisional_payout": 0.0,
                "expected_eligible_amount": 0.0,
                "expected_deductions": 0.0,
                "expected_payout": 0.0,
                "supporting_evidence": {
                    "policy_validation": policy_result,
                    "medical_validation": medical_result,
                    "fraud_assessment": fraud_res,
                    "consistency_issues": issues,
                    "validation_failures": validation_failures,
                },
            }

        # Validate numeric claim inputs and bill arithmetic independently
        try:
            stay_days = claim_data["stay_days"]
            room_rent = float(claim_data["room_rent_per_day"])
            doc_nurs = float(claim_data["doctor_nursing"])
            meds = float(claim_data["medicines"])
            cons = float(claim_data["consumables"])
            computed_total = round(int(stay_days) * room_rent + doc_nurs + meds + cons, 2)
        except (KeyError, TypeError, ValueError) as exc:
            issue_categories.append(IssueCategory.BILL_DISCREPANCY.value)
            issue_categories.append(IssueCategory.HUMAN_DECISION_PENDING.value)
            msg = f"Invalid or missing claim billing fields: {exc}"
            validation_failures.append(msg)
            return {
                "status": "failed",
                "executor": "payout_calculator",
                "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
                "outcome": WORKFLOW_PENDING_HUMAN_DECISION,
                "final_decision": None,
                "recommended_action": RecommendedAction.RECOMMEND_ESCALATION.value,
                "requires_human_review": True,
                "issue_categories": _dedup_preserve(issue_categories),
                "validation_failures": validation_failures,
                "deduction_explanations": [],
                "human_review_reasons": validation_failures,
                "provisional_payout": 0.0,
                "expected_eligible_amount": 0.0,
                "expected_deductions": 0.0,
                "expected_payout": 0.0,
                "supporting_evidence": {
                    "policy_validation": policy_result,
                    "medical_validation": medical_result,
                    "fraud_assessment": fraud_res,
                    "consistency_issues": issues,
                    "validation_failures": validation_failures,
                },
            }

        bill_discrepancies: list[str] = []
        printed_tot = claim_data.get("printed_bill_total")
        line_sum = claim_data.get("line_items_sum")
        if printed_tot is not None and abs(float(printed_tot) - computed_total) > 1.0:
            bill_discrepancies.append(
                f"Invalid bill total: printed total {float(printed_tot):.2f} does not match component sum {computed_total:.2f}"
            )
        has_full_line_items = (
            (claim_data["line_items_count"] or 0) >= 8
            if "line_items_count" in claim_data
            else True
        )
        if (
            line_sum is not None
            and (printed_tot is None or has_full_line_items)
            and abs(float(line_sum) - computed_total) > 1.0
        ):
            if not bill_discrepancies:
                bill_discrepancies.append(
                    f"Invalid bill total: line items sum {float(line_sum):.2f} does not match component sum {computed_total:.2f}"
                )

        for iss in issues:
            itype = str(iss.get("issue_type") or "")
            if itype in self._BILL_ISSUE_TYPES:
                issue_categories.append(IssueCategory.BILL_DISCREPANCY.value)
            msg = iss.get("details") or itype
            if msg not in bill_discrepancies and msg not in validation_failures:
                bill_discrepancies.append(msg)

        if bill_discrepancies:
            issue_categories.append(IssueCategory.BILL_DISCREPANCY.value)
            validation_failures.extend(bill_discrepancies)

        escalation_reasons: list[str] = []
        if policy_result.get("ped_review_required"):
            escalation_reasons.append("PED waiting-period adjudication required")
        escalation_reasons.extend(validation_failures)
        if fraud_res.get("requires_human_review"):
            escalation_reasons.append(
                f"Fraud risk level '{fraud_res.get('fraud_risk_level')}' with indicators: {fraud_res.get('indicators')}"
            )
        escalation_reasons = _dedup_preserve(escalation_reasons)

        policy_valid = bool(policy_result.get("valid", False))
        has_escalation_flags = bool(escalation_reasons)
        hold_provisional = (not policy_valid) or has_escalation_flags

        try:
            raw_sublimit = policy_result.get("disease_sublimit")
            calc = calculate_payout(
                stay_days=stay_days,
                room_rent_per_day=room_rent,
                doctor_nursing=doc_nurs,
                medicines=meds,
                consumables=cons,
                sum_insured=float(policy_result["sum_insured"]),
                prior_utilized_sum_insured=float(policy_result.get("prior_utilized_sum_insured") or 0.0),
                room_rent_limit=float(policy_result["room_rent_limit"]),
                co_payment_pct=float(policy_result["co_payment_pct"]),
                consumables_covered=bool(policy_result["consumables_covered"]),
                policy_status=str(policy_result["policy_status"]),
                deductible=float(policy_result.get("deductible") or 0.0),
                icu_excess_deduction=float(policy_result.get("icu_excess_deduction") or 0.0),
                disease_sublimit=float(raw_sublimit) if raw_sublimit is not None else None,
                hold_or_reject=hold_provisional,
            )
        except ValueError as exc:
            issue_categories.append(IssueCategory.BILL_DISCREPANCY.value)
            issue_categories.append(IssueCategory.HUMAN_DECISION_PENDING.value)
            validation_failures.append(str(exc))
            return {
                "status": "failed",
                "executor": "payout_calculator",
                "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
                "outcome": WORKFLOW_PENDING_HUMAN_DECISION,
                "final_decision": None,
                "recommended_action": RecommendedAction.RECOMMEND_ESCALATION.value,
                "requires_human_review": True,
                "issue_categories": _dedup_preserve(issue_categories),
                "validation_failures": validation_failures,
                "deduction_explanations": [],
                "human_review_reasons": _dedup_preserve(validation_failures),
                "provisional_payout": 0.0,
                "expected_eligible_amount": 0.0,
                "expected_deductions": 0.0,
                "expected_payout": 0.0,
                "supporting_evidence": {
                    "policy_validation": policy_result,
                    "medical_validation": medical_result,
                    "fraud_assessment": fraud_res,
                    "consistency_issues": issues,
                    "validation_failures": validation_failures,
                },
            }

        if not policy_valid:
            if IssueCategory.MISSING_POLICY_INFORMATION.value in issue_categories:
                recommended_action = RecommendedAction.RECOMMEND_ESCALATION.value
            else:
                recommended_action = RecommendedAction.RECOMMEND_REJECTION.value
            provisional_payout = 0.0
        elif has_escalation_flags:
            recommended_action = RecommendedAction.RECOMMEND_ESCALATION.value
            provisional_payout = 0.0
        elif calc["expected_deductions"] > 0:
            recommended_action = RecommendedAction.RECOMMEND_APPROVAL_WITH_DEDUCTIONS.value
            provisional_payout = calc["net_calculated_payout"]
        else:
            recommended_action = RecommendedAction.RECOMMEND_APPROVAL.value
            provisional_payout = calc["net_calculated_payout"]

        deduction_explanations = _explain_deductions(calc, policy_result)
        issue_categories.append(IssueCategory.HUMAN_DECISION_PENDING.value)

        supporting_evidence = {
            "policy_validation": {
                "valid": policy_valid,
                "policy_status": policy_result.get("policy_status"),
                "reasons": policy_result.get("reasons", []),
            },
            "medical_validation": {
                "valid": medical_result.get("valid", True),
                "reasons": medical_result.get("reasons", []),
            },
            "fraud_assessment": {
                "fraud_risk_level": fraud_res.get("fraud_risk_level", "low"),
                "indicators": fraud_res.get("indicators", []),
                "confirmed_fraud": False,
            },
            "consistency_issues": issues,
            "validation_failures": validation_failures,
            "deduction_explanations": deduction_explanations,
            "provisional_financials": {
                **calc,
                "provisional_payout": provisional_payout,
            },
        }

        return {
            "status": "success",
            "executor": "payout_calculator",
            "workflow_status": WORKFLOW_PENDING_HUMAN_DECISION,
            "outcome": WORKFLOW_PENDING_HUMAN_DECISION,
            "final_decision": None,
            "recommended_action": recommended_action,
            "requires_human_review": True,
            "issue_categories": _dedup_preserve(issue_categories),
            "validation_failures": validation_failures,
            "deduction_explanations": deduction_explanations,
            "human_review_reasons": escalation_reasons,
            "provisional_payout": provisional_payout,
            "supporting_evidence": supporting_evidence,
            **calc,
            # Until an authorized human officer approves, authorized/expected payout is held at 0.0
            "expected_payout": 0.0,
        }
