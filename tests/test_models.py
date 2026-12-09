
import unittest

from suraksha_claim_processor.models import (
    ExecutionPlan,
    ExecutorName,
    PlanTask,
)


class TestPlanTask(unittest.TestCase):

    def test_valid_task_creation(self):
        task = PlanTask(
            task_id="TASK-001",
            executor=ExecutorName.DOCUMENT_EXTRACTION,
            inputs={"claim_id": "C-7781"},
            expected_output="structured_claim_data",
        )

        self.assertEqual(task.task_id, "TASK-001")

    def test_empty_task_id_rejected(self):
        with self.assertRaises(ValueError):
            PlanTask(
                task_id="",
                executor=ExecutorName.DOCUMENT_EXTRACTION,
                inputs={},
                expected_output="claim_data",
            )

    def test_invalid_executor_rejected(self):
        with self.assertRaises(ValueError):
            PlanTask(
                task_id="TASK-001",
                executor="unknown_executor",
                inputs={},
                expected_output="claim_data",
            )

    def test_self_dependency_rejected(self):
        with self.assertRaises(ValueError):
            PlanTask(
                task_id="TASK-001",
                executor=ExecutorName.POLICY_CHECK,
                inputs={},
                expected_output="policy_result",
                depends_on=("TASK-001",),
            )


class TestExecutionPlan(unittest.TestCase):

    def test_valid_execution_plan(self):
        task = PlanTask(
            task_id="TASK-001",
            executor=ExecutorName.DOCUMENT_EXTRACTION,
            inputs={"claim_id": "C-7781"},
            expected_output="claim_data",
        )

        plan = ExecutionPlan(
            claim_id="C-7781",
            tasks=[task],
        )

        self.assertEqual(plan.claim_id, "C-7781")

    def test_empty_claim_id_rejected(self):
        task = PlanTask(
            task_id="TASK-001",
            executor=ExecutorName.DOCUMENT_EXTRACTION,
            inputs={},
            expected_output="claim_data",
        )

        with self.assertRaises(ValueError):
            ExecutionPlan(claim_id="", tasks=[task])

    def test_empty_task_list_rejected(self):
        with self.assertRaises(ValueError):
            ExecutionPlan(claim_id="C-7781", tasks=[])

    def test_duplicate_task_ids_rejected(self):
        task1 = PlanTask(
            task_id="TASK-001",
            executor=ExecutorName.DOCUMENT_EXTRACTION,
            inputs={},
            expected_output="claim_data",
        )

        task2 = PlanTask(
            task_id="TASK-001",
            executor=ExecutorName.POLICY_CHECK,
            inputs={},
            expected_output="policy_result",
        )

        with self.assertRaises(ValueError):
            ExecutionPlan(
                claim_id="C-7781",
                tasks=[task1, task2],
            )

    def test_unknown_dependency_rejected(self):
        task = PlanTask(
            task_id="TASK-002",
            executor=ExecutorName.POLICY_CHECK,
            inputs={},
            expected_output="policy_result",
            depends_on=("TASK-999",),
        )

        with self.assertRaises(ValueError):
            ExecutionPlan(claim_id="C-7781", tasks=[task])

    def test_circular_dependencies_rejected(self):
        task1 = PlanTask(
            task_id="TASK-001",
            executor=ExecutorName.DOCUMENT_EXTRACTION,
            inputs={},
            expected_output="claim_data",
            depends_on=("TASK-002",),
        )

        task2 = PlanTask(
            task_id="TASK-002",
            executor=ExecutorName.POLICY_CHECK,
            inputs={},
            expected_output="policy_result",
            depends_on=("TASK-001",),
        )

        with self.assertRaisesRegex(
            ValueError,
            "Circular task dependencies detected",
        ):
            ExecutionPlan(
                claim_id="C-7781",
                tasks=[task1, task2],
            )


if __name__ == "__main__":
    unittest.main()
