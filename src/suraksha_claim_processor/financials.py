"""Deterministic financial calculator, medical catalog, and policy rules.

All financial figures in Suraksha claim processing are computed deterministically
in INR under Indian IRDAI-aligned cashless health insurance conventions.
Clinical condition seeds are adapted from Synthea synthetic clinical pathways
and CMS DE-SynPUF length-of-stay patterns, translated into fictional Indian
hospital diagnoses (ICD-10), procedure codes, medications, and lab panels.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
import re
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class ClinicalTemplate:
    """Clinical template linking a Synthea seed to Indian hospital billing."""

    template_id: str
    synthea_condition_code: str
    synthea_condition_desc: str
    icd10_code: str
    diagnosis_name: str
    procedure_code: str
    procedure_name: str
    ward_type: str
    typical_los_range: tuple[int, int]
    typical_room_rate: int
    typical_doctor_nursing: int
    typical_medicines: int
    typical_consumables: int
    benchmark_max_bill: int
    medications: tuple[str, ...]
    lab_tests: tuple[tuple[str, str, str], ...]  # (test_name, result, reference_range)
    pre_existing_flag: bool = False


# Clinical templates adapted from Synthea inpatient/emergency encounter disorders
# and CMS DE-SynPUF length-of-stay patterns (median ~4 days) for Indian hospitals.
CLINICAL_TEMPLATES: tuple[ClinicalTemplate, ...] = (
    ClinicalTemplate(
        template_id="CT-DENGUE",
        synthea_condition_code="195662009",
        synthea_condition_desc="Acute febrile viral illness (adapted from Synthea viral syndrome)",
        icd10_code="A97.1",
        diagnosis_name="Dengue Fever with Warning Signs (Thrombocytopenia)",
        procedure_code="PROC-MED-104",
        procedure_name="Inpatient IV Fluid Resuscitation & Platelet Monitoring",
        ward_type="Semi-Private Ward",
        typical_los_range=(3, 6),
        typical_room_rate=3500,
        typical_doctor_nursing=18000,
        typical_medicines=9500,
        typical_consumables=3200,
        benchmark_max_bill=75000,
        medications=(
            "Inj. Paracetamol 1g IV Q8H",
            "IV Ringer Lactate 500mL",
            "Tab. Pantoprazole 40mg OD",
            "Oral Rehydration Salts Sachet",
        ),
        lab_tests=(
            ("Dengue NS1 Antigen", "Positive", "Negative"),
            ("Platelet Count", "64,000 /cu.mm", "150,000 - 450,000 /cu.mm"),
            ("Hemoglobin", "12.8 g/dL", "12.0 - 16.0 g/dL"),
            ("Serum Creatinine", "0.9 mg/dL", "0.6 - 1.2 mg/dL"),
        ),
    ),
    ClinicalTemplate(
        template_id="CT-APPENDICITIS",
        synthea_condition_code="74400008",
        synthea_condition_desc="Acute appendicitis (disorder)",
        icd10_code="K35.80",
        diagnosis_name="Acute Uncomplicated Appendicitis",
        procedure_code="PROC-SURG-210",
        procedure_name="Laparoscopic Appendectomy under General Anesthesia",
        ward_type="Twin Sharing Room",
        typical_los_range=(2, 4),
        typical_room_rate=4200,
        typical_doctor_nursing=48000,
        typical_medicines=14000,
        typical_consumables=7800,
        benchmark_max_bill=135000,
        medications=(
            "Inj. Ceftriaxone 1g IV BD",
            "Inj. Metronidazole 500mg IV TDS",
            "Inj. Diclofenac 75mg IV SOS",
            "Tab. Cefixime 200mg BD x 5 days",
        ),
        lab_tests=(
            ("Total Leukocyte Count (WBC)", "15,400 /cu.mm", "4,000 - 11,000 /cu.mm"),
            ("USG Whole Abdomen", "Dilated non-compressible appendix (9mm)", "Normal"),
            ("Serum Electrolytes (Na/K)", "139 / 4.1 mmol/L", "135-145 / 3.5-5.1 mmol/L"),
        ),
    ),
    ClinicalTemplate(
        template_id="CT-PNEUMONIA",
        synthea_condition_code="10509002",
        synthea_condition_desc="Acute bronchitis / lower respiratory infection (Synthea)",
        icd10_code="J18.9",
        diagnosis_name="Community-Acquired Pneumonia with Hypoxemia",
        procedure_code="PROC-PULM-118",
        procedure_name="Inpatient Nebulization, Oxygen Therapy & IV Antibiotics",
        ward_type="Single Standard Room",
        typical_los_range=(4, 7),
        typical_room_rate=4800,
        typical_doctor_nursing=26000,
        typical_medicines=18500,
        typical_consumables=5200,
        benchmark_max_bill=120000,
        medications=(
            "Inj. Piperacillin-Tazobactam 4.5g IV TDS",
            "Tab. Azithromycin 500mg OD",
            "Duolin + Budecort Nebulization Q6H",
            "Tab. Paracetamol 650mg SOS",
        ),
        lab_tests=(
            ("Chest X-Ray PA View", "Right lower zone consolidation", "Clear lung fields"),
            ("CRP Quantitative", "68.4 mg/L", "< 5.0 mg/L"),
            ("SpO2 on Room Air", "90%", "95 - 100%"),
            ("Blood Culture", "No growth at 48 hrs", "No growth"),
        ),
    ),
    ClinicalTemplate(
        template_id="CT-CAD",
        synthea_condition_code="414545008",
        synthea_condition_desc="Ischemic heart disease (disorder)",
        icd10_code="I21.4",
        diagnosis_name="Non-ST Elevation Myocardial Infarction (NSTEMI)",
        procedure_code="PROC-CARD-305",
        procedure_name="Coronary Angiography & PTCA with Drug-Eluting Stent",
        ward_type="ICU + Single Room",
        typical_los_range=(3, 6),
        typical_room_rate=6500,
        typical_doctor_nursing=92000,
        typical_medicines=28000,
        typical_consumables=18500,
        benchmark_max_bill=290000,
        medications=(
            "Tab. Aspirin 75mg OD",
            "Tab. Ticagrelor 90mg BD",
            "Tab. Atorvastatin 40mg HS",
            "Inj. Enoxaparin 60mg SC BD",
        ),
        lab_tests=(
            ("High-Sensitivity Troponin-I", "1,420 pg/mL", "< 19 pg/mL"),
            ("12-Lead ECG", "ST depression V4-V6", "Normal sinus rhythm"),
            ("2D Echocardiography", "LVEF 48%, mild anterior hypokinesia", "LVEF >= 55%"),
        ),
        pre_existing_flag=True,
    ),
    ClinicalTemplate(
        template_id="CT-FRACTURE",
        synthea_condition_code="125605004",
        synthea_condition_desc="Fracture of bone (disorder)",
        icd10_code="S82.201A",
        diagnosis_name="Closed Fracture Shaft of Right Tibia",
        procedure_code="PROC-ORTH-412",
        procedure_name="Closed Reduction & Intramedullary Interlocking Nailing",
        ward_type="Semi-Private Ward",
        typical_los_range=(3, 5),
        typical_room_rate=4000,
        typical_doctor_nursing=56000,
        typical_medicines=13500,
        typical_consumables=11500,
        benchmark_max_bill=175000,
        medications=(
            "Inj. Cefuroxime 1.5g IV BD",
            "Inj. Tramadol 50mg IV SOS",
            "Tab. Calcium + Vitamin D3 OD",
            "Tab. Trypsin-Chymotrypsin BD",
        ),
        lab_tests=(
            ("X-Ray Right Leg AP/Lat", "Mid-shaft transverse tibial fracture", "Intact cortex"),
            ("Hemoglobin", "11.9 g/dL", "12.0 - 16.0 g/dL"),
            ("PT / INR", "1.06", "0.8 - 1.2"),
        ),
    ),
    ClinicalTemplate(
        template_id="CT-CKD-AKI",
        synthea_condition_code="431855005",
        synthea_condition_desc="Chronic kidney disease / acute renal dysfunction (Synthea)",
        icd10_code="N17.9",
        diagnosis_name="Acute Kidney Injury with Electrolyte Imbalance",
        procedure_code="PROC-NEPH-221",
        procedure_name="Inpatient Renal Replacement Monitoring & IV Correction",
        ward_type="Single Standard Room",
        typical_los_range=(4, 7),
        typical_room_rate=4500,
        typical_doctor_nursing=32000,
        typical_medicines=16000,
        typical_consumables=5800,
        benchmark_max_bill=145000,
        medications=(
            "Inj. Furosemide 40mg IV BD",
            "Tab. Sodium Bicarbonate 500mg TDS",
            "Inj. Ondansetron 4mg IV SOS",
            "Renal Nutritional Supplement",
        ),
        lab_tests=(
            ("Serum Creatinine", "3.4 mg/dL", "0.6 - 1.2 mg/dL"),
            ("Blood Urea Nitrogen", "48 mg/dL", "7 - 20 mg/dL"),
            ("Serum Potassium", "5.6 mmol/L", "3.5 - 5.1 mmol/L"),
            ("eGFR (MDRD)", "21 mL/min/1.73m2", ">= 90 mL/min/1.73m2"),
        ),
        pre_existing_flag=True,
    ),
    ClinicalTemplate(
        template_id="CT-CHOLECYSTITIS",
        synthea_condition_code="307426000",
        synthea_condition_desc="Acute biliary/urinary visceral inflammation (adapted Synthea)",
        icd10_code="K80.00",
        diagnosis_name="Acute Calculous Cholecystitis",
        procedure_code="PROC-SURG-215",
        procedure_name="Laparoscopic Cholecystectomy",
        ward_type="Twin Sharing Room",
        typical_los_range=(2, 4),
        typical_room_rate=4000,
        typical_doctor_nursing=52000,
        typical_medicines=12500,
        typical_consumables=8200,
        benchmark_max_bill=145000,
        medications=(
            "Inj. Cefoperazone-Sulbactam 1.5g IV BD",
            "Inj. Paracetamol 1g IV Q8H",
            "Tab. Ursodeoxycholic Acid 300mg BD",
        ),
        lab_tests=(
            ("USG Hepatobiliary", "Gallbladder wall thickening (4.5mm) with calculi", "Normal"),
            ("Total Bilirubin", "1.9 mg/dL", "0.2 - 1.2 mg/dL"),
            ("Alkaline Phosphatase", "164 U/L", "44 - 147 U/L"),
        ),
    ),
    ClinicalTemplate(
        template_id="CT-ANEMIA-GI",
        synthea_condition_code="271737000",
        synthea_condition_desc="Anemia (disorder)",
        icd10_code="D50.0",
        diagnosis_name="Severe Iron-Deficiency Anemia Secondary to Upper GI Bleed",
        procedure_code="PROC-GAST-140",
        procedure_name="Diagnostic Upper GI Endoscopy & Packed RBC Transfusion",
        ward_type="Semi-Private Ward",
        typical_los_range=(3, 5),
        typical_room_rate=3600,
        typical_doctor_nursing=24000,
        typical_medicines=14500,
        typical_consumables=4600,
        benchmark_max_bill=105000,
        medications=(
            "Inj. Pantoprazole 40mg IV BD",
            "Inj. Ferric Carboxymaltose 500mg IV",
            "Tab. Sucralfate 1g QID",
        ),
        lab_tests=(
            ("Hemoglobin", "6.4 g/dL", "12.0 - 16.0 g/dL"),
            ("Serum Ferritin", "8.2 ng/mL", "15 - 150 ng/mL"),
            ("Upper GI Endoscopy", "Healing antral ulcer, no active bleed", "Normal mucosa"),
        ),
    ),
    ClinicalTemplate(
        template_id="CT-DIABETES-KETO",
        synthea_condition_code="127013003",
        synthea_condition_desc="Disorder due to diabetes mellitus (Synthea)",
        icd10_code="E11.10",
        diagnosis_name="Type 2 Diabetes Mellitus with Ketoacidosis",
        procedure_code="PROC-ENDO-132",
        procedure_name="ICU Insulin Infusion & Electrolyte Stabilization",
        ward_type="Single Standard Room",
        typical_los_range=(3, 6),
        typical_room_rate=5000,
        typical_doctor_nursing=31000,
        typical_medicines=17000,
        typical_consumables=5400,
        benchmark_max_bill=135000,
        medications=(
            "Inj. Regular Human Insulin IV Infusion",
            "IV Normal Saline 0.9%",
            "Inj. Potassium Chloride Infusion",
            "Tab. Metformin 500mg BD (post-discharge)",
        ),
        lab_tests=(
            ("Random Blood Glucose", "418 mg/dL", "70 - 140 mg/dL"),
            ("HbA1c", "10.4%", "< 5.7%"),
            ("Arterial Blood Gas pH", "7.21", "7.35 - 7.45"),
            ("Urine Ketones", "3+ Positive", "Negative"),
        ),
        pre_existing_flag=True,
    ),
    ClinicalTemplate(
        template_id="CT-CATARACT",
        synthea_condition_code="193570009",
        synthea_condition_desc="Cataract (disorder)",
        icd10_code="H25.11",
        diagnosis_name="Age-Related Nuclear Cataract — Right Eye",
        procedure_code="PROC-OPHT-109",
        procedure_name="Phacoemulsification with Foldable IOL Implantation (Daycare)",
        ward_type="Daycare Suite",
        typical_los_range=(1, 1),
        typical_room_rate=2500,
        typical_doctor_nursing=22000,
        typical_medicines=4500,
        typical_consumables=6500,
        benchmark_max_bill=65000,
        medications=(
            "Moxifloxacin 0.5% Eye Drops QID",
            "Prednisolone Acetate 1% Eye Drops",
            "Tab. Acetazolamide 250mg BD x 2 days",
        ),
        lab_tests=(
            ("A-Scan Biometry", "Axial length 23.4 mm, IOL +21.5D", "Normal"),
            ("Fasting Blood Sugar", "104 mg/dL", "70 - 100 mg/dL"),
        ),
    ),
)

VALID_ICD10_CODES: set[str] = {t.icd10_code for t in CLINICAL_TEMPLATES} | {
    "I10",
    "E11.9",
    "J45.909",
    "N39.0",
    "K29.70",
}

VALID_PROCEDURE_CODES: set[str] = {t.procedure_code for t in CLINICAL_TEMPLATES}

TEMPLATE_BY_ICD10: dict[str, ClinicalTemplate] = {
    t.icd10_code: t for t in CLINICAL_TEMPLATES
}
TEMPLATE_BY_PROC: dict[str, ClinicalTemplate] = {
    t.procedure_code: t for t in CLINICAL_TEMPLATES
}


_INR_CLEAN_RE = re.compile(r"^\s*(?:₹|inr|rs\.?)?\s*([+-]?[0-9][0-9,]*(?:\.[0-9]+)?)\s*$", re.IGNORECASE)


def parse_inr_amount(raw: Any, *, allow_zero: bool = True) -> float | None:
    """Parse an INR monetary value conservatively without guessing missing/ambiguous strings.

    Accepts ints, floats, Decimals, and formatted INR strings (e.g. ``'₹63,000.00'``,
    ``'INR 5,00,000'``, ``'Rs. 1,250.5'``). Rejects booleans, NaN/Inf, negative
    amounts, and ambiguous text (returns ``None``).
    """
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float, Decimal)):
        try:
            d = Decimal(str(raw))
        except InvalidOperation:
            return None
    elif isinstance(raw, str):
        m = _INR_CLEAN_RE.match(raw)
        if not m:
            return None
        cleaned = m.group(1).replace(",", "")
        try:
            d = Decimal(cleaned)
        except InvalidOperation:
            return None
    else:
        return None

    if not d.is_finite():
        return None
    if d < Decimal("0") or (not allow_zero and d == Decimal("0")):
        return None
    return float(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN))


def calculate_payout(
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
    other_exclusions_deduction: float = 0.0,
    prior_utilized_sum_insured: float = 0.0,
    deductible: float = 0.0,
    icu_excess_deduction: float = 0.0,
    disease_sublimit: float | None = None,
    hold_or_reject: bool = False,
) -> dict[str, float]:
    """Deterministically compute claim deductions, eligible amount, and payout in INR.

    Rules follow standard Indian IRDAI cashless health insurance conventions:
    1. All numeric inputs must be non-negative (and ``stay_days > 0``, total
       billed > 0, ``0 <= co_payment_pct <= 100``).
    2. Room rent above ``room_rent_limit`` incurs direct excess deduction AND
       proportionate deduction on ``doctor_nursing`` associate charges.
    3. Non-payable consumables (``consumables``) are deducted when
       ``consumables_covered`` is False.
    4. Eligible amount is capped at ``sum_insured``.
    5. Co-payment percentage applies to the eligible amount.
    6. If ``policy_status != "active"`` or ``hold_or_reject`` is True,
       ``expected_payout`` is 0.0 (while ``net_calculated_payout`` records the
       underlying arithmetic value for transparent audit).
    """
    if isinstance(stay_days, bool) or not isinstance(stay_days, int) or stay_days <= 0:
        raise ValueError("stay_days must be a positive integer")

    numeric_checks = {
        "room_rent_per_day": room_rent_per_day,
        "doctor_nursing": doctor_nursing,
        "medicines": medicines,
        "consumables": consumables,
        "sum_insured": sum_insured,
        "room_rent_limit": room_rent_limit,
        "co_payment_pct": co_payment_pct,
        "other_exclusions_deduction": other_exclusions_deduction,
        "prior_utilized_sum_insured": prior_utilized_sum_insured,
        "deductible": deductible,
        "icu_excess_deduction": icu_excess_deduction,
    }
    for name, val in numeric_checks.items():
        if isinstance(val, bool) or not isinstance(val, (int, float)) or float(val) < 0:
            raise ValueError(f"{name} must be a non-negative number")

    if disease_sublimit is not None and (
        isinstance(disease_sublimit, bool)
        or not isinstance(disease_sublimit, (int, float))
        or float(disease_sublimit) < 0
    ):
        raise ValueError("disease_sublimit must be a non-negative number or None")

    if float(co_payment_pct) > 100.0:
        raise ValueError("co_payment_pct cannot exceed 100")

    def _q2(val: Decimal) -> Decimal:
        return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)

    d_days = Decimal(stay_days)
    d_room = _q2(Decimal(str(room_rent_per_day)))
    d_doc = _q2(Decimal(str(doctor_nursing)))
    d_med = _q2(Decimal(str(medicines)))
    d_cons = _q2(Decimal(str(consumables)))
    d_si = _q2(Decimal(str(sum_insured)))
    d_limit = _q2(Decimal(str(room_rent_limit)))
    d_copay_pct = Decimal(str(co_payment_pct))
    d_other = _q2(Decimal(str(other_exclusions_deduction)))
    d_prior_si = _q2(Decimal(str(prior_utilized_sum_insured)))
    d_deductible = _q2(Decimal(str(deductible)))
    d_icu_excess = _q2(Decimal(str(icu_excess_deduction)))
    d_available_si = _q2(max(Decimal("0.00"), d_si - d_prior_si))

    d_room_total = _q2(d_days * d_room)
    d_reconciled = _q2(d_room_total + d_doc + d_med + d_cons)
    if d_reconciled <= 0:
        raise ValueError("Total billed amount must be greater than zero")

    if d_limit > 0 and d_room > d_limit:
        d_room_excess = _q2((d_room - d_limit) * d_days)
        d_ratio = (d_room - d_limit) / d_room
        d_prop_ded = _q2(d_doc * d_ratio)
    else:
        d_room_excess = Decimal("0.00")
        d_prop_ded = Decimal("0.00")

    d_excl_cons = Decimal("0.00") if consumables_covered else d_cons
    d_other_clamped = min(d_other, d_reconciled)

    d_raw_eligible = _q2(
        max(
            Decimal("0.00"),
            d_reconciled - d_room_excess - d_prop_ded - d_excl_cons - d_icu_excess - d_other_clamped,
        )
    )
    d_deductible_applied = _q2(min(d_raw_eligible, d_deductible))
    d_after_deductible = _q2(max(Decimal("0.00"), d_raw_eligible - d_deductible_applied))

    if disease_sublimit is not None:
        d_sublimit = _q2(Decimal(str(disease_sublimit)))
        d_after_sublimit = _q2(min(d_after_deductible, d_sublimit))
        d_sublimit_ded = _q2(max(Decimal("0.00"), d_after_deductible - d_after_sublimit))
    else:
        d_after_sublimit = d_after_deductible
        d_sublimit_ded = Decimal("0.00")

    d_capped_eligible = _q2(min(d_after_sublimit, d_available_si))
    d_si_cap_ded = _q2(max(Decimal("0.00"), d_after_sublimit - d_capped_eligible))

    clamped_pct = max(Decimal("0.0"), min(Decimal("100.0"), d_copay_pct))
    d_copay_ded = _q2(d_capped_eligible * (clamped_pct / Decimal("100")))
    d_net_calc = _q2(max(Decimal("0.00"), d_capped_eligible - d_copay_ded))

    if policy_status != "active":
        d_exp_eligible = Decimal("0.00")
        d_exp_ded = d_reconciled
        d_exp_payout = Decimal("0.00")
    elif hold_or_reject:
        d_exp_eligible = d_capped_eligible
        d_exp_ded = _q2(d_reconciled - d_net_calc)
        d_exp_payout = Decimal("0.00")
    else:
        d_exp_eligible = d_capped_eligible
        d_exp_ded = _q2(d_reconciled - d_net_calc)
        d_exp_payout = d_net_calc

    return {
        "room_rent_total": float(d_room_total),
        "reconciled_line_items_total": float(d_reconciled),
        "room_rent_excess_deduction": float(d_room_excess),
        "proportionate_deduction": float(d_prop_ded),
        "excluded_consumables_deduction": float(d_excl_cons),
        "icu_excess_deduction": float(d_icu_excess),
        "other_exclusions_deduction": float(d_other_clamped),
        "deductible_deduction": float(d_deductible_applied),
        "disease_sublimit_deduction": float(d_sublimit_ded),
        "eligible_amount_before_copay": float(d_raw_eligible),
        "sum_insured_cap_deduction": float(d_si_cap_ded),
        "expected_eligible_amount": float(d_exp_eligible),
        "co_payment_deduction": float(d_copay_ded),
        "expected_deductions": float(d_exp_ded),
        "net_calculated_payout": float(d_net_calc),
        "expected_payout": float(d_exp_payout),
    }


def calculate_shared_policy_payouts(
    claims: Sequence[Mapping[str, Any]],
    *,
    annual_sum_insured: float,
    room_rent_limit: float,
    co_payment_pct: float,
    consumables_covered: bool,
    policy_status: str = "active",
    initial_utilized_sum_insured: float = 0.0,
) -> dict[str, Any]:
    """Deterministically settle multiple sequential claims against one shared policy sum insured.

    Tracks utilized sum insured using post-co-pay payable amounts (or remaining balance
    consumption up to ``annual_sum_insured``) so subsequent claims reflect prior utilization
    and exhaustion safely without producing negative payouts.
    """
    if isinstance(annual_sum_insured, bool) or float(annual_sum_insured) < 0:
        raise ValueError("annual_sum_insured must be non-negative")
    if isinstance(initial_utilized_sum_insured, bool) or float(initial_utilized_sum_insured) < 0:
        raise ValueError("initial_utilized_sum_insured must be non-negative")

    total_si = Decimal(str(annual_sum_insured)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    utilized = Decimal(str(initial_utilized_sum_insured)).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    results: list[dict[str, Any]] = []

    for idx, item in enumerate(claims):
        before_rem = max(Decimal("0.00"), total_si - utilized)
        calc = calculate_payout(
            stay_days=int(item["stay_days"]),
            room_rent_per_day=float(item["room_rent_per_day"]),
            doctor_nursing=float(item["doctor_nursing"]),
            medicines=float(item["medicines"]),
            consumables=float(item["consumables"]),
            sum_insured=float(total_si),
            prior_utilized_sum_insured=float(utilized),
            room_rent_limit=float(item.get("room_rent_limit", room_rent_limit)),
            co_payment_pct=float(item.get("co_payment_pct", co_payment_pct)),
            consumables_covered=bool(item.get("consumables_covered", consumables_covered)),
            policy_status=str(item.get("policy_status", policy_status)),
            other_exclusions_deduction=float(item.get("other_exclusions_deduction", 0.0)),
            deductible=float(item.get("deductible", 0.0)),
            icu_excess_deduction=float(item.get("icu_excess_deduction", 0.0)),
            disease_sublimit=float(item["disease_sublimit"]) if item.get("disease_sublimit") is not None else None,
            hold_or_reject=bool(item.get("hold_or_reject", False)),
        )
        paid = Decimal(str(calc["expected_payout"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        utilized = min(total_si, utilized + paid)
        after_rem = max(Decimal("0.00"), total_si - utilized)
        results.append(
            {
                "claim_index": idx,
                "claim_id": str(item.get("claim_id") or f"CLAIM-{idx + 1}"),
                "remaining_sum_insured_before": float(before_rem),
                "remaining_sum_insured_after": float(after_rem),
                "sum_insured_exhausted_before": before_rem <= Decimal("0.00"),
                **calc,
            }
        )

    return {
        "annual_sum_insured": float(total_si),
        "total_utilized_sum_insured": float(utilized),
        "final_remaining_sum_insured": float(max(Decimal("0.00"), total_si - utilized)),
        "claim_results": results,
    }
