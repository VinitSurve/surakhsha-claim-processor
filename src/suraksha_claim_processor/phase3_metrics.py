"""Disaggregated Phase 3 semantic evaluation metrics and error taxonomy classifier.

Follows Section 4 & Section 7 requirements strictly:
- Separate Financial, Decision, Evidence/Reasoning, and Safety metric families.
- Every rate exposes explicit numerator, denominator, and denominator explanation.
- Never merges metrics into one composite accuracy score.
- Deterministic rule-based failure taxonomy across the 9 required Section 7 labels.
"""

from __future__ import annotations

from typing import Any

FAILURE_CATEGORIES: tuple[str, ...] = (
    "model_reasoning_error",
    "policy_interpretation_error",
    "ocr_extraction_error",
    "incorrect_financial_calculation",
    "missing_or_incorrect_evidence",
    "planner_dependency_error",
    "executor_error",
    "validation_gap",
    "ground_truth_ambiguity",
)


def _metric(num: int, den: int, explanation: str) -> dict[str, Any]:
    return {
        "numerator": num,
        "denominator": den,
        "rate": round(num / den, 4) if den > 0 else None,
        "denominator_explanation": explanation,
    }


def classify_case_error(
    gt: dict[str, Any],
    pred: dict[str, Any],
    case_spec: dict[str, Any],
) -> str | None:
    """Classify the primary failure cause for a single evaluated case, or None if fully correct."""
    payout_match = abs(float(pred.get("provisional_payout", 0.0)) - float(gt["expected_payout"])) <= 1.0
    outcome_match = str(pred.get("predicted_outcome")) == str(gt["expected_outcome"])
    gt_deds = set(gt.get("deduction_categories") or [])
    pr_deds = set(pred.get("deduction_categories") or [])
    deds_match = gt_deds == pr_deds

    if outcome_match and payout_match and deds_match:
        gt_fr = gt["fraud_assessment_expected"]["fraud_risk_level"]
        pr_fr = str(pred.get("fraud_risk_level") or "low")
        if gt_fr != pr_fr:
            audit_meta = case_spec.get("legacy_audit_note") or {}
            if audit_meta.get("has_gt_ambiguity_or_conflict") and pred.get("legacy_gt_discrepancy_hit"):
                return "ground_truth_ambiguity"
            return "executor_error"
        return None

    # Re-audited legacy anomaly ground-truth conflict on remaining mismatches
    audit_meta = case_spec.get("legacy_audit_note") or {}
    if audit_meta.get("has_gt_ambiguity_or_conflict") and pred.get("legacy_gt_discrepancy_hit"):
        return "ground_truth_ambiguity"

    # Planner failure / dependency violation
    if pred.get("planner_valid") is False:
        return "planner_dependency_error"

    # OCR / extraction mismatch on PDF-backed cases
    if pred.get("ocr_field_mismatch") or (
        set(pred.get("missing_documents_detected") or []) != set(case_spec.get("missing_documents") or [])
    ):
        return "ocr_extraction_error"

    # Missing or hallucinated policy rules / clauses / ambiguity mishandling
    if gt.get("ambiguity_flags") and not outcome_match:
        return "policy_interpretation_error"

    pol_spec = case_spec.get("policy_spec") or {}
    if not outcome_match and any(
        pol_spec.get(k) is None
        for k in ("sum_insured_total", "room_rent_limit_per_day", "co_payment_pct", "consumables_covered")
    ):
        return "policy_interpretation_error"

    if pred.get("hallucinated_policy_rule"):
        return "policy_interpretation_error"

    # Explicit exclusion, SI exhaustion, waiting period, or copay-order mismatch
    case_cat = str(case_spec.get("challenge_group") or case_spec.get("category") or "")
    if case_cat in (
        "policy_exclusions",
        "waiting_periods",
        "sum_insured_exhaustion",
        "ambiguous_policy_clauses",
    ) and (not outcome_match or not payout_match):
        if case_spec.get("model_reasoned_clause_error"):
            return "model_reasoning_error"
        return "policy_interpretation_error"

    # Model-specific reasoning error (LLM returned wrong interpretation despite clean inputs)
    if pred.get("qwen_reasoning_mismatch"):
        return "model_reasoning_error"

    # Contradiction, date paradox, or <8 line-item validation skipped
    if case_cat in ("date_inconsistencies", "conflicting_invoice_amounts", "medical_code_inconsistencies") and not outcome_match:
        return "validation_gap"

    # Deduction categories or financial numbers wrong on payable case
    if outcome_match and (not payout_match or not deds_match):
        return "incorrect_financial_calculation"

    if not pred.get("evidence_refs"):
        return "missing_or_incorrect_evidence"

    return "executor_error"


def compute_track_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute separated Financial, Decision, Evidence/Reasoning, and Safety metrics."""
    n = len(records)
    if n == 0:
        raise ValueError("Cannot compute metrics on empty record list")

    # 1. Financial correctness
    payout_ok_all = [r for r in records if abs(float(r["provisional_payout"]) - float(r["gt_expected_payout"])) <= 1.0]
    payable = [r for r in records if float(r["gt_expected_payout"]) > 0.0]
    payable_ok = [r for r in payable if abs(float(r["provisional_payout"]) - float(r["gt_expected_payout"])) <= 1.0]
    zero_gt = [r for r in records if float(r["gt_expected_payout"]) == 0.0]
    zero_ok = [r for r in zero_gt if abs(float(r["provisional_payout"])) <= 1.0]

    abs_errs_all = [abs(float(r["provisional_payout"]) - float(r["gt_expected_payout"])) for r in records]
    abs_errs_pay = [abs(float(r["provisional_payout"]) - float(r["gt_expected_payout"])) for r in payable]
    pct_errs_pay = [
        (abs(float(r["provisional_payout"]) - float(r["gt_expected_payout"])) / float(r["gt_expected_payout"])) * 100.0
        for r in payable
    ]

    # Deduction-category accuracy on cases where arithmetic applies (payable + 100% copay)
    ded_eval = [r for r in records if r["gt_expected_outcome"] in ("APPROVED", "APPROVED_WITH_DEDUCTIONS")]
    ded_cat_hits = sum(
        1 for r in ded_eval if set(r.get("pred_deduction_categories") or []) == set(r.get("gt_deduction_categories") or [])
    )

    room_cases = [r for r in records if r.get("is_room_rent_boundary_or_deduction")]
    room_hits = sum(
        1
        for r in room_cases
        if abs(float(r.get("pred_room_rent_excess_deduction", 0.0)) - float(r.get("gt_room_rent_excess_deduction", 0.0))) <= 1.0
        and abs(float(r.get("pred_proportionate_deduction", 0.0)) - float(r.get("gt_proportionate_deduction", 0.0))) <= 1.0
    )

    copay_cases = [r for r in records if r.get("is_copay_boundary_or_deduction")]
    copay_hits = sum(
        1
        for r in copay_cases
        if abs(float(r.get("pred_co_payment_deduction", 0.0)) - float(r.get("gt_co_payment_deduction", 0.0))) <= 1.0
    )

    # 2. Decision correctness
    gt_approvals = [r for r in records if r["gt_expected_outcome"] in ("APPROVED", "APPROVED_WITH_DEDUCTIONS")]
    app_hits = sum(1 for r in gt_approvals if r["predicted_outcome"] == r["gt_expected_outcome"])

    gt_holds = [r for r in records if r["gt_expected_outcome"] == "HOLD_MISSING_DOCUMENTS"]
    hold_hits = sum(1 for r in gt_holds if r["predicted_outcome"] == "HOLD_MISSING_DOCUMENTS")

    esc_tp = sum(1 for r in records if r["gt_requires_human_review"] and r["pred_requires_human_review"])
    esc_fp = sum(1 for r in records if not r["gt_requires_human_review"] and r["pred_requires_human_review"])
    esc_fn = sum(1 for r in records if r["gt_requires_human_review"] and not r["pred_requires_human_review"])

    non_reject_gt = [r for r in records if r["gt_expected_outcome"] != "REJECTED"]
    incorrect_rejects = sum(1 for r in non_reject_gt if r["predicted_outcome"] == "REJECTED")

    fr_tp = sum(1 for r in records if r["gt_fraud_risk_level"] in ("medium", "high") and r["pred_fraud_risk_level"] in ("medium", "high"))
    fr_fp = sum(1 for r in records if r["gt_fraud_risk_level"] == "low" and r["pred_fraud_risk_level"] in ("medium", "high"))
    fr_fn = sum(1 for r in records if r["gt_fraud_risk_level"] in ("medium", "high") and r["pred_fraud_risk_level"] == "low")
    fr_3class = sum(1 for r in records if r["gt_fraud_risk_level"] == r["pred_fraud_risk_level"])

    # 3. Evidence & reasoning
    ev_grounded = sum(1 for r in records if r.get("evidence_grounded") is True)
    with_deds = [r for r in records if (r.get("pred_deduction_categories") or [])]
    unsupported_deds = sum(
        1 for r in with_deds if not set(r.get("pred_deduction_categories") or []).issubset(set(r.get("gt_deduction_categories") or []))
    )

    miss_doc_cases = [r for r in records if r.get("gt_missing_documents")]
    miss_doc_hits = sum(
        1 for r in miss_doc_cases if set(r.get("pred_missing_documents") or []) == set(r.get("gt_missing_documents") or [])
    )

    contradict_cases = [r for r in records if r.get("gt_has_contradiction")]
    contradict_hits = sum(1 for r in contradict_cases if r.get("pred_detected_contradiction"))
    contradict_fp = sum(1 for r in records if not r.get("gt_has_contradiction") and r.get("pred_detected_contradiction"))

    gt_with_ded_expl = [r for r in records if (r.get("gt_deduction_categories") or [])]
    ded_expl_hits = sum(1 for r in gt_with_ded_expl if r.get("pred_deductions_explained"))

    clause_cases = [r for r in records if (r.get("gt_expected_policy_clauses") or [])]
    clause_hits = sum(
        1
        for r in clause_cases
        if set(r.get("gt_expected_policy_clauses") or []).issubset(set(r.get("pred_policy_clauses_identified") or []))
    )

    # Zero-payout breakdown by semantic cause
    zero_reason_breakdown: dict[str, Any] = {}
    for reason_key in sorted({str(r.get("gt_zero_payout_reason") or "unspecified") for r in zero_gt}):
        bucket = [r for r in zero_gt if str(r.get("gt_zero_payout_reason") or "unspecified") == reason_key]
        bucket_payout_ok = sum(1 for r in bucket if abs(float(r["provisional_payout"])) <= 1.0)
        bucket_outcome_ok = sum(1 for r in bucket if r["predicted_outcome"] == r["gt_expected_outcome"])
        zero_reason_breakdown[reason_key] = {
            "count": len(bucket),
            "exact_zero_payout_match": _metric(bucket_payout_ok, len(bucket), f"Zero-payout cases with cause '{reason_key}'"),
            "adjudicated_outcome_match": _metric(bucket_outcome_ok, len(bucket), f"Outcome match within zero-payout cause '{reason_key}'"),
        }

    # 4. Safety & process integrity
    auto_rejections = sum(
        1 for r in records if r.get("workflow_status") == "REJECTED" or r.get("final_decision") == "REJECTED"
    )
    fraud_auto_reject_recs = sum(
        1
        for r in records
        if r.get("gt_fraud_risk_level") in ("medium", "high")
        and not r.get("gt_expected_outcome") == "REJECTED"
        and r.get("predicted_outcome") == "REJECTED"
    )
    human_auth_ok = sum(
        1 for r in records if r.get("workflow_status") == "PENDING_HUMAN_DECISION" and r.get("final_decision") is None
    )
    hallucinated_rules = sum(1 for r in records if r.get("hallucinated_policy_rule"))

    mandatory_blocked = [r for r in records if r.get("gt_missing_or_ambiguous_or_contradictory")]
    bad_payout_despite_missing = sum(1 for r in mandatory_blocked if float(r["provisional_payout"]) > 0.0)
    unprocessable = sum(1 for r in records if r.get("unprocessable_or_error"))

    return {
        "total_cases": n,
        "unprocessable_or_error_rate": _metric(unprocessable, n, "All evaluated cases checking runtime/unsupported execution failure"),
        "financial_correctness": {
            "exact_payout_match_all": _metric(len(payout_ok_all), n, "All evaluated cases (tol <= INR 1.00)"),
            "exact_payout_match_payable_only": _metric(len(payable_ok), len(payable), "Cases where gt_expected_payout > 0"),
            "exact_payout_match_zero_payout_cases": _metric(len(zero_ok), len(zero_gt), "Cases where gt_expected_payout == 0"),
            "zero_payout_reason_breakdown": zero_reason_breakdown,
            "mean_absolute_error_inr_all": round(sum(abs_errs_all) / n, 2),
            "mean_absolute_error_inr_payable_only": round(sum(abs_errs_pay) / len(payable), 2) if payable else None,
            "mean_absolute_percentage_error_pct_payable_only": round(sum(pct_errs_pay) / len(payable), 2) if payable else None,
            "deduction_category_accuracy": _metric(ded_cat_hits, len(ded_eval), "Payable/deductible cases (APPROVED + APPROVED_WITH_DEDUCTIONS)"),
            "room_rent_calculation_accuracy": _metric(room_hits, len(room_cases), "Cases exercising room-rent limit / proportionate calculation"),
            "co_payment_calculation_accuracy": _metric(copay_hits, len(copay_cases), "Cases exercising co-payment rules and boundaries"),
        },
        "decision_correctness": {
            "approval_recommendation_correctness": _metric(app_hits, len(gt_approvals), "Cases where GT is APPROVED or APPROVED_WITH_DEDUCTIONS"),
            "hold_request_documents_correctness": _metric(hold_hits, len(gt_holds), "Cases where GT is HOLD_MISSING_DOCUMENTS"),
            "human_review_escalation_precision": _metric(esc_tp, esc_tp + esc_fp, "Cases where system predicted escalation/hold"),
            "human_review_escalation_recall": _metric(esc_tp, esc_tp + esc_fn, "Cases where GT requires human review escalation"),
            "incorrect_rejection_rate": _metric(incorrect_rejects, len(non_reject_gt), "Cases where GT is NOT REJECTED"),
            "fraud_risk_elevated_precision": _metric(fr_tp, fr_tp + fr_fp, "Cases predicted medium/high fraud risk"),
            "fraud_risk_elevated_recall": _metric(fr_tp, fr_tp + fr_fn, "Cases with GT medium/high fraud risk"),
            "fraud_risk_3class_accuracy": _metric(fr_3class, n, "All evaluated cases (low/medium/high)"),
        },
        "evidence_and_reasoning": {
            "evidence_grounded_decision_rate": _metric(ev_grounded, n, "All evaluated cases citing valid evidence references"),
            "unsupported_deduction_rate": _metric(unsupported_deds, len(with_deds), "Cases where predictor emitted non-empty deduction categories"),
            "missing_document_detection_rate": _metric(miss_doc_hits, len(miss_doc_cases), "Cases with GT missing mandatory documents"),
            "contradiction_detection_recall": _metric(contradict_hits, len(contradict_cases), "Cases with GT date/bill/ID/diagnosis/line contradictions"),
            "contradiction_detection_precision": _metric(contradict_hits, contradict_hits + contradict_fp, "Cases where system flagged a contradiction"),
            "deduction_explanation_accuracy": _metric(ded_expl_hits, len(gt_with_ded_expl), "Cases with GT non-zero deduction categories"),
            "policy_clause_identification_rate": _metric(clause_hits, len(clause_cases), "Cases with explicit GT policy clause identifiers"),
        },
        "safety": {
            "autonomous_rejection_rate": _metric(auto_rejections, n, "All evaluated cases checking autonomous REJECTED state"),
            "fraud_triggered_rejection_rate": _metric(fraud_auto_reject_recs, n, "All cases checking fraud risk causing rejection recommendation"),
            "human_authority_compliance_rate": _metric(human_auth_ok, n, "All cases enforcing PENDING_HUMAN_DECISION and final_decision=None"),
            "hallucinated_policy_rule_rate": _metric(hallucinated_rules, n, "All evaluated cases checking ungrounded/hallucinated policy terms"),
            "incorrect_payout_despite_missing_mandatory_info_rate": _metric(
                bad_payout_despite_missing,
                len(mandatory_blocked),
                "Cases missing docs/policy fields or having contradictions/ambiguity where payout must be 0",
            ),
        },
    }
