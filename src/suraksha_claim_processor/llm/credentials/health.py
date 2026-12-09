"""Per-credential runtime health tracking with cooldowns and quarantine isolation."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from suraksha_claim_processor.llm.credentials.errors import redact_text


class KeyHealthStatus(str, Enum):
    """Runtime availability state of an individual API credential."""

    HEALTHY = "healthy"
    COOLDOWN = "cooldown"
    QUARANTINED = "quarantined"
    DISABLED = "disabled"


class FailureCategory(str, Enum):
    """Classified failure modes governing cooldown vs quarantine vs non-blame behavior."""

    AUTH_ERROR = "auth_error"
    PERMISSION_ERROR = "permission_error"
    RATE_LIMIT = "rate_limit"
    QUOTA_EXHAUSTED = "quota_exhausted"
    TRANSIENT_SERVER_ERROR = "transient_server_error"
    NETWORK_TIMEOUT = "network_timeout"
    INVALID_MODEL = "invalid_model"
    REQUEST_ERROR = "request_error"


@dataclass(frozen=True)
class HealthPolicy:
    """Configurable cooldown durations and backoff bounds for key health transitions."""

    rate_limit_cooldown_seconds: float = 60.0
    transient_cooldown_seconds: float = 15.0
    max_cooldown_seconds: float = 300.0
    permission_quarantines: bool = True


@dataclass(frozen=True)
class CredentialHealthSnapshot:
    """Immutable view of one credential's runtime health metrics."""

    credential_id: str
    status: KeyHealthStatus
    consecutive_failures: int
    last_success_at: float | None
    last_failure_at: float | None
    last_error_category: FailureCategory | None
    cooldown_until: float | None
    in_flight_count: int
    success_count: int
    failure_count: int
    last_reason: str = ""


@dataclass
class _MutableHealthState:
    credential_id: str
    status: KeyHealthStatus = KeyHealthStatus.HEALTHY
    consecutive_failures: int = 0
    last_success_at: float | None = None
    last_failure_at: float | None = None
    last_error_category: FailureCategory | None = None
    cooldown_until: float | None = None
    in_flight_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    last_reason: str = ""


class KeyHealthTracker:
    """Thread-safe tracker managing credential health, bounded cooldowns, and quarantine."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        policy: HealthPolicy | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._clock: Callable[[], float] = clock or time.monotonic
        self._policy = policy or HealthPolicy()
        self._states: dict[str, _MutableHealthState] = {}

    def _get_or_create_locked(self, credential_id: str, *, enabled: bool = True) -> _MutableHealthState:
        state = self._states.get(credential_id)
        if state is None:
            state = _MutableHealthState(
                credential_id=credential_id,
                status=KeyHealthStatus.HEALTHY if enabled else KeyHealthStatus.DISABLED,
            )
            self._states[credential_id] = state
        return state

    def _refresh_locked(self, state: _MutableHealthState, now: float) -> None:
        if state.status == KeyHealthStatus.COOLDOWN and state.cooldown_until is not None:
            if now >= state.cooldown_until:
                state.status = KeyHealthStatus.HEALTHY
                state.cooldown_until = None

    @staticmethod
    def _to_snapshot(state: _MutableHealthState) -> CredentialHealthSnapshot:
        return CredentialHealthSnapshot(
            credential_id=state.credential_id,
            status=state.status,
            consecutive_failures=state.consecutive_failures,
            last_success_at=state.last_success_at,
            last_failure_at=state.last_failure_at,
            last_error_category=state.last_error_category,
            cooldown_until=state.cooldown_until,
            in_flight_count=state.in_flight_count,
            success_count=state.success_count,
            failure_count=state.failure_count,
            last_reason=state.last_reason,
        )

    def ensure_registered(self, credential_id: str, *, enabled: bool = True) -> CredentialHealthSnapshot:
        """Initialize health tracking for a credential if missing and sync enabled state."""
        return self.set_enabled(credential_id, enabled)

    def set_enabled(self, credential_id: str, enabled: bool) -> CredentialHealthSnapshot:
        """Synchronize whether a credential is administratively enabled or disabled."""
        now = float(self._clock())
        with self._lock:
            state = self._get_or_create_locked(credential_id, enabled=enabled)
            if not enabled:
                state.status = KeyHealthStatus.DISABLED
            else:
                if state.status == KeyHealthStatus.DISABLED:
                    if state.cooldown_until is not None and now < state.cooldown_until:
                        state.status = KeyHealthStatus.COOLDOWN
                    else:
                        state.status = KeyHealthStatus.HEALTHY
                        state.cooldown_until = None
                else:
                    self._refresh_locked(state, now)
            return self._to_snapshot(state)

    def record_success(self, credential_id: str) -> CredentialHealthSnapshot:
        """Record a successful call, clearing transient failures and expiring cooldowns."""
        now = float(self._clock())
        with self._lock:
            state = self._get_or_create_locked(credential_id, enabled=True)
            state.success_count += 1
            state.last_success_at = now
            state.consecutive_failures = 0
            state.last_error_category = None
            state.last_reason = ""
            if state.status == KeyHealthStatus.COOLDOWN:
                state.cooldown_until = None
                state.status = KeyHealthStatus.HEALTHY
            elif state.status == KeyHealthStatus.HEALTHY:
                state.cooldown_until = None
            return self._to_snapshot(state)

    def record_failure(
        self,
        credential_id: str,
        category: FailureCategory,
        *,
        retry_after_seconds: float | None = None,
        reason: str = "",
    ) -> CredentialHealthSnapshot:
        """Record a categorized failure without storing or exposing secret values."""
        now = float(self._clock())
        safe_reason = redact_text(reason) if reason else ""
        with self._lock:
            state = self._get_or_create_locked(credential_id, enabled=True)
            self._refresh_locked(state, now)
            state.last_failure_at = now
            state.last_error_category = category
            state.last_reason = safe_reason

            if category in (FailureCategory.REQUEST_ERROR, FailureCategory.INVALID_MODEL):
                # Do not blame or degrade a credential for request-level or model config errors.
                return self._to_snapshot(state)

            state.failure_count += 1
            state.consecutive_failures += 1

            if state.status == KeyHealthStatus.DISABLED:
                return self._to_snapshot(state)

            if category == FailureCategory.AUTH_ERROR:
                state.status = KeyHealthStatus.QUARANTINED
                state.cooldown_until = None
                return self._to_snapshot(state)

            if category == FailureCategory.PERMISSION_ERROR:
                if self._policy.permission_quarantines:
                    state.status = KeyHealthStatus.QUARANTINED
                    state.cooldown_until = None
                else:
                    duration = self._compute_cooldown(
                        base_seconds=self._policy.rate_limit_cooldown_seconds,
                        retry_after_seconds=retry_after_seconds,
                        consecutive_failures=state.consecutive_failures,
                    )
                    state.status = KeyHealthStatus.COOLDOWN
                    state.cooldown_until = max(state.cooldown_until or 0.0, now + duration)
                return self._to_snapshot(state)

            if category == FailureCategory.RATE_LIMIT:
                duration = self._compute_cooldown(
                    base_seconds=self._policy.rate_limit_cooldown_seconds,
                    retry_after_seconds=retry_after_seconds,
                    consecutive_failures=state.consecutive_failures,
                )
                state.status = KeyHealthStatus.COOLDOWN
                state.cooldown_until = max(state.cooldown_until or 0.0, now + duration)
                return self._to_snapshot(state)

            if category in (
                FailureCategory.TRANSIENT_SERVER_ERROR,
                FailureCategory.NETWORK_TIMEOUT,
                FailureCategory.QUOTA_EXHAUSTED,
            ):
                # Bounded cooldown only; temporary failures must never permanently quarantine a key.
                duration = self._compute_cooldown(
                    base_seconds=self._policy.transient_cooldown_seconds,
                    retry_after_seconds=retry_after_seconds,
                    consecutive_failures=state.consecutive_failures,
                )
                state.status = KeyHealthStatus.COOLDOWN
                state.cooldown_until = max(state.cooldown_until or 0.0, now + duration)
                return self._to_snapshot(state)

            return self._to_snapshot(state)

    def _compute_cooldown(
        self,
        *,
        base_seconds: float,
        retry_after_seconds: float | None,
        consecutive_failures: int,
    ) -> float:
        if retry_after_seconds is not None and retry_after_seconds > 0:
            return min(float(retry_after_seconds), self._policy.max_cooldown_seconds)
        exponent = max(0, min(consecutive_failures - 1, 4))
        return min(self._policy.max_cooldown_seconds, float(base_seconds) * (2**exponent))

    def clear_quarantine(self, credential_id: str, *, enabled: bool = True) -> CredentialHealthSnapshot:
        """Explicitly restore a quarantined credential after repair/revalidation."""
        with self._lock:
            state = self._get_or_create_locked(credential_id, enabled=enabled)
            state.consecutive_failures = 0
            state.cooldown_until = None
            state.last_error_category = None
            state.last_reason = ""
            state.status = KeyHealthStatus.HEALTHY if enabled else KeyHealthStatus.DISABLED
            return self._to_snapshot(state)

    def adjust_in_flight(self, credential_id: str, delta: int) -> CredentialHealthSnapshot:
        """Atomically increment or decrement active in-flight reservation counter."""
        now = float(self._clock())
        with self._lock:
            state = self._get_or_create_locked(credential_id, enabled=True)
            self._refresh_locked(state, now)
            state.in_flight_count = max(0, state.in_flight_count + int(delta))
            return self._to_snapshot(state)

    def is_eligible(self, credential_id: str, *, enabled: bool | None = None) -> bool:
        """Return whether a credential is currently eligible for selection."""
        now = float(self._clock())
        with self._lock:
            if enabled is False:
                if credential_id in self._states:
                    self._states[credential_id].status = KeyHealthStatus.DISABLED
                return False
            state = self._states.get(credential_id)
            if state is None:
                return True
            if enabled is True and state.status == KeyHealthStatus.DISABLED:
                if state.cooldown_until is not None and now < state.cooldown_until:
                    state.status = KeyHealthStatus.COOLDOWN
                else:
                    state.status = KeyHealthStatus.HEALTHY
                    state.cooldown_until = None
            self._refresh_locked(state, now)
            return state.status == KeyHealthStatus.HEALTHY

    def get_snapshot(self, credential_id: str) -> CredentialHealthSnapshot:
        """Return an immutable snapshot of the credential's current runtime health."""
        now = float(self._clock())
        with self._lock:
            state = self._get_or_create_locked(credential_id, enabled=True)
            self._refresh_locked(state, now)
            return self._to_snapshot(state)
