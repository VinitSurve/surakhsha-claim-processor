
from suraksha_claim_processor.models import (
    ExecutionPlan,
    ExecutorName,
    PlanTask,
)


class Planner:
    """
    Creates execution plans for insurance claims.

    This is a deterministic baseline planner.
    It uses predefined workflow rules rather than an LLM.
    """

    def create_plan(self, claim_id: str) -> ExecutionPlan:
        """
        Generate an execution plan containing five specialized tasks.
        """

        extraction_task = PlanTask(
            task_id="TASK-001",
            executor=ExecutorName.DOCUMENT_EXTRACTION,
            inputs={
                "claim_id": claim_id,
                "source": "claim_documents",
            },
            expected_output="structured_claim_data",
            depends_on=(),
            success_check=(
                "Required claim fields are extracted and validated"
            ),
            failure_handling=(
                "Stop dependent tasks and escalate missing documents"
            ),
        )

        policy_task = PlanTask(
            task_id="TASK-002",
            executor=ExecutorName.POLICY_CHECK,
            inputs={
                "claim_data": "TASK-001.output",
                "policy_data": "policy_record",
            },
            expected_output="policy_validation_result",
            depends_on=("TASK-001",),
            success_check=(
                "Coverage, limits and co-payment rules are evaluated"
            ),
            failure_handling=(
                "Retry temporary failures or escalate unresolved checks"
            ),
        )

        medical_task = PlanTask(
            task_id="TASK-003",
            executor=ExecutorName.MEDICAL_CODE_CHECK,
            inputs={
                "diagnosis_codes": "TASK-001.output.diagnosis_codes",
                "procedure_codes": "TASK-001.output.procedure_codes",
            },
            expected_output="medical_code_validation_result",
            depends_on=("TASK-001",),
            success_check=(
                "Diagnosis and procedure codes are validated"
            ),
            failure_handling=(
                "Flag invalid or unrecognized codes for human review"
            ),
        )

        fraud_task = PlanTask(
            task_id="TASK-004",
            executor=ExecutorName.FRAUD_SCORE,
            inputs={
                "claim_data": "TASK-001.output",
                "fraud_indicators": "available_claim_history",
            },
            expected_output="fraud_risk_assessment",
            depends_on=("TASK-001",),
            success_check=(
                "Risk score and supporting indicators are returned"
            ),
            failure_handling=(
                "Escalate unavailable or unreliable risk assessment"
            ),
        )

        payout_task = PlanTask(
            task_id="TASK-005",
            executor=ExecutorName.PAYOUT_CALCULATOR,
            inputs={
                "claim_data": "TASK-001.output",
                "policy_result": "TASK-002.output",
                "medical_code_result": "TASK-003.output",
            },
            expected_output="payout_calculation_result",
            depends_on=("TASK-002", "TASK-003"),
            success_check=(
                "Eligible amount, deductions and co-pay are calculated"
            ),
            failure_handling=(
                "Stop payout processing and escalate calculation errors"
            ),
        )

        return ExecutionPlan(
            claim_id=claim_id,
            tasks=[
                extraction_task,
                policy_task,
                medical_task,
                fraud_task,
                payout_task,
            ],
        )
