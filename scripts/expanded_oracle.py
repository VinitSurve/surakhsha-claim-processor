#!/usr/bin/env python3
"""Independent Decimal financial oracle and expanded 40-scenario taxonomy for Suraksha.

Zero imports from ``suraksha_claim_processor.executors`` or ``financials.calculate_payout``
so ground-truth payouts are calculated completely independently from the production code
being evaluated.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any


def q2(value: Decimal | int | float | str) -> Decimal:
    """Quantize a value to 2 decimal places (INR paise) using banker's rounding."""
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


@dataclass(frozen=True)
class ExpandedHospital:
    hospital_id: str
    hospital_name: str
    city: str
    state: str
    rohini_id: str
    network_hospital: bool
    tier: str  # "metro" | "tier2"


FICTIONAL_HOSPITALS_15: tuple[ExpandedHospital, ...] = (
    ExpandedHospital("HOSP-01", "Sahyadri Multispecialty Hospital", "Pune", "Maharashtra", "8900080112001", True, "metro"),
    ExpandedHospital("HOSP-02", "Indraprastha Lifeline Medical Centre", "New Delhi", "Delhi", "8900080112002", True, "metro"),
    ExpandedHospital("HOSP-03", "Kaveri Institute of Medical Sciences", "Bengaluru", "Karnataka", "8900080112003", True, "metro"),
    ExpandedHospital("HOSP-04", "Deccan Medicity & Trauma Hospital", "Hyderabad", "Telangana", "8900080112004", True, "metro"),
    ExpandedHospital("HOSP-05", "Western Coast Care Hospital", "Mumbai", "Maharashtra", "8900080112005", True, "metro"),
    ExpandedHospital("HOSP-06", "Coromandel Heart & Surgical Institute", "Chennai", "Tamil Nadu", "8900080112006", True, "metro"),
    ExpandedHospital("HOSP-07", "Sabarmati Apex Health Centre", "Ahmedabad", "Gujarat", "8900080112007", True, "metro"),
    ExpandedHospital("HOSP-08", "Hooghly Heritage Nursing Home", "Kolkata", "West Bengal", "8900080112008", True, "metro"),
    ExpandedHospital("HOSP-09", "Aravalli City Care Hospital", "Jaipur", "Rajasthan", "8900080112009", False, "tier2"),
    ExpandedHospital("HOSP-10", "Malabar Specialty Medical Trust", "Kochi", "Kerala", "8900080112010", True, "tier2"),
    ExpandedHospital("HOSP-11", "Gomti Valley Super Specialty Hospital", "Lucknow", "Uttar Pradesh", "8900080112011", True, "tier2"),
    ExpandedHospital("HOSP-12", "Shivalik Crest Regional Medical Centre", "Chandigarh", "Chandigarh", "8900080112012", True, "tier2"),
    ExpandedHospital("HOSP-13", "Vindhya Arogyadham Hospital", "Bhopal", "Madhya Pradesh", "8900080112013", False, "tier2"),
    ExpandedHospital("HOSP-14", "Kalinga Bay Care & Diagnostics", "Bhubaneswar", "Odisha", "8900080112014", True, "tier2"),
    ExpandedHospital("HOSP-15", "Godavari Lotus Surgical Clinic", "Nagpur", "Maharashtra", "8900080112015", True, "tier2"),
)


@dataclass(frozen=True)
class SyntheticCondition:
    template_id: str
    admission_mode: str  # "routine" | "planned_surgery" | "emergency" | "daycare"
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
    lab_tests: tuple[tuple[str, str, str], ...]
    comorbidity_icd10: tuple[str, ...]
    pre_existing_flag: bool = False
    typical_sublimit: int | None = None


SYNTHETIC_CONDITIONS: tuple[SyntheticCondition, ...] = (
    SyntheticCondition(
        "CT-DENGUE", "emergency", "A97.1", "Dengue Fever with Warning Signs (Thrombocytopenia)",
        "PROC-MED-104", "Inpatient IV Fluid Resuscitation & Platelet Monitoring", "Semi-Private Ward",
        (3, 6), 3500, 18000, 9500, 3200, 75000,
        ("Inj. Paracetamol 1g IV Q8H", "IV Ringer Lactate 500mL", "Tab. Pantoprazole 40mg OD", "ORS Sachet"),
        (("Dengue NS1 Antigen", "Positive", "Negative"), ("Platelet Count", "64,000 /cu.mm", "150,000 - 450,000 /cu.mm"), ("Serum Creatinine", "0.9 mg/dL", "0.6 - 1.2 mg/dL")),
        ("K29.70", "N39.0"), False, None,
    ),
    SyntheticCondition(
        "CT-APPENDICITIS", "planned_surgery", "K35.80", "Acute Uncomplicated Appendicitis",
        "PROC-SURG-210", "Laparoscopic Appendectomy under General Anesthesia", "Twin Sharing Room",
        (2, 4), 4200, 48000, 14000, 7800, 135000,
        ("Inj. Ceftriaxone 1g IV BD", "Inj. Metronidazole 500mg IV TDS", "Inj. Diclofenac 75mg IV SOS", "Tab. Cefixime 200mg BD"),
        (("Total Leukocyte Count (WBC)", "15,400 /cu.mm", "4,000 - 11,000 /cu.mm"), ("USG Whole Abdomen", "Dilated non-compressible appendix (9mm)", "Normal"), ("Serum Electrolytes", "139 / 4.1 mmol/L", "135-145 / 3.5-5.1 mmol/L")),
        ("K29.70", "I10"), False, 90000,
    ),
    SyntheticCondition(
        "CT-PNEUMONIA", "emergency", "J18.9", "Community-Acquired Pneumonia with Hypoxemia",
        "PROC-PULM-118", "Inpatient Nebulization, Oxygen Therapy & IV Antibiotics", "Single Standard Room",
        (4, 8), 4800, 26000, 18500, 5200, 120000,
        ("Inj. Piperacillin-Tazobactam 4.5g IV TDS", "Tab. Azithromycin 500mg OD", "Duolin + Budecort Nebulization Q6H", "Tab. Paracetamol 650mg SOS"),
        (("Chest X-Ray PA View", "Right lower zone consolidation", "Clear lung fields"), ("CRP Quantitative", "68.4 mg/L", "< 5.0 mg/L"), ("SpO2 on Room Air", "90%", "95 - 100%")),
        ("J45.909", "I10", "E11.9"), False, None,
    ),
    SyntheticCondition(
        "CT-CAD", "emergency", "I21.4", "Non-ST Elevation Myocardial Infarction (NSTEMI)",
        "PROC-CARD-305", "Coronary Angiography & PTCA with Drug-Eluting Stent", "ICU + Single Room",
        (3, 7), 6500, 92000, 28000, 18500, 290000,
        ("Tab. Aspirin 75mg OD", "Tab. Ticagrelor 90mg BD", "Tab. Atorvastatin 40mg HS", "Inj. Enoxaparin 60mg SC BD"),
        (("High-Sensitivity Troponin-I", "1,420 pg/mL", "< 19 pg/mL"), ("12-Lead ECG", "ST depression V4-V6", "Normal sinus rhythm"), ("2D Echocardiography", "LVEF 48%", "LVEF >= 55%")),
        ("I10", "E11.9"), True, 200000,
    ),
    SyntheticCondition(
        "CT-FRACTURE", "planned_surgery", "S82.201A", "Closed Fracture Shaft of Right Tibia",
        "PROC-ORTH-412", "Closed Reduction & Intramedullary Interlocking Nailing", "Semi-Private Ward",
        (3, 6), 4000, 56000, 13500, 11500, 175000,
        ("Inj. Cefuroxime 1.5g IV BD", "Inj. Tramadol 50mg IV SOS", "Tab. Calcium + Vitamin D3 OD", "Tab. Trypsin-Chymotrypsin BD"),
        (("X-Ray Right Leg AP/Lat", "Mid-shaft transverse tibial fracture", "Intact cortex"), ("Hemoglobin", "11.9 g/dL", "12.0 - 16.0 g/dL"), ("PT / INR", "1.06", "0.8 - 1.2")),
        ("I10",), False, 120000,
    ),
    SyntheticCondition(
        "CT-CKD-AKI", "routine", "N17.9", "Acute Kidney Injury with Electrolyte Imbalance",
        "PROC-NEPH-221", "Inpatient Renal Replacement Monitoring & IV Correction", "Single Standard Room",
        (4, 8), 4500, 32000, 16000, 5800, 145000,
        ("Inj. Furosemide 40mg IV BD", "Tab. Sodium Bicarbonate 500mg TDS", "Inj. Ondansetron 4mg IV SOS", "Renal Nutritional Supplement"),
        (("Serum Creatinine", "3.4 mg/dL", "0.6 - 1.2 mg/dL"), ("Blood Urea Nitrogen", "48 mg/dL", "7 - 20 mg/dL"), ("Serum Potassium", "5.6 mmol/L", "3.5 - 5.1 mmol/L")),
        ("I10", "E11.9", "N39.0"), True, None,
    ),
    SyntheticCondition(
        "CT-CHOLECYSTITIS", "planned_surgery", "K80.00", "Acute Calculous Cholecystitis",
        "PROC-SURG-215", "Laparoscopic Cholecystectomy", "Twin Sharing Room",
        (2, 5), 4000, 52000, 12500, 8200, 145000,
        ("Inj. Cefoperazone-Sulbactam 1.5g IV BD", "Inj. Paracetamol 1g IV Q8H", "Tab. Ursodeoxycholic Acid 300mg BD"),
        (("USG Hepatobiliary", "Gallbladder wall thickening with calculi", "Normal"), ("Total Bilirubin", "1.9 mg/dL", "0.2 - 1.2 mg/dL"), ("Alkaline Phosphatase", "164 U/L", "44 - 147 U/L")),
        ("K29.70", "E11.9"), False, 95000,
    ),
    SyntheticCondition(
        "CT-ANEMIA-GI", "routine", "D50.0", "Severe Iron-Deficiency Anemia Secondary to Upper GI Bleed",
        "PROC-GAST-140", "Diagnostic Upper GI Endoscopy & Packed RBC Transfusion", "Semi-Private Ward",
        (3, 5), 3600, 24000, 14500, 4600, 105000,
        ("Inj. Pantoprazole 40mg IV BD", "Inj. Ferric Carboxymaltose 500mg IV", "Tab. Sucralfate 1g QID"),
        (("Hemoglobin", "6.4 g/dL", "12.0 - 16.0 g/dL"), ("Serum Ferritin", "8.2 ng/mL", "15 - 150 ng/mL"), ("Upper GI Endoscopy", "Healing antral ulcer", "Normal mucosa")),
        ("K29.70",), False, None,
    ),
    SyntheticCondition(
        "CT-DIABETES-KETO", "emergency", "E11.10", "Type 2 Diabetes Mellitus with Ketoacidosis",
        "PROC-ENDO-132", "ICU Insulin Infusion & Electrolyte Stabilization", "ICU + Single Room",
        (3, 7), 5000, 31000, 17000, 5400, 135000,
        ("Inj. Regular Human Insulin IV Infusion", "IV Normal Saline 0.9%", "Inj. Potassium Chloride Infusion", "Tab. Metformin 500mg BD"),
        (("Random Blood Glucose", "418 mg/dL", "70 - 140 mg/dL"), ("HbA1c", "10.4%", "< 5.7%"), ("Arterial Blood Gas pH", "7.21", "7.35 - 7.45")),
        ("I10", "N39.0"), True, None,
    ),
    SyntheticCondition(
        "CT-CATARACT", "daycare", "H25.11", "Age-Related Nuclear Cataract - Right Eye",
        "PROC-OPHT-109", "Phacoemulsification with Foldable IOL Implantation (Daycare)", "Daycare Suite",
        (1, 2), 2500, 22000, 4500, 6500, 65000,
        ("Moxifloxacin 0.5% Eye Drops QID", "Prednisolone Acetate 1% Eye Drops", "Tab. Acetazolamide 250mg BD"),
        (("A-Scan Biometry", "Axial length 23.4 mm, IOL +21.5D", "Normal"), ("Fasting Blood Sugar", "104 mg/dL", "70 - 100 mg/dL")),
        ("E11.9", "I10"), False, 40000,
    ),
)

COMORBIDITY_DESC = {
    "I10": "Essential (Primary) Hypertension",
    "E11.9": "Type 2 Diabetes Mellitus without Complications",
    "J45.909": "Unspecified Asthma, Uncomplicated",
    "N39.0": "Urinary Tract Infection, Site Not Specified",
    "K29.70": "Gastritis, Unspecified, without Bleeding",
}

# Scenario distribution summing to exactly 2,250 new claims across 9 batches of 250
# Splits target 1,575 development (70%), 338 validation (15%), 337 held_out_test (15%)
# Combined with 250 existing (175 train + 37 val + 38 test) = 1,750 / 375 / 375 = 70% / 15% / 15%
EXPANDED_SCENARIOS: dict[str, dict[str, Any]] = {
    # Section 4A: Normal claims (450)
    "complete_valid_routine": {"count": 180, "category": "valid_approval", "core_compatible": True},
    "complete_valid_planned_surgery": {"count": 110, "category": "valid_approval", "core_compatible": True},
    "complete_valid_emergency": {"count": 90, "category": "valid_approval", "core_compatible": True},
    "complete_valid_long_stay": {"count": 70, "category": "valid_approval", "core_compatible": True},

    # Section 4B: Policy restrictions (480)
    "room_rent_limit_exceeded": {"count": 80, "category": "deduction_adjustment", "core_compatible": True},
    "icu_limit_exceeded": {"count": 40, "category": "extended_policy_restriction", "core_compatible": False},
    "co_payment_applicable": {"count": 80, "category": "deduction_adjustment", "core_compatible": True},
    "deductible_applicable": {"count": 45, "category": "extended_policy_restriction", "core_compatible": False},
    "disease_sublimit_capped": {"count": 40, "category": "extended_policy_restriction", "core_compatible": False},
    "waiting_period_violation": {"count": 40, "category": "extended_policy_restriction", "core_compatible": False},
    "non_covered_procedure_exclusion": {"count": 35, "category": "extended_policy_restriction", "core_compatible": False},
    "policy_expired": {"count": 40, "category": "policy_invalid", "core_compatible": True},
    "invalid_policy_number": {"count": 40, "category": "policy_invalid", "core_compatible": True},
    "insufficient_sum_insured": {"count": 40, "category": "extended_policy_restriction", "core_compatible": False},

    # Section 4C: Financial complexity (280)
    "excluded_consumables": {"count": 80, "category": "deduction_adjustment", "core_compatible": True},
    "multi_restriction_compound": {"count": 65, "category": "deduction_adjustment", "core_compatible": True},
    "package_based_billing": {"count": 45, "category": "extended_financial_complexity", "core_compatible": True},
    "zero_payable_claim": {"count": 45, "category": "extended_financial_complexity", "core_compatible": True},
    "incorrect_bill_totals": {"count": 45, "category": "consistency_mismatch", "core_compatible": True},

    # Section 4D: Medical complexity (230)
    "multi_diagnosis_multi_procedure": {"count": 80, "category": "medical_complexity", "core_compatible": True},
    "surgical_complication_stay": {"count": 40, "category": "medical_complexity", "core_compatible": True},
    "unrecognized_medical_codes": {"count": 55, "category": "medical_validation", "core_compatible": True},
    "inconsistent_diagnosis": {"count": 55, "category": "medical_validation", "core_compatible": True},

    # Section 4E: Document quality & consistency (260)
    "missing_or_unreadable_amounts": {"count": 45, "category": "ocr_quality_escalation", "core_compatible": True},
    "conflicting_dates": {"count": 55, "category": "consistency_mismatch", "core_compatible": True},
    "mismatched_identifiers": {"count": 55, "category": "consistency_mismatch", "core_compatible": True},
    "multi_doc_inconsistent_values": {"count": 55, "category": "consistency_mismatch", "core_compatible": True},
    "degraded_scan_ocr_challenge": {"count": 50, "category": "ocr_quality_challenge", "core_compatible": True},

    # Section 4F: Fraud & suspicious indicators (240) - NEVER confirmed fraud!
    "duplicate_bill": {"count": 60, "category": "consistency_mismatch", "core_compatible": True},
    "duplicate_procedures": {"count": 45, "category": "fraud_risk_indicator", "core_compatible": True},
    "unusually_high_billing": {"count": 45, "category": "fraud_risk_indicator", "core_compatible": True},
    "suspicious_claim_patterns": {"count": 45, "category": "fraud_risk_indicator", "core_compatible": True},
    "duplicate_claim_attempt": {"count": 45, "category": "extended_fraud_indicator", "core_compatible": False},

    # Section 4G/4H: Operational failures, missing docs, replanning & human review (310)
    "missing_claim_form": {"count": 45, "category": "missing_document", "core_compatible": True},
    "missing_discharge_summary": {"count": 45, "category": "missing_document", "core_compatible": True},
    "missing_hospital_bill": {"count": 45, "category": "missing_document", "core_compatible": True},
    "missing_policy_schedule": {"count": 40, "category": "missing_document", "core_compatible": True},
    "missing_policy_information": {"count": 40, "category": "operational_failure", "core_compatible": True},
    "human_review_required": {"count": 50, "category": "human_review", "core_compatible": True},
    "operational_failure_simulation": {"count": 45, "category": "operational_failure", "core_compatible": False},
}


def independent_decimal_ground_truth(
    *,
    stay_days: int,
    room_rent_per_day: Decimal,
    doctor_nursing: Decimal,
    medicines: Decimal,
    consumables: Decimal,
    sum_insured: Decimal,
    prior_utilized_sum_insured: Decimal,
    room_rent_limit: Decimal,
    co_payment_pct: Decimal,
    consumables_covered: bool,
    deductible: Decimal = Decimal("0.00"),
    disease_sublimit: Decimal | None = None,
    icu_excess_deduction: Decimal = Decimal("0.00"),
    other_exclusions_deduction: Decimal = Decimal("0.00"),
    policy_status: str = "active",
    hold_or_reject: bool = False,
) -> dict[str, float]:
    """Independently compute INR financials using Python Decimal ROUND_HALF_EVEN.

    Does NOT import or delegate to ``financials.calculate_payout``.
    """
    d_days = Decimal(stay_days)
    d_rr = q2(room_rent_per_day)
    d_doc = q2(doctor_nursing)
    d_med = q2(medicines)
    d_cons = q2(consumables)
    d_si = q2(sum_insured)
    d_prior = q2(prior_utilized_sum_insured)
    d_avail_si = q2(max(Decimal("0.00"), d_si - d_prior))
    d_limit = q2(room_rent_limit)
    d_copay_pct = Decimal(str(co_payment_pct))
    d_deductible = q2(deductible)
    d_icu_excess = q2(icu_excess_deduction)
    d_other = q2(other_exclusions_deduction)

    d_room_total = q2(d_days * d_rr)
    d_reconciled = q2(d_room_total + d_doc + d_med + d_cons)

    if d_limit > Decimal("0.00") and d_rr > d_limit:
        d_room_excess = q2((d_rr - d_limit) * d_days)
        d_prop_ded = q2(d_doc * ((d_rr - d_limit) / d_rr))
    else:
        d_room_excess = Decimal("0.00")
        d_prop_ded = Decimal("0.00")

    d_excl_cons = Decimal("0.00") if consumables_covered else d_cons
    d_other_clamped = min(d_other, d_reconciled)

    d_raw_eligible = q2(
        max(
            Decimal("0.00"),
            d_reconciled - d_room_excess - d_prop_ded - d_excl_cons - d_icu_excess - d_other_clamped,
        )
    )

    d_deductible_applied = q2(min(d_raw_eligible, d_deductible))
    d_after_deductible = q2(max(Decimal("0.00"), d_raw_eligible - d_deductible_applied))

    if disease_sublimit is not None:
        d_sublimit = q2(disease_sublimit)
        d_after_sublimit = q2(min(d_after_deductible, d_sublimit))
        d_sublimit_ded = q2(max(Decimal("0.00"), d_after_deductible - d_after_sublimit))
    else:
        d_after_sublimit = d_after_deductible
        d_sublimit_ded = Decimal("0.00")

    d_capped_eligible = q2(min(d_after_sublimit, d_avail_si))
    d_si_cap_ded = q2(max(Decimal("0.00"), d_after_sublimit - d_capped_eligible))

    d_copay_ded = q2(d_capped_eligible * (d_copay_pct / Decimal("100")))
    d_net_calc = q2(max(Decimal("0.00"), d_capped_eligible - d_copay_ded))

    if policy_status != "active":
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
            "expected_eligible_amount": 0.0,
            "co_payment_deduction": float(d_copay_ded),
            "expected_deductions": float(d_reconciled),
            "net_calculated_payout": float(d_net_calc),
            "expected_payout": 0.0,
        }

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
        "expected_eligible_amount": float(d_capped_eligible),
        "co_payment_deduction": float(d_copay_ded),
        "expected_deductions": float(q2(d_reconciled - d_net_calc)),
        "net_calculated_payout": float(d_net_calc),
        "expected_payout": 0.0 if hold_or_reject else float(d_net_calc),
    }
