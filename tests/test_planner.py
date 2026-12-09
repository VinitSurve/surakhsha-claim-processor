
import unittest

from suraksha_claim_processor.models import ExecutorName
from suraksha_claim_processor.planner import Planner


class TestPlanner(unittest.TestCase):

    def setUp(self):
        self.planner = Planner()

    def test_planner_creates_execution_plan(self):
        plan = self.planner.create_plan("C-7781")

        self.assertEqual(plan.claim_id, "C-7781")
        self.assertEqual(len(plan.tasks), 5)

    def test_planner_assigns_all_five_executors(self):
        plan = self.planner.create_plan("C-7781")

        executors = {
            task.executor for task in plan.tasks
        }

        expected_executors = {
            ExecutorName.DOCUMENT_EXTRACTION,
            ExecutorName.POLICY_CHECK,
            ExecutorName.MEDICAL_CODE_CHECK,
            ExecutorName.FRAUD_SCORE,
            ExecutorName.PAYOUT_CALCULATOR,
        }

        self.assertEqual(executors, expected_executors)

    def test_parallel_tasks_depend_on_extraction(self):
        plan = self.planner.create_plan("C-7781")

        tasks = {
            task.executor: task for task in plan.tasks
        }

        parallel_executors = [
            ExecutorName.POLICY_CHECK,
            ExecutorName.MEDICAL_CODE_CHECK,
            ExecutorName.FRAUD_SCORE,
        ]

        for executor in parallel_executors:
            self.assertEqual(
                tasks[executor].depends_on,
                ("TASK-001",),
            )

    def test_payout_waits_for_policy_and_medical_checks(self):
        plan = self.planner.create_plan("C-7781")

        payout_task = next(
            task
            for task in plan.tasks
            if task.executor == ExecutorName.PAYOUT_CALCULATOR
        )

        self.assertEqual(
            set(payout_task.depends_on),
            {"TASK-002", "TASK-003"},
        )

    def test_plan_contains_failure_handling(self):
        plan = self.planner.create_plan("C-7781")

        for task in plan.tasks:
            self.assertTrue(task.failure_handling.strip())

    def test_plan_is_validated(self):
        plan = self.planner.create_plan("C-7781")

        self.assertEqual(len(plan.tasks), 5)


if __name__ == "__main__":
    unittest.main()
