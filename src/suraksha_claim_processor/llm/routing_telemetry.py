"""Non-sensitive structured routing and fallback audit events."""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from suraksha_claim_processor.llm.credentials.errors import CredentialError, redact_text
from suraksha_claim_processor.llm.credentials.models import FORBIDDEN_METADATA_KEYS

FORBIDDEN_ROUTING_LOG_KEYS: frozenset[str] = FORBIDDEN_METADATA_KEYS | frozenset(
    {
        "system_prompt",
        "user_prompt",
        "prompt",
        "authorization",
        "headers",
        "patient_id",
        "patient_name",
        "policy_details",
        "claim_data",
        "extracted_text",
        "raw_response",
    }
)


def _assert_safe_audit_payload(payload: Any) -> None:
    if isinstance(payload, Mapping):
        for k, v in payload.items():
            if str(k).strip().lower() in FORBIDDEN_ROUTING_LOG_KEYS:
                raise CredentialError(f"Forbidden key {k!r} cannot be written to routing audit logs.")
            _assert_safe_audit_payload(v)
    elif isinstance(payload, list):
        for item in payload:
            _assert_safe_audit_payload(item)


@dataclass(frozen=True)
class RoutingAuditEvent:
    """Non-sensitive per-attempt / summary audit event emitted by RoutedLLMClient."""

    request_id: str
    timestamp_utc: str
    claim_id: str
    agent_name: str
    selected_provider: str | None
    model: str | None
    credential_id: str | None
    attempt_number: int
    error_category: str | None
    fallback_reason: str | None
    quota_domain: str | None
    duration_ms: float
    final_provider: str | None
    success: bool
    privacy_decision: bool
    privacy_authorized_by: str | None
    privacy_reason: str
    privacy_data_classification: str | None = None
    local_only_enforced: bool | None = None
    outcome_certainty: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RoutingTelemetryRecorder:
    """Thread-safe recorder keeping routing audit events separate from model outputs/prompts."""

    def __init__(self, *, audit_log_path: str | Path | None = None) -> None:
        self._lock = threading.Lock()
        self._audit_log_path = Path(audit_log_path) if audit_log_path is not None else None
        self._events: list[dict[str, Any]] = []

    def record(
        self,
        *,
        request_id: str,
        claim_id: str,
        agent_name: str,
        selected_provider: str | None,
        model: str | None,
        credential_id: str | None,
        attempt_number: int,
        error_category: str | None,
        fallback_reason: str | None,
        quota_domain: str | None,
        duration_ms: float,
        final_provider: str | None,
        success: bool,
        privacy_decision: bool,
        privacy_authorized_by: str | None,
        privacy_reason: str,
        privacy_data_classification: str | None = None,
        local_only_enforced: bool | None = None,
        outcome_certainty: str | None = None,
        extra_secrets: Iterable[str] = (),
    ) -> dict[str, Any]:
        event = RoutingAuditEvent(
            request_id=request_id,
            timestamp_utc=dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
            claim_id=claim_id,
            agent_name=agent_name,
            selected_provider=selected_provider,
            model=model,
            credential_id=credential_id,
            attempt_number=int(attempt_number),
            error_category=error_category,
            fallback_reason=redact_text(fallback_reason, extra_secrets) if fallback_reason else None,
            quota_domain=quota_domain,
            duration_ms=round(float(duration_ms), 2),
            final_provider=final_provider,
            success=bool(success),
            privacy_decision=bool(privacy_decision),
            privacy_authorized_by=privacy_authorized_by,
            privacy_reason=privacy_reason,
            privacy_data_classification=privacy_data_classification,
            local_only_enforced=local_only_enforced,
            outcome_certainty=outcome_certainty,
        ).to_dict()
        _assert_safe_audit_payload(event)

        with self._lock:
            self._events.append(copy.deepcopy(event))
            if self._audit_log_path is not None:
                self._audit_log_path.parent.mkdir(parents=True, exist_ok=True)
                line = json.dumps(event, sort_keys=True) + "\n"
                fd = os.open(self._audit_log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                try:
                    handle = os.fdopen(fd, "a", encoding="utf-8")
                except Exception:
                    os.close(fd)
                    raise
                with handle:
                    handle.write(line)
                    handle.flush()
                os.chmod(self._audit_log_path, 0o600)
        return event

    def get_events(self) -> list[dict[str, Any]]:
        """Return deep copies of non-sensitive routing audit events."""
        with self._lock:
            return copy.deepcopy(self._events)
