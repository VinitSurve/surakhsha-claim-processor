
from collections import deque
from dataclasses import asdict, dataclass
from enum import Enum


class ExecutorName(str, Enum):
    DOCUMENT_EXTRACTION = "document_extraction"
    POLICY_CHECK = "policy_check"
    MEDICAL_CODE_CHECK = "medical_code_check"
    FRAUD_SCORE = "fraud_score"
    PAYOUT_CALCULATOR = "payout_calculator"


@dataclass
class PlanTask:
    task_id: str
    executor: ExecutorName
    inputs: dict[str, object]
    expected_output: str
    depends_on: tuple[str, ...] = ()
    success_check: str = ""
    failure_handling: str = ""

    def __post_init__(self) -> None:
        if not self.task_id.strip():
            raise ValueError("Task ID cannot be empty")

        if not isinstance(self.executor, ExecutorName):
            raise ValueError("Invalid executor name")

        if not self.expected_output.strip():
            raise ValueError("Expected output cannot be empty")

        if self.task_id in self.depends_on:
            raise ValueError("A task cannot depend on itself")

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ExecutionPlan:
    claim_id: str
    tasks: list[PlanTask]

    def __post_init__(self) -> None:
        if not self.claim_id.strip():
            raise ValueError("Claim ID cannot be empty")

        if not self.tasks:
            raise ValueError("Execution plan must contain tasks")

        task_ids = [task.task_id for task in self.tasks]

        if len(task_ids) != len(set(task_ids)):
            raise ValueError("Task IDs must be unique")

        known_task_ids = set(task_ids)

        for task in self.tasks:
            for dependency in task.depends_on:
                if dependency not in known_task_ids:
                    raise ValueError(
                        f"Unknown dependency: {dependency}"
                    )

        self._validate_acyclic_dependencies()

    def _validate_acyclic_dependencies(self) -> None:
        dependents = {task.task_id: [] for task in self.tasks}
        dependency_count = {
            task.task_id: len(task.depends_on)
            for task in self.tasks
        }

        for task in self.tasks:
            for dependency in task.depends_on:
                dependents[dependency].append(task.task_id)

        ready = deque(
            task_id
            for task_id, count in dependency_count.items()
            if count == 0
        )

        processed_count = 0

        while ready:
            completed_task = ready.popleft()
            processed_count += 1

            for dependent in dependents[completed_task]:
                dependency_count[dependent] -= 1

                if dependency_count[dependent] == 0:
                    ready.append(dependent)

        if processed_count != len(self.tasks):
            raise ValueError("Circular task dependencies detected")

    def to_dict(self) -> dict:
        return asdict(self)
