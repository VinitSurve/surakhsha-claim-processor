"""Explicit Draft 2020-12 JSON schemas for validating Qwen3:8B agent responses."""

from __future__ import annotations

from typing import Any

EXECUTOR_ENUM = [
    "document_extraction",
    "policy_check",
    "medical_code_check",
    "fraud_score",
    "payout_calculator",
]

DOC_TYPE_ENUM = [
    "claim_form",
    "hospital_bill",
    "discharge_summary",
    "prescription_or_lab",
    "policy_schedule",
]

PLANNER_PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "claim_id",
        "plan_rationale",
        "missing_information",
        "replan_needed",
        "replan_reason",
        "tasks",
    ],
    "properties": {
        "claim_id": {"type": "string", "minLength": 1},
        "plan_rationale": {"type": "string", "minLength": 1},
        "missing_information": {
            "type": "array",
            "maxItems": 6,
            "items": {"type": "string"},
        },
        "replan_needed": {"type": "boolean"},
        "replan_reason": {"type": "string"},
        "tasks": {
            "type": "array",
            "minItems": 1,
            "maxItems": 5,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "task_id",
                    "executor",
                    "expected_output",
                    "depends_on",
                    "success_check",
                    "failure_handling",
                ],
                "properties": {
                    "task_id": {"type": "string", "minLength": 1},
                    "executor": {"type": "string", "enum": EXECUTOR_ENUM},
                    "expected_output": {"type": "string", "minLength": 1},
                    "depends_on": {
                        "type": "array",
                        "maxItems": 4,
                        "items": {"type": "string"},
                    },
                    "success_check": {"type": "string", "minLength": 1},
                    "failure_handling": {"type": "string", "minLength": 1},
                },
            },
        },
    },
}

PLANNER_REPLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action", "replan_reason", "tasks_to_rerun", "escalation_notes"],
    "properties": {
        "action": {
            "type": "string",
            "enum": [
                "finalize_pending_human_decision",
                "replan",
                "escalate_missing_info",
                "escalate_conflict",
                "escalate_technical_failure",
            ],
        },
        "replan_reason": {"type": "string", "minLength": 1},
        "tasks_to_rerun": {
            "type": "array",
            "maxItems": 3,
            "items": {"type": "string", "enum": EXECUTOR_ENUM},
        },
        "escalation_notes": {
            "type": "array",
            "maxItems": 4,
            "items": {"type": "string"},
        },
    },
}

DOCUMENT_INTERPRETATION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "claim_id",
        "classifications",
        "missing_documents",
        "duplicate_documents",
        "extracted_fields",
        "inconsistencies",
        "uncertainties",
    ],
    "properties": {
        "claim_id": {"type": "string"},
        "classifications": {
            "type": "array",
            "maxItems": 8,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["filename", "document_type", "evidence_quote"],
                "properties": {
                    "filename": {"type": "string"},
                    "document_type": {"type": "string", "enum": DOC_TYPE_ENUM},
                    "evidence_quote": {"type": "string"},
                },
            },
        },
        "missing_documents": {
            "type": "array",
            "maxItems": 5,
            "items": {"type": "string", "enum": DOC_TYPE_ENUM},
        },
        "duplicate_documents": {
            "type": "array",
            "maxItems": 5,
            "items": {"type": "string"},
        },
        "extracted_fields": {
            "type": "object",
            "additionalProperties": False,
            "required": [
                "claim_id",
                "patient_id",
                "policy_id",
                "hospital_name",
                "admission_date",
                "discharge_date",
                "stay_days",
                "room_rent_per_day",
                "doctor_nursing",
                "medicines",
                "consumables",
                "printed_bill_total",
                "diagnosis_codes",
                "procedure_codes",
            ],
            "properties": {
                "claim_id": {"type": ["string", "null"]},
                "patient_id": {"type": ["string", "null"]},
                "policy_id": {"type": ["string", "null"]},
                "hospital_name": {"type": ["string", "null"]},
                "admission_date": {"type": ["string", "null"]},
                "discharge_date": {"type": ["string", "null"]},
                "stay_days": {"type": ["integer", "null"]},
                "room_rent_per_day": {"type": ["number", "null"]},
                "doctor_nursing": {"type": ["number", "null"]},
                "medicines": {"type": ["number", "null"]},
                "consumables": {"type": ["number", "null"]},
                "printed_bill_total": {"type": ["number", "null"]},
                "diagnosis_codes": {"type": "array", "items": {"type": "string"}},
                "procedure_codes": {"type": "array", "items": {"type": "string"}},
            },
        },
        "inconsistencies": {
            "type": "array",
            "maxItems": 5,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["issue_type", "documents_involved", "details"],
                "properties": {
                    "issue_type": {"type": "string"},
                    "documents_involved": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
                    "details": {"type": "string"},
                },
            },
        },
        "uncertainties": {
            "type": "array",
            "maxItems": 5,
            "items": {"type": "string"},
        },
    },
}

POLICY_AGENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "policy_status",
        "policy_valid",
        "room_rent_limit",
        "co_payment_pct",
        "consumables_covered",
        "exclusions",
        "waiting_periods",
        "conflicts_detected",
        "missing_policy_terms",
        "evidence",
    ],
    "properties": {
        "policy_status": {
            "type": "string",
            "enum": ["active", "expired", "invalid", "missing", "conflicting"],
        },
        "policy_valid": {"type": "boolean"},
        "room_rent_limit": {"type": ["number", "null"]},
        "co_payment_pct": {"type": ["number", "null"]},
        "consumables_covered": {"type": ["boolean", "null"]},
        "exclusions": {"type": "array", "maxItems": 8, "items": {"type": "string"}},
        "waiting_periods": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
        "conflicts_detected": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
        "missing_policy_terms": {"type": "array", "maxItems": 6, "items": {"type": "string"}},
        "evidence": {
            "type": "array",
            "maxItems": 3,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["clause", "quote"],
                "properties": {
                    "clause": {"type": "string"},
                    "quote": {"type": "string"},
                },
            },
        },
    },
}

MEDICAL_AGENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "diagnosis_codes",
        "procedure_codes",
        "syntactically_valid_codes",
        "unsupported_or_invalid_codes",
        "policy_coverage_conflicts",
        "uncertain_mappings",
        "requires_human_review",
        "basis_explanation",
    ],
    "properties": {
        "diagnosis_codes": {"type": "array", "maxItems": 8, "items": {"type": "string"}},
        "procedure_codes": {"type": "array", "maxItems": 8, "items": {"type": "string"}},
        "syntactically_valid_codes": {"type": "array", "maxItems": 10, "items": {"type": "string"}},
        "unsupported_or_invalid_codes": {"type": "array", "maxItems": 8, "items": {"type": "string"}},
        "policy_coverage_conflicts": {"type": "array", "maxItems": 6, "items": {"type": "string"}},
        "uncertain_mappings": {"type": "array", "maxItems": 6, "items": {"type": "string"}},
        "requires_human_review": {"type": "boolean"},
        "basis_explanation": {"type": "string"},
    },
}

FRAUD_AGENT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "fraud_risk_level",
        "risk_score",
        "observed_indicators",
        "uncertainty_notes",
        "requires_human_review",
        "confirmed_fraud",
    ],
    "properties": {
        "fraud_risk_level": {"type": "string", "enum": ["low", "medium", "high"]},
        "risk_score": {"type": "number", "minimum": 0.0, "maximum": 1.0},
        "observed_indicators": {
            "type": "array",
            "maxItems": 6,
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["indicator", "basis"],
                "properties": {
                    "indicator": {"type": "string"},
                    "basis": {"type": "string"},
                },
            },
        },
        "uncertainty_notes": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
        "requires_human_review": {"type": "boolean"},
        "confirmed_fraud": {"type": "boolean"},
    },
}
