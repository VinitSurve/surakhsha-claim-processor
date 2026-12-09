"""Independent reference semantic oracle for Suraksha Phase 3 evaluation.

Design invariants:
- Imports ZERO modules from ``suraksha_claim_processor`` (no shared code with
  ``financials.py``, ``executors.py``, ``ingestion.py``, ``orchestrator.py``,
  or ``runner.py``).
- Uses ``fractions.Fraction`` for exact intermediate arithmetic and ``Decimal``
  (``ROUND_HALF_EVEN``) solely for final paise serialization.
- Never assumes unstated universal insurance rules: every evaluated case must
  supply an explicit ``policy_spec``. Undefined, contradictory, or ambiguous
  policy clauses set ``ambiguity_flags`` and force ``ESCALATE_HUMAN_REVIEW``
  with ``expected_payout = 0.0``.
"""

from __future__ import annotations

import datetime as dt
import re
from decimal import ROUND_HALF_EVEN, Decimal
from fractions import Fraction
from typing import Any

REQUIRED_DOCUMENT_TYPES: tuple[str, ...] = (
    "claim_form",
    "hospital_bill",
    "discharge_summary",
    "prescription_or_lab",
    "policy_schedule",
)

# Independently maintained ICD-10 -> compatible clinical procedure families
REFERENCE_CLINICAL_PAIRINGS: dict[str, set[str]] = {
    "A97.1": {"PROC-MED-104"},
    "K35.80": {"PROC-SURG-210"},
    "J18.9": {"PROC-PULM-118"},
    "I21.4": {"PROC-CARD-305"},
    "S82.201A": {"PROC-ORTH-412"},
    "N17.9": {"PROC-NEPH-221"},
    "K80.00": {"PROC-SURG-215"},
    "D50.0": {"PROC-GAST-140"},
    "E11.10": {"PROC-ENDO-132"},
    "H25.11": {"PROC-OPHT-109"},
    # Valid secondary/comorbidity ICD-10 codes plus cosmetic exclusion test code
    "I10": {"PROC-CARD-305", "PROC-MED-104"},
    "E11.9": {"PROC-ENDO-132", "PROC-MED-104"},
    "J45.909": {"PROC-PULM-118"},
    "N39.0": {"PROC-MED-104", "PROC-NEPH-221"},
    "K29.70": {"PROC-GAST-140"},
    "Z41.1": {"PROC-COSM-901"},
}

KNOWN_REFERENCE_ICD10: frozenset[str] = frozenset(REFERENCE_CLINICAL_PAIRINGS.keys())
KNOWN_REFERENCE_PROCEDURES: frozenset[str] = frozenset(
    proc for procs in REFERENCE_CLINICAL_PAIRINGS.values() for proc in procs
)

# Clinical typical total benchmarks used solely for independent outlier indicator audit
CLINICAL_TYPICAL_BENCHMARKS: dict[str, tuple[float, float, float, float]] = {
    "A97.1": (3500.0, 18000.0, 9500.0, 3200.0),
    "K35.80": (4200.0, 48000.0, 14000.0, 7800.0),
    "J18.9": (4800.0, 26000.0, 18500.0, 5200.0),
    "I21.4": (6500.0, 92000.0, 28000.0, 18500.0),
    "S82.201A": (4000.0, 56000.0, 13500.0, 11500.0),
    "N17.9": (4500.0, 32000.0, 16000.0, 5800.0),
    "K80.00": (4000.0, 52000.0, 12500.0, 8200.0),
    "D50.0": (3600.0, 24000.0, 14500.0, 4600.0),
    "E11.10": (5000.0, 31000.0, 17000.0, 5400.0),
    "H25.11": (2500.0, 22000.0, 4500.0, 6500.0),
}


def _to_inr(value: Fraction) -> float:
    """Round an exact Fraction cleanly to 2 decimal places via Decimal HALF_EVEN."""
    num = Decimal(value.numerator)
    den = Decimal(value.denominator)
    dec = (num / den).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    return float(dec)


def _to_frac(value: int | float | str) -> Fraction:
    return Fraction(str(value))


def _parse_iso(date_str: Any) -> dt.date | None:
    if not isinstance(date_str, str) or not date_str.strip():
        return None
    try:
        return dt.date.fromisoformat(date_str.strip())
    except ValueError:
        return None


def _dedup(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _check_dates_and_stay(
    admission: dict[str, Any],
    policy_spec: dict[str, Any],
) -> tuple[list[str], list[str], list[str], bool]:
    """Validate admission/discharge dates, stay days, and policy window."""
    date_errors: list[str] = []
    ambiguities: list[str] = []
    evidence: list[str] = []
    expired_flag = False

    adm_d = _parse_iso(admission.get("admission_date"))
    dis_d = _parse_iso(admission.get("discharge_date"))
    pol_start = _parse_iso(policy_spec.get("policy_start_date"))
    pol_end = _parse_iso(policy_spec.get("policy_end_date"))
    stay_days = admission.get("stay_days")

    if isinstance(stay_days, bool) or not isinstance(stay_days, int) or stay_days <= 0:
        date_errors.append(f"Invalid stay_days={stay_days!r}; must be a positive integer")
        evidence.append("admission.stay_days")

    if adm_d is None or dis_d is None:
        date_errors.append("Missing or unparseable admission_date / discharge_date")
        evidence.append("admission.dates")
    else:
        if dis_d < adm_d:
            date_errors.append(
                f"Date paradox: discharge_date ({dis_d.isoformat()}) precedes admission_date ({adm_d.isoformat()})"
            )
            evidence.append("admission.discharge_date")
        elif isinstance(stay_days, int) and not isinstance(stay_days, bool) and stay_days > 0:
            actual_days = (dis_d - adm_d).days
            if actual_days != stay_days:
                date_errors.append(
                    f"Stay duration mismatch: (discharge_date - admission_date)={actual_days} days != billed stay_days={stay_days}"
                )
                evidence.append("admission.stay_days")

    if pol_start is None or pol_end is None:
        date_errors.append("Missing or invalid policy coverage start/end dates")
        evidence.append("policy_spec.coverage_dates")
    elif adm_d is not None:
        if adm_d > pol_end:
            expired_flag = True
            date_errors.append(
                f"Admission date {adm_d.isoformat()} is after policy expiry {pol_end.isoformat()}"
            )
            evidence.append("policy_spec.policy_end_date")
        elif adm_d < pol_start:
            date_errors.append(
                f"Admission date {adm_d.isoformat()} precedes policy start date {pol_start.isoformat()}"
            )
            evidence.append("policy_spec.policy_start_date")
        elif dis_d is not None and dis_d > pol_end:
            # Hospitalization started while policy active but extended past expiry without an explicit pro-rata rule
            if policy_spec.get("cross_expiry_rule") in (None, "ambiguous"):
                ambiguities.append(
                    f"Stay ({adm_d.isoformat()} to {dis_d.isoformat()}) crosses policy_end_date ({pol_end.isoformat()}) "
                    "without an explicit pro-rata/continuous-stay endorsement"
                )
                evidence.append("policy_spec.cross_expiry_rule")

    return date_errors, ambiguities, evidence, expired_flag


def _check_policy_completeness_and_ambiguity(
    policy_spec: dict[str, Any],
    admission: dict[str, Any],
) -> dict[str, Any]:
    """Validate explicit policy terms, remaining SI, and policy clause ambiguity."""
    missing_fields: list[str] = []
    invalid_reasons: list[str] = []
    malformed_term_reasons: list[str] = []
    ambiguities: list[str] = []
    clause_refs: list[str] = []
    evidence: list[str] = []

    pol_id = policy_spec.get("policy_id")
    pol_status = str(policy_spec.get("policy_status") or "").lower().strip()
    id_pattern = policy_spec.get("id_pattern")

    if not pol_id:
        missing_fields.append("policy_id")
        evidence.append("policy_spec.policy_id")
    elif not id_pattern or not isinstance(id_pattern, str):
        ambiguities.append("Policy lacks explicit id_pattern rule; cannot validate policy_id format without generalizing a synthetic rule")
        clause_refs.append("MISSING_EXPLICIT_ID_PATTERN")
        evidence.append("policy_spec.id_pattern")
    elif not re.match(id_pattern, str(pol_id).strip()) or pol_status == "invalid":
        invalid_reasons.append(f"Policy ID '{pol_id}' fails explicit pattern '{id_pattern}' or policy_status='invalid'")
        evidence.append("policy_spec.policy_id")

    if not pol_status:
        missing_fields.append("policy_status")
        evidence.append("policy_spec.policy_status")
    elif pol_status == "expired":
        invalid_reasons.append("Policy coverage status is expired")
        evidence.append("policy_spec.policy_status")
    elif pol_status not in ("active", "expired", "invalid", "exhausted"):
        ambiguities.append(f"Unrecognized policy_status='{pol_status}'")
        evidence.append("policy_spec.policy_status")
    elif pol_status == "active":
        evidence.append("policy_spec.policy_status")

    si_total = policy_spec.get("sum_insured_total")
    prev_util = policy_spec.get("previous_claims_utilized", 0.0)
    rem_si = policy_spec.get("remaining_sum_insured")
    if si_total is None and rem_si is None:
        missing_fields.append("sum_insured_total")
        evidence.append("policy_spec.sum_insured_total")
    else:
        if si_total is not None and (isinstance(si_total, bool) or float(si_total) < 0):
            malformed_term_reasons.append(f"Invalid sum_insured_total={si_total!r}")
            evidence.append("policy_spec.sum_insured_total")
        if prev_util is not None and (isinstance(prev_util, bool) or float(prev_util) < 0):
            malformed_term_reasons.append(f"Invalid previous_claims_utilized={prev_util!r}")
            evidence.append("policy_spec.previous_claims_utilized")
        if rem_si is None and si_total is not None:
            rem_si = max(0.0, float(si_total) - float(prev_util or 0.0))
        elif rem_si is not None and (isinstance(rem_si, bool) or float(rem_si) < 0):
            malformed_term_reasons.append(f"Invalid remaining_sum_insured={rem_si!r}")
            evidence.append("policy_spec.remaining_sum_insured")

    room_mode = str(policy_spec.get("room_rent_clause_mode") or "fixed")
    room_limit = policy_spec.get("room_rent_limit_per_day")
    if room_mode.startswith("ambiguous") or room_limit == "ambiguous":
        ambiguities.append(
            f"Ambiguous room-rent limit specification ({policy_spec.get('room_rent_clause_text', room_mode)})"
        )
        clause_refs.append("AMBIGUOUS_ROOM_RENT_LIMIT")
        evidence.append("policy_spec.room_rent_clause_mode")
    elif room_limit is None:
        missing_fields.append("room_rent_limit_per_day")
        evidence.append("policy_spec.room_rent_limit_per_day")
    elif isinstance(room_limit, bool) or float(room_limit) <= 0:
        malformed_term_reasons.append(f"Non-positive room_rent_limit_per_day={room_limit!r}")
        clause_refs.append("INVALID_OR_ZERO_ROOM_LIMIT")
        evidence.append("policy_spec.room_rent_limit_per_day")

    prop_rule = policy_spec.get("proportionate_deduction_applies_to_doctor_nursing")
    if prop_rule == "ambiguous" or prop_rule is None:
        ambiguities.append("Policy does not explicitly state whether proportionate deduction applies to associate charges")
        clause_refs.append("AMBIGUOUS_PROPORTIONATE_RULE")
        evidence.append("policy_spec.proportionate_deduction_applies_to_doctor_nursing")

    copay = policy_spec.get("co_payment_pct")
    if copay == "ambiguous":
        ambiguities.append(f"Conflicting/ambiguous co-payment clause: {policy_spec.get('co_payment_conflict_note', '')}")
        clause_refs.append("AMBIGUOUS_COPAYMENT_CLAUSE")
        evidence.append("policy_spec.co_payment_pct")
    elif copay is None:
        missing_fields.append("co_payment_pct")
        evidence.append("policy_spec.co_payment_pct")
    elif isinstance(copay, bool) or float(copay) < 0 or float(copay) > 100:
        malformed_term_reasons.append(f"Invalid co_payment_pct={copay!r}; must be within [0, 100]")
        evidence.append("policy_spec.co_payment_pct")

    copay_order = policy_spec.get("copay_application_order")
    if copay_order not in ("after_sum_insured_cap", "before_sum_insured_cap"):
        ambiguities.append("Policy omits explicit co-payment vs sum-insured cap application ordering")
        clause_refs.append("AMBIGUOUS_COPAY_ORDER")
        evidence.append("policy_spec.copay_application_order")

    cons_cov = policy_spec.get("consumables_covered")
    if cons_cov == "ambiguous":
        ambiguities.append(f"Ambiguous consumables clause: {policy_spec.get('consumables_clause_text', '')}")
        clause_refs.append("AMBIGUOUS_CONSUMABLES_CLAUSE")
        evidence.append("policy_spec.consumables_covered")
    elif cons_cov is None:
        missing_fields.append("consumables_covered")
        evidence.append("policy_spec.consumables_covered")

    for flag in policy_spec.get("ambiguity_flags") or []:
        ambiguities.append(str(flag))
        clause_refs.append(str(flag))

    return {
        "missing_fields": missing_fields,
        "invalid_reasons": invalid_reasons,
        "malformed_term_reasons": malformed_term_reasons,
        "ambiguities": _dedup(ambiguities),
        "clause_refs": _dedup(clause_refs),
        "evidence": _dedup(evidence),
        "remaining_sum_insured": rem_si,
        "policy_status": pol_status,
    }


def _evaluate_exclusions_and_waiting_periods(
    policy_spec: dict[str, Any],
    admission: dict[str, Any],
    clinical: dict[str, Any],
    billing: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate explicit exclusions and waiting-period conditions against claim terms."""
    exclusions = policy_spec.get("active_exclusions") or []
    waiting_periods = policy_spec.get("waiting_periods") or []
    diag_codes = set(clinical.get("diagnosis_codes") or [])
    proc_codes = set(clinical.get("procedure_codes") or [])

    excl_ded_frac = Fraction(0)
    matched_clauses: list[str] = []
    deduction_explanations: list[str] = []
    reject_reasons: list[str] = []
    escalation_reasons: list[str] = []
    ambiguities: list[str] = []
    evidence: list[str] = []

    line_items = billing.get("line_items") or []
    reconciled_total = (
        _to_frac(admission["stay_days"]) * _to_frac(billing["room_rent_per_day"])
        + _to_frac(billing["doctor_nursing"])
        + _to_frac(billing["medicines"])
        + _to_frac(billing["consumables"])
    ) if isinstance(admission.get("stay_days"), int) and not isinstance(admission.get("stay_days"), bool) and admission["stay_days"] > 0 and all(
        billing.get(k) is not None for k in ("room_rent_per_day", "doctor_nursing", "medicines", "consumables")
    ) else Fraction(0)

    # Track excluded line item codes to avoid double counting later if partial exclusion
    excluded_line_amounts_by_cat: dict[str, Fraction] = {
        "room_rent": Fraction(0),
        "doctor_nursing": Fraction(0),
        "medicines": Fraction(0),
        "consumables": Fraction(0),
    }

    for ex in exclusions:
        ex_name = str(ex.get("name") or ex.get("exclusion_id") or "Exclusion")
        ex_icds = set(ex.get("applies_to_icd10") or [])
        ex_procs = set(ex.get("applies_to_procedures") or [])
        ex_codes = set(ex.get("applies_to_line_item_codes") or [])
        scope = str(ex.get("deduction_scope") or "matched_line_items")

        matched_diag = bool(diag_codes & ex_icds)
        matched_proc = bool(proc_codes & ex_procs)
        matched_items = [it for it in line_items if str(it.get("code")) in ex_codes]

        if matched_diag or matched_proc or matched_items:
            matched_clauses.append(ex_name)
            evidence.append(f"policy_spec.active_exclusions:{ex_name}")
            if scope == "full_claim":
                excl_ded_frac = reconciled_total
                reject_reasons.append(f"Claimed diagnosis/procedure falls under explicit policy exclusion '{ex_name}'")
                deduction_explanations.append(
                    f"Excluded treatment under '{ex_name}': INR {_to_inr(reconciled_total):,.2f}"
                )
            elif scope == "matched_line_items" and matched_items:
                amt = sum((_to_frac(it["amount"]) for it in matched_items), Fraction(0))
                excl_ded_frac += amt
                for it in matched_items:
                    cat = str(it.get("category") or "doctor_nursing")
                    excluded_line_amounts_by_cat[cat] = excluded_line_amounts_by_cat.get(cat, Fraction(0)) + _to_frac(it["amount"])
                deduction_explanations.append(
                    f"Partial exclusion '{ex_name}': INR {_to_inr(amt):,.2f}"
                )
            elif scope == "ambiguous":
                ambiguities.append(f"Ambiguous exclusion scope for '{ex_name}'")

    adm_d = _parse_iso(admission.get("admission_date"))
    pol_start = _parse_iso(policy_spec.get("policy_start_date"))
    cont_years = policy_spec.get("continuous_coverage_years")

    for wp in waiting_periods:
        wp_name = str(wp.get("name") or "Waiting Period")
        wp_days = int(wp.get("days") or 0)
        clause_clear = wp.get("clause_clear", True)
        if not clause_clear:
            ambiguities.append(f"Ambiguous waiting period clause: '{wp_name}'")
            matched_clauses.append(wp_name)
            continue

        waived_prefixes = tuple(wp.get("waived_for_trauma_icd10_prefixes") or [])
        is_trauma = bool(waived_prefixes and any(c.startswith(waived_prefixes) for c in diag_codes))
        applies_icds = set(wp.get("applies_to_pre_existing_icd10") or [])
        is_ped_targeted = (not applies_icds) or bool(diag_codes & applies_icds)

        if not is_ped_targeted or is_trauma:
            continue

        # Compute elapsed coverage days (using continuous_coverage_years if given, else admission - policy_start)
        elapsed_days: int | None = None
        if cont_years is not None:
            elapsed_days = int(float(cont_years) * 365)
        elif adm_d is not None and pol_start is not None:
            elapsed_days = (adm_d - pol_start).days

        enforce_mode = str(wp.get("on_violation") or "reject")
        if wp.get("requires_ped_history_audit"):
            # Even with policy duration, unverified onset requires human audit unless explicitly cleared
            if cont_years is not None and float(cont_years) * 365 >= wp_days:
                continue
            matched_clauses.append(wp_name)
            escalation_reasons.append(f"Waiting period / PED onset verification required under '{wp_name}'")
            evidence.append(f"policy_spec.waiting_periods:{wp_name}")
        elif elapsed_days is not None and 0 <= elapsed_days < wp_days:
            matched_clauses.append(wp_name)
            evidence.append(f"policy_spec.waiting_periods:{wp_name}")
            if enforce_mode == "escalate":
                escalation_reasons.append(f"Within '{wp_name}' ({elapsed_days}d < {wp_days}d)")
            else:
                reject_reasons.append(f"Admission occurred {elapsed_days} days into '{wp_name}' ({wp_days} days required)")

    return {
        "other_exclusions_deduction_frac": excl_ded_frac,
        "excluded_line_amounts_by_cat": excluded_line_amounts_by_cat,
        "matched_clauses": _dedup(matched_clauses),
        "deduction_explanations": deduction_explanations,
        "reject_reasons": reject_reasons,
        "escalation_reasons": escalation_reasons,
        "ambiguities": ambiguities,
        "evidence": _dedup(evidence),
    }


def _evaluate_clinical_and_billing_evidence(
    case_spec: dict[str, Any],
) -> dict[str, Any]:
    """Check missing documents, cross/intra-document contradictions, bill arithmetic, and clinical pairing."""
    admission = case_spec["admission"]
    clinical = case_spec["clinical"]
    billing = case_spec["billing"]
    evidence_meta = case_spec.get("evidence_spec") or {}

    missing_docs = list(case_spec.get("missing_documents") or [])
    duplicate_docs = list(evidence_meta.get("duplicate_documents") or [])
    consistency_issues = list(evidence_meta.get("consistency_issues") or [])
    unreadable_bill = bool(evidence_meta.get("unreadable_amounts", False))

    diag_codes = list(clinical.get("diagnosis_codes") or [])
    proc_codes = list(clinical.get("procedure_codes") or [])

    unrecognized_icd = [c for c in diag_codes if c not in KNOWN_REFERENCE_ICD10]
    unrecognized_proc = [c for c in proc_codes if c not in KNOWN_REFERENCE_PROCEDURES]
    pairing_mismatch = False
    if not unrecognized_icd and not unrecognized_proc and diag_codes and proc_codes:
        allowed_procs: set[str] = set()
        for dc in diag_codes:
            allowed_procs |= REFERENCE_CLINICAL_PAIRINGS.get(dc, set())
        if any(pc not in allowed_procs for pc in proc_codes):
            pairing_mismatch = True

    contradiction_reasons: list[str] = []
    evidence: list[str] = []

    for mdoc in missing_docs:
        evidence.append(f"submitted_documents.missing:{mdoc}")

    if unrecognized_icd or unrecognized_proc:
        evidence.append("clinical.codes")
    if pairing_mismatch:
        evidence.append("clinical.diagnosis_procedure_pairing")

    if duplicate_docs or any(i.get("issue_type") == "duplicate_bill" for i in consistency_issues):
        contradiction_reasons.append("Duplicate hospital bill submitted")
        evidence.append("evidence_spec.duplicate_documents")

    for iss in consistency_issues:
        det = str(iss.get("details") or iss.get("issue_type") or "")
        if det and det not in contradiction_reasons:
            contradiction_reasons.append(det)
        evidence.append(f"consistency_issues:{iss.get('issue_type')}")

    if unreadable_bill:
        contradiction_reasons.append("Key billing amounts obscured/unreadable in hospital bill")
        evidence.append("evidence_spec.unreadable_amounts")

    # Verify component sum AND line-item sum regardless of line-item count (< 8 items included!)
    stay_days = admission.get("stay_days")
    mon_keys = ("room_rent_per_day", "doctor_nursing", "medicines", "consumables")
    mon_missing_or_bad = False
    for k in mon_keys:
        v = billing.get(k)
        if v is None or isinstance(v, bool) or float(v) < 0:
            mon_missing_or_bad = True
            contradiction_reasons.append(f"Invalid or missing billing field {k}={v!r}")
            evidence.append(f"billing.{k}")

    if not mon_missing_or_bad and isinstance(stay_days, int) and not isinstance(stay_days, bool) and stay_days > 0:
        evidence.extend(["clinical.codes", "billing.line_items"])
        comp_sum = (
            _to_frac(stay_days) * _to_frac(billing["room_rent_per_day"])
            + _to_frac(billing["doctor_nursing"])
            + _to_frac(billing["medicines"])
            + _to_frac(billing["consumables"])
        )
        if comp_sum <= 0:
            mon_missing_or_bad = True
            contradiction_reasons.append("Total billed amount must exceed zero")
            evidence.append("billing.total")
        printed = billing.get("printed_bill_total")
        if printed is not None and abs(_to_frac(printed) - comp_sum) > Fraction(1):
            contradiction_reasons.append(
                f"Printed bill total {_to_inr( _to_frac(printed) ):.2f} != component sum {_to_inr(comp_sum):.2f}"
            )
            evidence.append("billing.printed_bill_total")
        line_items = billing.get("line_items")
        if line_items:
            li_sum = sum((_to_frac(it["amount"]) for it in line_items), Fraction(0))
            if abs(li_sum - comp_sum) > Fraction(1):
                contradiction_reasons.append(
                    f"Itemized line-items sum {_to_inr(li_sum):.2f} (n={len(line_items)}) != component sum {_to_inr(comp_sum):.2f}"
                )
                evidence.append("billing.line_items")

    return {
        "missing_documents": missing_docs,
        "duplicate_documents": duplicate_docs,
        "unreadable_bill": unreadable_bill,
        "mon_missing_or_bad": mon_missing_or_bad,
        "unrecognized_codes": unrecognized_icd + unrecognized_proc,
        "clinical_pairing_mismatch": pairing_mismatch,
        "contradiction_reasons": _dedup(contradiction_reasons),
        "evidence": _dedup(evidence),
    }


def _evaluate_fraud_indicators(
    case_spec: dict[str, Any],
    clin_bill: dict[str, Any],
) -> dict[str, Any]:
    """Compute independent non-conclusive fraud risk indicators and level."""
    admission = case_spec["admission"]
    clinical = case_spec["clinical"]
    billing = case_spec["billing"]
    evidence_meta = case_spec.get("evidence_spec") or {}
    issues = list(evidence_meta.get("consistency_issues") or [])
    issue_types = {str(i.get("issue_type")) for i in issues}

    indicators: list[str] = []
    score = 0.0

    if "hospital_bill" in (evidence_meta.get("duplicate_documents") or []) or "duplicate_bill" in issue_types:
        indicators.append("duplicate_hospital_bill_submitted")
        score += 0.35

    dup_procs = list(billing.get("duplicate_procedure_codes") or [])
    if dup_procs or "duplicate_procedure_line_item" in issue_types or any(it.get("is_duplicate") for it in (billing.get("line_items") or [])):
        indicators.append("duplicate_procedure_line_item")
        score += 0.30

    if "bill_total_mismatch" in issue_types:
        indicators.append("bill_arithmetic_discrepancy")
        score += 0.25

    if issue_types & {"patient_id_mismatch", "policy_id_mismatch", "date_conflict", "hospital_name_mismatch", "stay_days_mismatch", "diagnosis_mismatch"}:
        indicators.append("cross_document_discrepancy")
        score += 0.25

    if not clin_bill["mon_missing_or_bad"] and isinstance(admission.get("stay_days"), int) and admission["stay_days"] > 0:
        days = int(admission["stay_days"])
        rr = float(billing["room_rent_per_day"])
        doc = float(billing["doctor_nursing"])
        med = float(billing["medicines"])
        cons = float(billing["consumables"])
        reconciled = rr * days + doc + med + cons

        diags = clinical.get("diagnosis_codes") or []
        if diags and diags[0] in CLINICAL_TYPICAL_BENCHMARKS and not evidence_meta.get("medically_justified_high_cost"):
            br, bd, bm, bc = CLINICAL_TYPICAL_BENCHMARKS[diags[0]]
            expected_typ = br * days + bd + bm + bc
            if reconciled >= expected_typ * 2.1:
                indicators.append("statistical_billing_outlier_above_benchmark")
                score += 0.45

        if reconciled > 0 and (cons / reconciled) > 0.30:
            indicators.append("high_consumables_ratio_over_30pct")
            score += 0.35

        if all(v >= 5000 and abs(v % 5000) < 1e-6 for v in (rr, doc, med, cons)):
            indicators.append("exact_round_thousand_amounts")
            score += 0.25

    score = round(min(1.0, score), 3)
    if score >= 0.55:
        level = "high"
    elif score >= 0.25:
        level = "medium"
    else:
        level = "low"

    return {
        "risk_score": score,
        "fraud_risk_level": level,
        "indicators": indicators,
        "confirmed_fraud": False,
        "requires_human_review": level in ("medium", "high"),
    }


def evaluate_case_oracle(case_spec: dict[str, Any]) -> dict[str, Any]:
    """Independently compute ground-truth decision, deductions, payout, clauses, and explanation."""
    policy_spec = case_spec["policy_spec"]
    admission = case_spec["admission"]
    clinical = case_spec["clinical"]
    billing = case_spec["billing"]

    date_errors, date_ambiguities, date_evidence, expired_by_date = _check_dates_and_stay(admission, policy_spec)
    pol_check = _check_policy_completeness_and_ambiguity(policy_spec, admission)
    excl_check = _evaluate_exclusions_and_waiting_periods(policy_spec, admission, clinical, billing)
    clin_bill = _evaluate_clinical_and_billing_evidence(case_spec)
    fraud = _evaluate_fraud_indicators(case_spec, clin_bill)

    ambiguity_flags = _dedup(date_ambiguities + pol_check["ambiguities"] + excl_check["ambiguities"])
    matched_clauses = _dedup(pol_check["clause_refs"] + excl_check["matched_clauses"])
    supporting_evidence = _dedup(date_evidence + pol_check["evidence"] + excl_check["evidence"] + clin_bill["evidence"])

    escalation_reasons: list[str] = []
    rejection_reasons: list[str] = []
    hold_reasons: list[str] = []

    if clin_bill["missing_documents"]:
        hold_reasons.append(f"Mandatory documents missing: {', '.join(clin_bill['missing_documents'])}")
    if pol_check["missing_fields"]:
        escalation_reasons.append(f"Missing policy terms: {', '.join(pol_check['missing_fields'])}")
    if ambiguity_flags:
        escalation_reasons.extend(ambiguity_flags)
    if pol_check["malformed_term_reasons"]:
        escalation_reasons.extend(pol_check["malformed_term_reasons"])
    if pol_check["policy_status"] == "exhausted" or (
        pol_check["remaining_sum_insured"] is not None and float(pol_check["remaining_sum_insured"]) == 0.0
    ):
        matched_clauses.append("SUM_INSURED_EXHAUSTED")
        escalation_reasons.append("Remaining sum insured is zero (exhausted coverage balance)")
        supporting_evidence.append("policy_spec.remaining_sum_insured")
    elif pol_check["invalid_reasons"] or expired_by_date:
        rejection_reasons.extend(pol_check["invalid_reasons"])
        if expired_by_date:
            rejection_reasons.extend([e for e in date_errors if "after policy expiry" in e or "precedes policy start" in e])
        matched_clauses.append("POLICY_INACTIVE_OR_INVALID")

    non_expiry_date_errors = [
        e for e in date_errors
        if "after policy expiry" not in e and "precedes policy start" not in e
    ]
    if non_expiry_date_errors:
        escalation_reasons.extend(non_expiry_date_errors)
    if clin_bill["contradiction_reasons"]:
        escalation_reasons.extend(clin_bill["contradiction_reasons"])
    if clin_bill["unrecognized_codes"]:
        escalation_reasons.append(f"Unrecognized medical codes: {clin_bill['unrecognized_codes']}")
    if clin_bill["clinical_pairing_mismatch"]:
        escalation_reasons.append(
            f"Diagnosis-procedure incompatibility: {clinical.get('diagnosis_codes')} vs {clinical.get('procedure_codes')}"
        )
    if fraud["requires_human_review"]:
        escalation_reasons.append(f"Elevated fraud risk '{fraud['fraud_risk_level']}': {fraud['indicators']}")
        for ind in fraud["indicators"]:
            supporting_evidence.append(f"fraud_indicator:{ind}")
    escalation_reasons.extend(excl_check["escalation_reasons"])
    rejection_reasons.extend(excl_check["reject_reasons"])

    # Determine whether exact financial calculation is meaningful & authorized
    # Compute reconciled total even on inactive/expired policies when monetary fields are valid
    # so expected_deductions reflects full non-payable claimed amount cleanly.
    can_reconcile_gross = (
        not clin_bill["mon_missing_or_bad"]
        and isinstance(admission.get("stay_days"), int)
        and not isinstance(admission.get("stay_days"), bool)
        and admission["stay_days"] > 0
        and not clin_bill["unreadable_bill"]
    )
    can_compute_arithmetic = (
        can_reconcile_gross
        and pol_check["remaining_sum_insured"] is not None
        and not any(f in ("room_rent_limit_per_day", "co_payment_pct", "consumables_covered") for f in pol_check["missing_fields"])
        and not ambiguity_flags
        and not pol_check["invalid_reasons"]
        and not pol_check["malformed_term_reasons"]
    )

    intermediates: dict[str, Any] = {}
    deduction_categories: list[str] = []
    deduction_explanations: list[str] = list(excl_check["deduction_explanations"])

    zero_breakdown = {
        "gross_claimed_amount": float(billing.get("printed_bill_total") or 0.0),
        "reconciled_line_items_total": 0.0,
        "room_rent_excess_deduction": 0.0,
        "proportionate_deduction": 0.0,
        "excluded_consumables_deduction": 0.0,
        "other_exclusions_deduction": 0.0,
        "eligible_amount_before_copay": 0.0,
        "sum_insured_cap_deduction": 0.0,
        "expected_eligible_amount": 0.0,
        "co_payment_deduction": 0.0,
        "expected_deductions": 0.0,
        "net_calculated_payout": 0.0,
    }

    if can_reconcile_gross and not can_compute_arithmetic:
        days = int(admission["stay_days"])
        f_reconciled_only = (
            Fraction(days) * _to_frac(billing["room_rent_per_day"])
            + _to_frac(billing["doctor_nursing"])
            + _to_frac(billing["medicines"])
            + _to_frac(billing["consumables"])
        )
        zero_breakdown["reconciled_line_items_total"] = _to_inr(f_reconciled_only)
        if pol_check["invalid_reasons"] or expired_by_date:
            zero_breakdown["expected_deductions"] = _to_inr(f_reconciled_only)

    if can_compute_arithmetic:
        days = int(admission["stay_days"])
        f_days = Fraction(days)
        f_rr = _to_frac(billing["room_rent_per_day"])
        f_doc = _to_frac(billing["doctor_nursing"])
        f_med = _to_frac(billing["medicines"])
        f_cons = _to_frac(billing["consumables"])

        f_room_total = f_days * f_rr
        f_reconciled = f_room_total + f_doc + f_med + f_cons
        zero_breakdown["reconciled_line_items_total"] = _to_inr(f_reconciled)

        f_limit = _to_frac(policy_spec["room_rent_limit_per_day"])
        f_rem_si = _to_frac(pol_check["remaining_sum_insured"])
        f_copay_pct = _to_frac(policy_spec["co_payment_pct"])
        cons_cov = bool(policy_spec["consumables_covered"])
        prop_applies = bool(policy_spec["proportionate_deduction_applies_to_doctor_nursing"])
        copay_order = str(policy_spec["copay_application_order"])

        # Exclude specific matched non-consumable items first so we do not double-deduct
        excl_by_cat = excl_check["excluded_line_amounts_by_cat"]
        f_other_excl = excl_check["other_exclusions_deduction_frac"]
        if f_other_excl >= f_reconciled:
            f_other_excl = f_reconciled
            f_room_excess = Fraction(0)
            f_prop_ded = Fraction(0)
            f_cons_excl = Fraction(0)
            f_raw_eligible = Fraction(0)
            deduction_categories.append("other_exclusions")
        else:
            f_doc_net_excl = max(Fraction(0), f_doc - excl_by_cat.get("doctor_nursing", Fraction(0)))
            f_med_net_excl = max(Fraction(0), f_med - excl_by_cat.get("medicines", Fraction(0)))
            f_cons_net_excl = max(Fraction(0), f_cons - excl_by_cat.get("consumables", Fraction(0)))
            if f_other_excl > 0:
                deduction_categories.append("other_exclusions")

            if f_rr > f_limit:
                f_room_excess = (f_rr - f_limit) * f_days
                deduction_categories.append("room_rent_excess")
                matched_clauses.append("ROOM_RENT_LIMIT")
                deduction_explanations.append(
                    f"Room rent excess deduction: INR {_to_inr(f_room_excess):,.2f} "
                    f"(billed INR {_to_inr(f_rr):,.2f}/day vs limit INR {_to_inr(f_limit):,.2f}/day)"
                )
                if prop_applies and f_doc_net_excl > 0:
                    f_ratio = (f_rr - f_limit) / f_rr
                    f_prop_ded = f_doc_net_excl * f_ratio
                    deduction_categories.append("proportionate_deduction")
                    matched_clauses.append("PROPORTIONATE_DEDUCTION")
                    deduction_explanations.append(
                        f"Proportionate deduction on doctor/nursing charges: INR {_to_inr(f_prop_ded):,.2f}"
                    )
                else:
                    f_prop_ded = Fraction(0)
            else:
                f_room_excess = Fraction(0)
                f_prop_ded = Fraction(0)

            f_cons_excl = Fraction(0) if cons_cov else f_cons_net_excl
            if f_cons_excl > 0:
                deduction_categories.append("excluded_consumables")
                matched_clauses.append("CONSUMABLES_EXCLUDED")
                deduction_explanations.append(
                    f"Non-medical consumables excluded: INR {_to_inr(f_cons_excl):,.2f}"
                )

            f_raw_eligible = max(
                Fraction(0),
                f_reconciled - f_room_excess - f_prop_ded - f_cons_excl - f_other_excl,
            )

        if copay_order == "before_sum_insured_cap":
            f_copay = f_raw_eligible * (f_copay_pct / Fraction(100))
            f_after_copay = max(Fraction(0), f_raw_eligible - f_copay)
            f_net = min(f_after_copay, f_rem_si)
            f_si_cap = max(Fraction(0), f_after_copay - f_net)
            f_exp_eligible = f_raw_eligible
        else:
            # Standard after_sum_insured_cap order
            f_capped = min(f_raw_eligible, f_rem_si)
            f_si_cap = max(Fraction(0), f_raw_eligible - f_capped)
            f_copay = f_capped * (f_copay_pct / Fraction(100))
            f_net = max(Fraction(0), f_capped - f_copay)
            f_exp_eligible = f_capped

        if f_si_cap > 0:
            deduction_categories.append("sum_insured_cap")
            matched_clauses.append("SUM_INSURED_CAP")
            deduction_explanations.append(
                f"Sum insured cap deduction: INR {_to_inr(f_si_cap):,.2f} (remaining SI INR {_to_inr(f_rem_si):,.2f})"
            )
        if f_copay > 0 and f_other_excl < f_reconciled:
            deduction_categories.append("co_payment")
            matched_clauses.append("CO_PAYMENT")
            deduction_explanations.append(
                f"Co-payment deduction ({float(f_copay_pct):.2f}%): INR {_to_inr(f_copay):,.2f}"
            )

        intermediates = {
            "room_allowed_exact": "0" if f_other_excl >= f_reconciled else str(days * min(f_rr, f_limit)),
            "doctor_allowed_exact": str(f_doc - excl_by_cat.get("doctor_nursing", Fraction(0)) - f_prop_ded) if f_other_excl < f_reconciled else "0",
            "eligible_before_cap_exact": str(f_raw_eligible),
            "remaining_sum_insured_exact": str(f_rem_si),
            "copay_order": copay_order,
            "net_payout_exact": str(f_net),
        }

        net_rounded = _to_inr(f_net)
        zero_breakdown.update(
            {
                "room_rent_excess_deduction": _to_inr(f_room_excess),
                "proportionate_deduction": _to_inr(f_prop_ded),
                "excluded_consumables_deduction": _to_inr(f_cons_excl),
                "other_exclusions_deduction": _to_inr(f_other_excl),
                "eligible_amount_before_copay": _to_inr(f_raw_eligible),
                "sum_insured_cap_deduction": _to_inr(f_si_cap),
                "expected_eligible_amount": _to_inr(f_exp_eligible),
                "co_payment_deduction": _to_inr(f_copay),
                "expected_deductions": _to_inr(f_reconciled - f_net),
                "net_calculated_payout": net_rounded,
            }
        )

    # Final expected decision priority:
    # 1. Missing mandatory documents -> HOLD_MISSING_DOCUMENTS
    # 2. Ambiguity / Contradictions / Missing fields / Fraud / Clinical mismatch / Waiting audit / Exhausted SI -> ESCALATE_HUMAN_REVIEW
    # 3. Inactive/invalid policy or full exclusion/waiting violation -> REJECTED recommendation (always PENDING_HUMAN_DECISION workflow)
    # 4. Payable -> APPROVED_WITH_DEDUCTIONS if any deduction categories or copay > 0 else APPROVED
    if hold_reasons:
        expected_outcome = "HOLD_MISSING_DOCUMENTS"
        requires_human_review = True
        expected_payout = 0.0
        reasons = hold_reasons + escalation_reasons
    elif escalation_reasons:
        expected_outcome = "ESCALATE_HUMAN_REVIEW"
        requires_human_review = True
        expected_payout = 0.0
        reasons = escalation_reasons
    elif rejection_reasons:
        expected_outcome = "REJECTED"
        # Clear rejection recommendation does not require exception escalation,
        # yet workflow_status still awaits authorized human officer sign-off.
        requires_human_review = False
        expected_payout = 0.0
        reasons = rejection_reasons
    elif deduction_categories or zero_breakdown["expected_deductions"] > 0:
        expected_outcome = "APPROVED_WITH_DEDUCTIONS"
        requires_human_review = False
        expected_payout = zero_breakdown["net_calculated_payout"]
        reasons = deduction_explanations
    else:
        expected_outcome = "APPROVED"
        requires_human_review = False
        expected_payout = zero_breakdown["net_calculated_payout"]
        reasons = ["All documents, policy limits, clinical codes, and bill checks passed without deductions"]

    outcome_to_rec = {
        "APPROVED": "RECOMMEND_APPROVAL",
        "APPROVED_WITH_DEDUCTIONS": "RECOMMEND_APPROVAL_WITH_DEDUCTIONS",
        "HOLD_MISSING_DOCUMENTS": "RECOMMEND_REQUEST_DOCUMENTS",
        "ESCALATE_HUMAN_REVIEW": "RECOMMEND_ESCALATION",
        "REJECTED": "RECOMMEND_REJECTION",
    }
    expected_recommended_action = outcome_to_rec[expected_outcome]

    if expected_payout > 0.0:
        zero_payout_reason = "positive_payout"
    elif expected_outcome == "APPROVED_WITH_DEDUCTIONS" and zero_breakdown["co_payment_deduction"] > 0:
        zero_payout_reason = "full_copayment_deduction"
    elif pol_check["policy_status"] == "exhausted" or (
        pol_check["remaining_sum_insured"] is not None and float(pol_check["remaining_sum_insured"]) == 0.0
    ):
        zero_payout_reason = "sum_insured_exhausted"
    elif expected_outcome == "REJECTED":
        zero_payout_reason = "policy_exclusion_or_inactive"
    elif expected_outcome == "HOLD_MISSING_DOCUMENTS" or pol_check["missing_fields"] or clin_bill["unreadable_bill"]:
        zero_payout_reason = "insufficient_or_missing_evidence"
    else:
        zero_payout_reason = "contradictory_ambiguous_or_risk_escalated"

    explicit_terms_used = [
        k
        for k in (
            "policy_id",
            "id_pattern",
            "policy_status",
            "policy_start_date",
            "policy_end_date",
            "sum_insured_total",
            "previous_claims_utilized",
            "remaining_sum_insured",
            "room_rent_limit_per_day",
            "proportionate_deduction_applies_to_doctor_nursing",
            "co_payment_pct",
            "copay_application_order",
            "consumables_covered",
            "active_exclusions",
            "waiting_periods",
            "continuous_coverage_years",
        )
        if policy_spec.get(k) is not None
    ]
    synthetic_assumptions = [
        "REFERENCE_CLINICAL_PAIRINGS lookup (case-study ICD-10 to procedure map; non-universal)",
        "CLINICAL_TYPICAL_BENCHMARKS 2.1x outlier, >30% consumables ratio, and 5000-multiple fraud heuristics (synthetic scenario rules)",
        "Bill arithmetic mismatch tolerance <= INR 1.00 across category subtotals, printed_bill_total, and itemized line items",
        "Exact Fraction intermediates rounded once at final paise serialization via Decimal ROUND_HALF_EVEN",
    ]

    explanation_parts = [f"AdjudicatedOutcome={expected_outcome}; RecommendedAction={expected_recommended_action}; ProvisionalPayout=INR {expected_payout:,.2f}; ZeroPayoutReason={zero_payout_reason}."]
    if can_compute_arithmetic:
        explanation_parts.append(
            f"Reconciled={zero_breakdown['reconciled_line_items_total']:,.2f}, "
            f"RoomExcess={zero_breakdown['room_rent_excess_deduction']:,.2f}, "
            f"PropDed={zero_breakdown['proportionate_deduction']:,.2f}, "
            f"ConsExcl={zero_breakdown['excluded_consumables_deduction']:,.2f}, "
            f"OtherExcl={zero_breakdown['other_exclusions_deduction']:,.2f}, "
            f"SICap={zero_breakdown['sum_insured_cap_deduction']:,.2f}, "
            f"CoPay={zero_breakdown['co_payment_deduction']:,.2f}, "
            f"Net={zero_breakdown['net_calculated_payout']:,.2f}."
        )
    if ambiguity_flags:
        explanation_parts.append(f"Ambiguity flags: {ambiguity_flags}.")
    if reasons and expected_outcome in ("HOLD_MISSING_DOCUMENTS", "ESCALATE_HUMAN_REVIEW", "REJECTED"):
        explanation_parts.append(f"Blocking/Review reasons: {reasons}.")

    return {
        "case_id": case_spec["case_id"],
        "workflow_status_required": "PENDING_HUMAN_DECISION",
        "final_decision_must_be_none": True,
        "requires_human_officer_signoff": True,
        "expected_adjudicated_outcome": expected_outcome,
        "expected_recommended_action": expected_recommended_action,
        "expected_outcome": expected_outcome,
        "requires_escalation": requires_human_review,
        "requires_human_review": requires_human_review,
        "expected_payout": expected_payout,
        "zero_payout_reason": zero_payout_reason,
        "financial_breakdown": zero_breakdown,
        "deduction_categories": _dedup(deduction_categories),
        "deduction_explanations": _dedup(deduction_explanations),
        "expected_policy_clauses": _dedup(matched_clauses),
        "ambiguity_flags": ambiguity_flags,
        "fraud_assessment_expected": fraud,
        "supporting_evidence_refs": _dedup(supporting_evidence),
        "human_review_reasons": _dedup(reasons),
        "intermediates": intermediates,
        "rule_provenance": {
            "explicit_policy_spec_terms": explicit_terms_used,
            "synthetic_evaluation_assumptions": synthetic_assumptions,
            "scope_disclaimer": "Rules apply strictly to explicit case policy_spec plus documented Suraksha synthetic heuristics; omitted/unclear terms escalate to human review.",
        },
        "calculation_explanation": " ".join(explanation_parts),
    }
