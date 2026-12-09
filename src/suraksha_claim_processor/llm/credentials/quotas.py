"""Shared quota-domain tracking across credentials sharing project or org limits."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

from suraksha_claim_processor.llm.credentials.errors import CredentialError, redact_text


@dataclass(frozen=True)
class QuotaDomainSnapshot:
    """Immutable status view for one shared provider quota domain."""

    quota_domain: str
    eligible: bool
    exhausted: bool
    cooldown_until: float | None
    exhaustion_count: int
    last_exhausted_at: float | None
    last_reason: str = ""


@dataclass
class _MutableQuotaState:
    quota_domain: str
    cooldown_until: float | None = None
    exhaustion_count: int = 0
    last_exhausted_at: float | None = None
    last_reason: str = ""


class QuotaDomainTracker:
    """Thread-safe cooldown tracker shared across all credentials in the same quota domain."""

    def __init__(
        self,
        *,
        clock: Callable[[], float] | None = None,
        default_cooldown_seconds: float = 300.0,
    ) -> None:
        self._lock = threading.Lock()
        self._clock: Callable[[], float] = clock or time.monotonic
        self._default_cooldown_seconds = float(default_cooldown_seconds)
        self._domains: dict[str, _MutableQuotaState] = {}

    @staticmethod
    def _validate_domain(quota_domain: str) -> str:
        if not isinstance(quota_domain, str) or not quota_domain.strip():
            raise CredentialError("quota_domain cannot be empty.")
        return quota_domain.strip()

    def _get_or_create_locked(self, quota_domain: str) -> _MutableQuotaState:
        domain = self._validate_domain(quota_domain)
        state = self._domains.get(domain)
        if state is None:
            state = _MutableQuotaState(quota_domain=domain)
            self._domains[domain] = state
        return state

    def _refresh_locked(self, state: _MutableQuotaState, now: float) -> None:
        if state.cooldown_until is not None and now >= state.cooldown_until:
            state.cooldown_until = None

    @staticmethod
    def _to_snapshot(state: _MutableQuotaState, now: float) -> QuotaDomainSnapshot:
        exhausted = state.cooldown_until is not None and now < state.cooldown_until
        return QuotaDomainSnapshot(
            quota_domain=state.quota_domain,
            eligible=not exhausted,
            exhausted=exhausted,
            cooldown_until=state.cooldown_until if exhausted else None,
            exhaustion_count=state.exhaustion_count,
            last_exhausted_at=state.last_exhausted_at,
            last_reason=state.last_reason,
        )

    def mark_exhausted(
        self,
        quota_domain: str,
        *,
        cooldown_seconds: float | None = None,
        reset_at: float | None = None,
        reason: str = "",
    ) -> QuotaDomainSnapshot:
        """Cool down an entire quota domain until explicit reset or cooldown deadline."""
        now = float(self._clock())
        safe_reason = redact_text(reason) if reason else ""
        if reset_at is not None:
            deadline = float(reset_at)
        else:
            duration = self._default_cooldown_seconds if cooldown_seconds is None else max(0.0, float(cooldown_seconds))
            deadline = now + duration

        with self._lock:
            state = self._get_or_create_locked(quota_domain)
            self._refresh_locked(state, now)
            state.exhaustion_count += 1
            state.last_exhausted_at = now
            state.last_reason = safe_reason
            if deadline > now:
                state.cooldown_until = max(state.cooldown_until or 0.0, deadline)
            return self._to_snapshot(state, now)

    def is_domain_eligible(self, quota_domain: str) -> bool:
        """Return True iff the shared quota domain has no active exhaustion cooldown."""
        domain = self._validate_domain(quota_domain)
        now = float(self._clock())
        with self._lock:
            state = self._domains.get(domain)
            if state is None:
                return True
            self._refresh_locked(state, now)
            return state.cooldown_until is None

    def reset_domain(self, quota_domain: str) -> QuotaDomainSnapshot:
        """Explicitly clear active exhaustion cooldown for a quota domain."""
        now = float(self._clock())
        with self._lock:
            state = self._get_or_create_locked(quota_domain)
            state.cooldown_until = None
            state.last_reason = ""
            return self._to_snapshot(state, now)

    def get_domain_status(self, quota_domain: str) -> QuotaDomainSnapshot:
        """Return an immutable snapshot for one quota domain."""
        now = float(self._clock())
        with self._lock:
            state = self._get_or_create_locked(quota_domain)
            self._refresh_locked(state, now)
            return self._to_snapshot(state, now)

    def list_domains(self) -> list[QuotaDomainSnapshot]:
        """List all observed quota domains ordered deterministically."""
        now = float(self._clock())
        with self._lock:
            snapshots = []
            for key in sorted(self._domains.keys()):
                state = self._domains[key]
                self._refresh_locked(state, now)
                snapshots.append(self._to_snapshot(state, now))
            return snapshots
