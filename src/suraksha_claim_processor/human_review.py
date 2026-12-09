"""Human-in-the-loop decision model, officer authorization, and append-only audit log.

The automated Suraksha pipeline never independently approves or rejects claims.
Automated executors emit ``PENDING_HUMAN_DECISION`` along with provisional
payout calculations, deduction explanations, validation failures, and
supporting evidence. Only an authorized human claims officer can record a
final claim decision (approve, approve with deductions, reject, or request
additional documents), and every decision is appended to an immutable log.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
from dataclasses import asdict, dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Iterable

WORKFLOW_PENDING_HUMAN_DECISION = "PENDING_HUMAN_DECISION"


class IssueCategory(str, Enum):
    """Distinct diagnostic categories surfaced to the human claims officer."""

    POLICY_VALIDATION_FAILED = "policy_validation_failed"
    MISSING_POLICY_INFORMATION = "missing_policy_information"
    POLICY_EXPIRED = "policy_expired"
    MEDICAL_VALIDATION_FAILED = "medical_validation_failed"
    FRAUD_RISK_FLAGGED = "fraud_risk_flagged"
    BILL_DISCREPANCY = "bill_discrepancy"
    HUMAN_DECISION_PENDING = "human_decision_pending"
    MISSING_DOCUMENTS = "missing_documents"


class RecommendedAction(str, Enum):
    """Non-binding automated recommendations presented for human officer review."""

    RECOMMEND_APPROVAL = "RECOMMEND_APPROVAL"
    RECOMMEND_APPROVAL_WITH_DEDUCTIONS = "RECOMMEND_APPROVAL_WITH_DEDUCTIONS"
    RECOMMEND_REQUEST_DOCUMENTS = "RECOMMEND_REQUEST_DOCUMENTS"
    RECOMMEND_REJECTION = "RECOMMEND_REJECTION"
    RECOMMEND_ESCALATION = "RECOMMEND_ESCALATION"


class HumanDecisionType(str, Enum):
    """Authoritative decisions reserved exclusively for authorized human claims officers."""

    APPROVE = "APPROVED"
    REJECT = "REJECTED"
    APPROVE_WITH_DEDUCTIONS = "APPROVED_WITH_DEDUCTIONS"
    REQUEST_ADDITIONAL_DOCUMENTS = "ADDITIONAL_DOCUMENTS_REQUESTED"


DEFAULT_AUTHORIZED_OFFICERS: frozenset[str] = frozenset(
    {
        "OFFICER-101",
        "OFFICER-102",
        "OFFICER-SENIOR-01",
        "CLAIMS-HEAD-01",
    }
)

_NON_HUMAN_TOKENS = ("AUTO", "SYSTEM", "BOT", "LLM", "AI", "EXECUTOR", "PIPELINE", "AGENT")


@dataclass(frozen=True)
class HumanDecision:
    """Immutable record of an authorized human claims officer's decision."""

    claim_id: str
    officer_id: str
    decision: HumanDecisionType
    decision_reason: str
    timestamp: str
    previous_workflow_status: str
    supporting_evidence: dict[str, Any]
    approved_payout: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.claim_id, str) or not self.claim_id.strip():
            raise ValueError("claim_id cannot be empty")
        if not isinstance(self.officer_id, str) or not self.officer_id.strip():
            raise ValueError("officer_id cannot be empty")
        upper_officer = self.officer_id.strip().upper()
        if any(
            tok == upper_officer
            or upper_officer.startswith(tok + "-")
            or upper_officer.startswith(tok + "_")
            for tok in _NON_HUMAN_TOKENS
        ):
            raise PermissionError(f"Automated or non-human actor '{self.officer_id}' cannot record a human decision")
        if not isinstance(self.decision, HumanDecisionType):
            raise ValueError("decision must be a valid HumanDecisionType")
        if not isinstance(self.decision_reason, str) or not self.decision_reason.strip():
            raise ValueError("decision_reason cannot be empty")
        if not isinstance(self.timestamp, str) or not self.timestamp.strip():
            raise ValueError("timestamp cannot be empty")
        if not isinstance(self.previous_workflow_status, str) or not self.previous_workflow_status.strip():
            raise ValueError("previous_workflow_status cannot be empty")
        if not isinstance(self.supporting_evidence, dict):
            raise ValueError("supporting_evidence must be a dictionary")
        if self.approved_payout is not None:
            if isinstance(self.approved_payout, bool) or not isinstance(self.approved_payout, (int, float)):
                raise ValueError("approved_payout must be numeric")
            if float(self.approved_payout) < 0:
                raise ValueError("approved_payout cannot be negative")
            if (
                self.decision in (HumanDecisionType.REJECT, HumanDecisionType.REQUEST_ADDITIONAL_DOCUMENTS)
                and float(self.approved_payout) > 0
            ):
                raise ValueError("Rejected or document-pending decisions cannot authorize positive payout")

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["decision"] = self.decision.value
        payload["supporting_evidence"] = copy.deepcopy(self.supporting_evidence)
        return payload


class HumanDecisionAuditLog:
    """Append-only audit log enforcing officer authorization and preserving history."""

    def __init__(
        self,
        authorized_officers: Iterable[str] | None = None,
        log_path: str | Path | None = None,
    ) -> None:
        self._authorized_officers: frozenset[str] = (
            frozenset(o.strip() for o in authorized_officers if o and o.strip())
            if authorized_officers is not None
            else DEFAULT_AUTHORIZED_OFFICERS
        )
        self._log_path: Path | None = Path(log_path) if log_path is not None else None
        self._records: list[dict[str, Any]] = []
        if self._log_path is not None and self._log_path.exists():
            for line in self._log_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    self._records.append(json.loads(line))

    @property
    def authorized_officers(self) -> frozenset[str]:
        return self._authorized_officers

    def is_authorized_officer(self, officer_id: str) -> bool:
        return isinstance(officer_id, str) and officer_id.strip() in self._authorized_officers

    def record_decision(self, decision: HumanDecision) -> dict[str, Any]:
        """Validate officer authorization and append decision without overwriting prior entries."""
        if not self.is_authorized_officer(decision.officer_id):
            raise PermissionError(
                f"Officer '{decision.officer_id}' is not authorized to issue claim decisions"
            )

        entry = {
            "sequence": len(self._records) + 1,
            "recorded_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            **decision.to_dict(),
        }
        self._records.append(copy.deepcopy(entry))

        if self._log_path is not None:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self._log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                handle = os.fdopen(fd, "a", encoding="utf-8")
            except Exception:
                os.close(fd)
                raise
            with handle:
                handle.write(json.dumps(entry) + "\n")
                handle.flush()
            os.chmod(self._log_path, 0o600)

        return copy.deepcopy(entry)

    def get_decisions(self, claim_id: str) -> list[dict[str, Any]]:
        """Return chronological append-only decision records for a claim."""
        return [copy.deepcopy(r) for r in self._records if r["claim_id"] == claim_id]

    def get_latest_decision(self, claim_id: str) -> dict[str, Any] | None:
        matches = self.get_decisions(claim_id)
        return matches[-1] if matches else None

    def get_all_records(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._records)

    def apply_decision(
        self,
        workflow_result: dict[str, Any],
        *,
        officer_id: str,
        decision: HumanDecisionType,
        decision_reason: str,
        supporting_evidence: dict[str, Any] | None = None,
        approved_payout: float | None = None,
        timestamp: str | None = None,
    ) -> dict[str, Any]:
        """Authorize and append a human decision onto a claim workflow result."""
        claim_id = str(workflow_result.get("claim_id") or "").strip()
        if not claim_id:
            raise ValueError("workflow_result must include a valid claim_id")

        if not self.is_authorized_officer(officer_id):
            raise PermissionError(
                f"Officer '{officer_id}' is not authorized to adjudicate claim {claim_id}"
            )

        previous_status = str(
            workflow_result.get("workflow_status")
            or workflow_result.get("outcome")
            or WORKFLOW_PENDING_HUMAN_DECISION
        )

        if decision in (HumanDecisionType.REJECT, HumanDecisionType.REQUEST_ADDITIONAL_DOCUMENTS):
            if approved_payout is not None and float(approved_payout) > 0:
                raise ValueError("Cannot authorize positive payout when rejecting or requesting documents")
            final_payout = 0.0
        else:
            if approved_payout is not None:
                final_payout = round(float(approved_payout), 2)
            else:
                final_payout = round(float(workflow_result.get("provisional_payout") or 0.0), 2)

        evidence = (
            copy.deepcopy(supporting_evidence)
            if supporting_evidence is not None
            else copy.deepcopy(workflow_result.get("supporting_evidence") or {})
        )

        ts = timestamp or dt.datetime.now(dt.timezone.utc).isoformat()
        record = HumanDecision(
            claim_id=claim_id,
            officer_id=officer_id.strip(),
            decision=decision,
            decision_reason=decision_reason,
            timestamp=ts,
            previous_workflow_status=previous_status,
            supporting_evidence=evidence,
            approved_payout=final_payout,
        )
        logged = self.record_decision(record)

        updated = copy.deepcopy(workflow_result)
        updated["workflow_status"] = decision.value
        updated["final_decision"] = decision.value
        updated["approved_payout"] = final_payout
        updated["human_decision"] = logged
        updated["audit_history"] = self.get_decisions(claim_id)
        return updated
