"""Thread-safe, lock-free-during-I/O credential reservation and in-flight tracking."""

from __future__ import annotations

import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator

from suraksha_claim_processor.llm.credentials.errors import (
    CredentialError,
    CredentialReservationError,
)
from suraksha_claim_processor.llm.credentials.health import KeyHealthStatus, KeyHealthTracker
from suraksha_claim_processor.llm.credentials.manager import APIKeyManager
from suraksha_claim_processor.llm.credentials.models import (
    CredentialMetadata,
    SecretValue,
    normalize_provider,
)
from suraksha_claim_processor.llm.credentials.quotas import QuotaDomainTracker


@dataclass(frozen=True)
class CredentialLease:
    """Non-secret snapshot identifying an active in-flight credential reservation."""

    reservation_id: str
    provider: str
    credential_id: str
    alias: str
    secret_reference: str
    quota_domain: str
    priority: int
    acquired_at: float


class ActiveReservation:
    """Context handle yielded for a single reserved credential without holding locks."""

    def __init__(
        self,
        lease: CredentialLease,
        *,
        key_manager: APIKeyManager,
        release_fn: Callable[[], None],
    ) -> None:
        self.lease = lease
        self._key_manager = key_manager
        self._release_fn = release_fn
        self._released = False

    @property
    def credential_id(self) -> str:
        return self.lease.credential_id

    @property
    def provider(self) -> str:
        return self.lease.provider

    @property
    def alias(self) -> str:
        return self.lease.alias

    @property
    def quota_domain(self) -> str:
        return self.lease.quota_domain

    @property
    def secret_reference(self) -> str:
        return self.lease.secret_reference

    @property
    def reservation_id(self) -> str:
        return self.lease.reservation_id

    @property
    def is_released(self) -> bool:
        return self._released

    def resolve_secret(self, *, caller: str = "runtime") -> SecretValue:
        """Resolve the secret value at runtime outside any reservation lock."""
        if self._released:
            raise CredentialReservationError("Cannot resolve secret from an already released reservation.")
        return self._key_manager.resolve_secret(self.lease.credential_id, caller=caller)

    def release(self) -> None:
        """Release the reservation idempotently."""
        if not self._released:
            self._released = True
            self._release_fn()

    def __repr__(self) -> str:
        return (
            "ActiveReservation("
            f"reservation_id={self.lease.reservation_id!r}, "
            f"provider={self.lease.provider!r}, "
            f"alias={self.lease.alias!r}, "
            f"released={self._released!r})"
        )


class CredentialReservationManager:
    """Atomically reserves eligible credentials and releases slots safely in ``finally``."""

    def __init__(
        self,
        key_manager: APIKeyManager,
        health_tracker: KeyHealthTracker,
        quota_tracker: QuotaDomainTracker,
        *,
        max_in_flight_per_credential: int = 1,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if isinstance(max_in_flight_per_credential, bool) or max_in_flight_per_credential < 1:
            raise CredentialError("max_in_flight_per_credential must be >= 1.")
        self._lock = threading.Lock()
        self._key_manager = key_manager
        self._health_tracker = health_tracker
        self._quota_tracker = quota_tracker
        self._max_in_flight = int(max_in_flight_per_credential)
        self._clock: Callable[[], float] = clock or time.monotonic
        self._in_flight: dict[str, int] = {}
        self._active_leases: dict[str, CredentialLease] = {}

    def _release_lease(self, lease: CredentialLease) -> None:
        with self._lock:
            removed = self._active_leases.pop(lease.reservation_id, None)
            if removed is None:
                return
            current = self._in_flight.get(lease.credential_id, 0)
            if current <= 1:
                self._in_flight.pop(lease.credential_id, None)
            else:
                self._in_flight[lease.credential_id] = current - 1
            self._health_tracker.adjust_in_flight(lease.credential_id, -1)

    @contextmanager
    def reserve(
        self,
        provider: str,
        *,
        max_in_flight_per_credential: int | None = None,
        allowed_credential_ids: Iterable[str] | None = None,
        exclude_credential_ids: Iterable[str] | None = None,
    ) -> Iterator[ActiveReservation]:
        """Atomically select & reserve one eligible credential, releasing lock before yielding."""
        norm_provider = normalize_provider(provider)
        limit = self._max_in_flight if max_in_flight_per_credential is None else int(max_in_flight_per_credential)
        if limit < 1:
            raise CredentialError("max_in_flight_per_credential must be >= 1.")
        allowed_set = set(allowed_credential_ids) if allowed_credential_ids is not None else None
        excluded_set = set(exclude_credential_ids) if exclude_credential_ids is not None else set()

        lease: CredentialLease | None = None
        with self._lock:
            candidates = [
                meta
                for meta in self._key_manager.list_credentials(norm_provider, include_disabled=True)
                if (allowed_set is None or meta.credential_id in allowed_set)
                and meta.credential_id not in excluded_set
            ]
            eligible: list[tuple[tuple[int, int, int, str, str], CredentialMetadata]] = []
            counts = {"disabled": 0, "quarantined": 0, "cooldown": 0, "quota_blocked": 0, "busy": 0}

            for meta in candidates:
                self._health_tracker.set_enabled(meta.credential_id, meta.enabled)
                if not meta.enabled:
                    counts["disabled"] += 1
                    continue
                if not self._health_tracker.is_eligible(meta.credential_id, enabled=True):
                    snap = self._health_tracker.get_snapshot(meta.credential_id)
                    if snap.status == KeyHealthStatus.QUARANTINED:
                        counts["quarantined"] += 1
                    else:
                        counts["cooldown"] += 1
                    continue
                if not self._quota_tracker.is_domain_eligible(meta.quota_domain):
                    counts["quota_blocked"] += 1
                    continue
                in_flight = self._in_flight.get(meta.credential_id, 0)
                if in_flight >= limit:
                    counts["busy"] += 1
                    continue

                snap = self._health_tracker.get_snapshot(meta.credential_id)
                sort_key = (meta.priority, in_flight, snap.consecutive_failures, meta.alias, meta.credential_id)
                eligible.append((sort_key, meta))

            if not eligible:
                raise CredentialReservationError(
                    f"No eligible credentials available for provider {norm_provider!r} "
                    f"(total={len(candidates)}, disabled={counts['disabled']}, "
                    f"quarantined={counts['quarantined']}, cooldown={counts['cooldown']}, "
                    f"quota_blocked={counts['quota_blocked']}, busy={counts['busy']})."
                )

            eligible.sort(key=lambda item: item[0])
            selected = eligible[0][1]
            lease = CredentialLease(
                reservation_id=f"res-{uuid.uuid4().hex[:12]}",
                provider=selected.provider,
                credential_id=selected.credential_id,
                alias=selected.alias,
                secret_reference=selected.secret_reference,
                quota_domain=selected.quota_domain,
                priority=selected.priority,
                acquired_at=float(self._clock()),
            )
            self._active_leases[lease.reservation_id] = lease
            self._in_flight[selected.credential_id] = self._in_flight.get(selected.credential_id, 0) + 1
            self._health_tracker.adjust_in_flight(selected.credential_id, +1)

        handle = ActiveReservation(
            lease,
            key_manager=self._key_manager,
            release_fn=lambda: self._release_lease(lease),
        )
        try:
            yield handle
        finally:
            handle.release()

    def get_in_flight_count(self, credential_id: str) -> int:
        with self._lock:
            return self._in_flight.get(credential_id, 0)

    def active_reservation_count(self) -> int:
        with self._lock:
            return len(self._active_leases)

    def lock_is_free(self) -> bool:
        """Non-blocking probe confirming no internal reservation lock is currently held."""
        acquired = self._lock.acquire(blocking=False)
        if acquired:
            self._lock.release()
        return acquired
