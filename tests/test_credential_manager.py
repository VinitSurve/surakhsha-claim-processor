"""Offline tests for native multi-provider credential, health, quota, and reservation modules."""

from __future__ import annotations

import json
import stat
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any

from suraksha_claim_processor.llm import StructuredJsonClient
from suraksha_claim_processor.llm.credentials import (
    REDACTED_TOKEN,
    APIKeyManager,
    CompositeSecretStore,
    CredentialDisabledError,
    CredentialError,
    CredentialMetadata,
    CredentialNotFoundError,
    CredentialReservationError,
    CredentialReservationManager,
    DuplicateAliasError,
    EnvironmentSecretStore,
    FailureCategory,
    HealthPolicy,
    InMemorySecretStore,
    InvalidAliasError,
    InvalidProviderError,
    KeyHealthStatus,
    KeyHealthTracker,
    MacOSKeychainSecretStore,
    QuotaDomainTracker,
    SecretResolutionError,
    SecretStoreError,
    SecretValue,
    redact_text,
)
from suraksha_claim_processor.llm.providers import OllamaJsonAdapter
from suraksha_claim_processor.llm_client import OllamaConfig


class _FakeClock:
    """Deterministic manual monotonic clock for cooldown and expiry tests."""

    def __init__(self, initial: float = 1000.0) -> None:
        self._now = float(initial)
        self._lock = threading.Lock()

    def __call__(self) -> float:
        with self._lock:
            return self._now

    def advance(self, seconds: float) -> float:
        with self._lock:
            self._now += float(seconds)
            return self._now


class _SimulatedCancellation(BaseException):
    """Simulates task cancellation inheriting from BaseException."""


class TestNativeCredentialSubsystem(unittest.TestCase):
    """Verify Milestone 2 credential CRUD, Keychain mocking, security, health, quota, and concurrency."""

    def _build_env_and_mem_manager(
        self,
        *,
        env_map: dict[str, str] | None = None,
        metadata_path: Path | None = None,
        audit_log_path: Path | None = None,
    ) -> tuple[APIKeyManager, InMemorySecretStore, dict[str, str]]:
        fake_env = env_map if env_map is not None else {}
        mem_store = InMemorySecretStore()
        env_store = EnvironmentSecretStore(environ=fake_env, allow_mutation=True)
        composite = CompositeSecretStore({"memory": mem_store, "env": env_store})
        manager = APIKeyManager(
            secret_store=composite,
            metadata_path=metadata_path,
            audit_log_path=audit_log_path,
        )
        return manager, mem_store, fake_env

    # ------------------------------------------------------------------
    # Credential management (Requirements 1-10)
    # ------------------------------------------------------------------

    def test_register_multiple_gemini_and_groq_and_provider_scoped_aliases(self) -> None:
        manager, _, _ = self._build_env_and_mem_manager()

        g1 = manager.register_credential(
            provider="gemini",
            alias="gemini-primary",
            secret_reference="memory://gemini-1",
            quota_domain="gcp-project:proj-1",
            priority=10,
            secret_value="dummy-gemini-val-001",
        )
        g2 = manager.register_credential(
            provider="gemini",
            alias="gemini-secondary",
            secret_reference="memory://gemini-2",
            quota_domain="gcp-project:proj-1",
            priority=20,
            secret_value="dummy-gemini-val-002",
        )
        # Same alias allowed on a different provider (Requirement 4)
        q1 = manager.register_credential(
            provider="groq",
            alias="shared-alias",
            secret_reference="memory://groq-1",
            quota_domain="groq-org:org-1",
            secret_value="dummy-groq-val-001",
        )
        g_shared = manager.register_credential(
            provider="gemini",
            alias="shared-alias",
            secret_reference="memory://gemini-3",
            quota_domain="gcp-project:proj-2",
            secret_value="dummy-gemini-val-003",
        )
        q2 = manager.register_credential(
            provider="groq",
            alias="groq-backup",
            secret_reference="memory://groq-2",
            quota_domain="groq-org:org-2",
            secret_value="dummy-groq-val-002",
        )

        self.assertEqual(len(manager.list_credentials("gemini")), 3)
        self.assertEqual(len(manager.list_credentials("groq")), 2)
        self.assertEqual(len(manager.list_credentials()), 5)
        self.assertEqual({m.alias for m in manager.list_credentials("groq")}, {"shared-alias", "groq-backup"})
        self.assertNotEqual(q1.credential_id, g_shared.credential_id)
        self.assertEqual(g1.provider, "gemini")
        self.assertEqual(g2.quota_domain, "gcp-project:proj-1")
        self.assertEqual(q2.quota_domain, "groq-org:org-2")

        # Duplicate alias within the same provider is rejected (Requirement 3)
        with self.assertRaises(DuplicateAliasError):
            manager.register_credential(
                provider="gemini",
                alias="gemini-primary",
                secret_reference="memory://gemini-dup",
            )

    def test_reject_blank_aliases_and_invalid_providers(self) -> None:
        manager, _, _ = self._build_env_and_mem_manager()

        for bad_provider in ("", "   ", "ollama", "OLLAMA", "openai", "gemini "):
            with self.assertRaises(InvalidProviderError, msg=f"provider={bad_provider!r}"):
                manager.register_credential(
                    provider=bad_provider,
                    alias="valid-alias",
                    secret_reference="memory://test-1",
                )

        for bad_alias in ("", "   ", "\t\n", " leading", "bad alias", "AIzaFakeSecretAlias12345"):
            with self.assertRaises(InvalidAliasError, msg=f"alias={bad_alias!r}"):
                manager.register_credential(
                    provider="gemini",
                    alias=bad_alias,
                    secret_reference="memory://test-2",
                )

        # Reject raw key passed instead of secret_reference
        with self.assertRaises(CredentialError):
            manager.register_credential(
                provider="groq",
                alias="groq-bad-ref",
                secret_reference="gsk_" + "FakeRawSecretValue12345",
            )

    def test_enable_disable_resolve_env_secrets_and_delete(self) -> None:
        fake_env = {"SURAKSHA_TEST_GEMINI_ENV": "dummy-env-secret-alpha"}
        manager, _, _ = self._build_env_and_mem_manager(env_map=fake_env)

        meta = manager.register_credential(
            provider="gemini",
            alias="gemini-env",
            secret_reference="env://SURAKSHA_TEST_GEMINI_ENV",
            quota_domain="gcp-project:ci",
        )
        # Environment-backed secret resolves properly when enabled (Requirement 7)
        resolved = manager.resolve_secret(meta.credential_id, caller="unit_test")
        self.assertIsInstance(resolved, SecretValue)
        self.assertEqual(resolved.get_secret_value(), "dummy-env-secret-alpha")

        # Disable blocks runtime resolution (Requirement 6)
        disabled_meta = manager.disable_credential(provider="gemini", alias="gemini-env")
        self.assertFalse(disabled_meta.enabled)
        with self.assertRaises(CredentialDisabledError):
            manager.resolve_secret(provider="gemini", alias="gemini-env")

        # Re-enable restores resolution
        enabled_meta = manager.enable_credential(meta.credential_id)
        self.assertTrue(enabled_meta.enabled)
        self.assertEqual(manager.resolve_secret(meta.credential_id).get_secret_value(), "dummy-env-secret-alpha")

        # Deletion removes metadata and backing secret cleanly (Requirement 9)
        deleted = manager.delete_credential(meta.credential_id, delete_secret=True)
        self.assertTrue(deleted)
        self.assertNotIn("SURAKSHA_TEST_GEMINI_ENV", fake_env)
        with self.assertRaises(CredentialNotFoundError):
            manager.get_credential_metadata(meta.credential_id)
        with self.assertRaises(CredentialNotFoundError):
            manager.resolve_secret(meta.credential_id)

    def test_reservation_blocks_unhealthy_and_breaks_ties_deterministically(self) -> None:
        clock = _FakeClock(400.0)
        manager, _, _ = self._build_env_and_mem_manager()
        health = KeyHealthTracker(clock=clock, policy=HealthPolicy(rate_limit_cooldown_seconds=30.0))
        quotas = QuotaDomainTracker(clock=clock)
        reservations = CredentialReservationManager(manager, health, quotas, clock=clock)

        k_dis = manager.register_credential(
            provider="gemini", alias="alpha-disabled", secret_reference="memory://d", enabled=False, priority=1
        )
        k_quar = manager.register_credential(
            provider="gemini", alias="beta-quarantined", secret_reference="memory://q", priority=2
        )
        k_cool = manager.register_credential(
            provider="gemini", alias="gamma-cooldown", secret_reference="memory://c", priority=3
        )
        k_tie_z = manager.register_credential(
            provider="gemini", alias="zeta-equal", secret_reference="memory://z", priority=50
        )
        k_tie_b = manager.register_credential(
            provider="gemini", alias="bravo-equal", secret_reference="memory://b", priority=50
        )

        health.record_failure(k_quar.credential_id, FailureCategory.AUTH_ERROR)
        health.record_failure(k_cool.credential_id, FailureCategory.RATE_LIMIT, retry_after_seconds=30.0)

        # Disabled, quarantined, and cooling-down keys are skipped even though their priorities (1, 2, 3) are highest
        # Among equal-priority eligible keys (priority=50), lexical alias ('bravo-equal' < 'zeta-equal') breaks ties
        with reservations.reserve("gemini") as res:
            self.assertEqual(res.credential_id, k_tie_b.credential_id)
            self.assertEqual(res.alias, "bravo-equal")

        manager.disable_credential(k_tie_b.credential_id)
        manager.disable_credential(k_tie_z.credential_id)
        with self.assertRaises(CredentialReservationError) as err_ctx:
            with reservations.reserve("gemini"):
                pass
        self.assertIn("disabled=3", str(err_ctx.exception))
        self.assertIn("quarantined=1", str(err_ctx.exception))
        self.assertIn("cooldown=1", str(err_ctx.exception))
        self.assertNotIn(k_dis.secret_reference, str(err_ctx.exception))

    def test_listing_audit_and_persistence_redaction_and_file_permissions(self) -> None:
        synthetic_gemini = "AIza" + "FakeUnitTestSecretAlpha12345"
        synthetic_groq = "gsk_" + "FakeUnitTestSecretBeta67890"

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            meta_file = tmp / "credentials_meta.json"
            audit_file = tmp / "credentials_audit.jsonl"
            manager, _, _ = self._build_env_and_mem_manager(
                metadata_path=meta_file,
                audit_log_path=audit_file,
            )

            m_gem = manager.register_credential(
                provider="gemini",
                alias="gemini-primary",
                secret_reference="memory://gem-sec-1",
                quota_domain="gcp-project:test-p1",
                secret_value=synthetic_gemini,
            )
            m_grq = manager.register_credential(
                provider="groq",
                alias="groq-primary",
                secret_reference="memory://grq-sec-1",
                quota_domain="groq-org:test-o1",
                secret_value=synthetic_groq,
            )
            secret_box = manager.resolve_secret(m_gem.credential_id, caller="security_audit_test")

            # Requirement 8 & 10: listing, metadata, repr, str, f-string, errors, audit logs redact secrets
            listed = manager.list_credentials()
            serialized_list = json.dumps([item.to_dict() for item in listed])
            self.assertNotIn(synthetic_gemini, serialized_list)
            self.assertNotIn(synthetic_groq, serialized_list)
            self.assertNotIn(synthetic_gemini, repr(listed))
            self.assertNotIn(synthetic_gemini, repr(secret_box))
            self.assertEqual(str(secret_box), REDACTED_TOKEN)
            self.assertEqual(f"{secret_box}", REDACTED_TOKEN)

            manager_repr = repr(manager)
            self.assertNotIn(synthetic_gemini, manager_repr)
            self.assertNotIn(synthetic_groq, manager_repr)

            # Exception scrubbing test
            err = CredentialError(
                f"Failed call with key {synthetic_gemini} and Authorization: Bearer {synthetic_groq}",
                extra_secrets=(synthetic_gemini, synthetic_groq),
            )
            self.assertNotIn(synthetic_gemini, str(err))
            self.assertNotIn(synthetic_groq, repr(err))
            self.assertEqual(redact_text(f"token={synthetic_groq}"), "token=" + REDACTED_TOKEN)

            # File contents & POSIX 0o600 permissions test
            self.assertEqual(stat.S_IMODE(meta_file.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(audit_file.stat().st_mode), 0o600)
            meta_text = meta_file.read_text(encoding="utf-8")
            audit_text = audit_file.read_text(encoding="utf-8")
            self.assertNotIn(synthetic_gemini, meta_text)
            self.assertNotIn(synthetic_groq, meta_text)
            self.assertNotIn(synthetic_gemini, audit_text)
            self.assertNotIn(synthetic_groq, audit_text)

            # Reloading metadata preserves non-secret fields without secret keys
            reloaded, _, _ = self._build_env_and_mem_manager(metadata_path=meta_file)
            self.assertEqual(reloaded.get_credential_metadata(m_grq.credential_id), m_grq)

            # Attempting to parse metadata JSON containing forbidden secret fields is rejected
            bad_payload = m_gem.to_dict()
            bad_payload["api_key"] = synthetic_gemini
            with self.assertRaises(CredentialError) as ctx:
                CredentialMetadata.from_dict(bad_payload)
            self.assertNotIn(synthetic_gemini, str(ctx.exception))

    def test_macos_keychain_store_mocks_os_boundary_without_argv_or_log_leaks(self) -> None:
        recorded_calls: list[dict[str, Any]] = []
        vault: dict[tuple[str, str], str] = {}
        fake_secret = "AIza" + "MockKeychainSecretOnly0001"

        def fake_runner(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
            recorded_calls.append({"cmd": list(cmd), "kwargs": dict(kwargs)})
            if cmd[:3] == ["/usr/bin/security", "-q", "-i"]:
                stdin_cmd = kwargs.get("input", "").strip()
                parts = stdin_cmd.split()
                self.assertEqual(parts[0], "add-generic-password")
                account = parts[parts.index("-a") + 1]
                service = parts[parts.index("-s") + 1]
                hex_val = parts[parts.index("-X") + 1]
                vault[(service, account)] = bytes.fromhex(hex_val).decode("utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            if cmd[:2] == ["/usr/bin/security", "find-generic-password"]:
                account = cmd[cmd.index("-a") + 1]
                service = cmd[cmd.index("-s") + 1]
                if (service, account) not in vault:
                    return subprocess.CompletedProcess(cmd, 44, stdout="", stderr="SecKeychainSearchCopyNext: item not found")
                return subprocess.CompletedProcess(cmd, 0, stdout=vault[(service, account)] + "\n", stderr="")
            if cmd[:2] == ["/usr/bin/security", "delete-generic-password"]:
                account = cmd[cmd.index("-a") + 1]
                service = cmd[cmd.index("-s") + 1]
                if (service, account) not in vault:
                    return subprocess.CompletedProcess(cmd, 44, stdout="", stderr="item not found")
                vault.pop((service, account), None)
                return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
            raise AssertionError(f"Unexpected security command invocation: {cmd}")

        store = MacOSKeychainSecretStore(runner=fake_runner)
        ref = "keychain://suraksha.llm.gemini/gemini-primary"

        store.set_secret(ref, fake_secret)
        # Ensure neither raw nor hex secret ever appeared in process argv and shell=False was enforced
        add_call = recorded_calls[0]
        self.assertFalse(add_call["kwargs"]["shell"])
        self.assertEqual(add_call["cmd"], ["/usr/bin/security", "-q", "-i"])
        self.assertNotIn(fake_secret, " ".join(add_call["cmd"]))
        self.assertNotIn(fake_secret.encode("utf-8").hex(), " ".join(add_call["cmd"]))

        resolved = store.get_secret(ref)
        self.assertEqual(resolved, fake_secret)
        self.assertTrue(store.delete_secret(ref))
        self.assertFalse(store.delete_secret(ref))
        with self.assertRaises(SecretResolutionError):
            store.get_secret(ref)

        # Simulated failure must never leak stdout/stderr that could contain a secret
        leaking_store = MacOSKeychainSecretStore(
            runner=lambda cmd, **kw: subprocess.CompletedProcess(
                cmd, 51, stdout=fake_secret, stderr=f"stderr leaked {fake_secret}"
            )
        )
        with self.assertRaises(SecretStoreError) as err_ctx:
            leaking_store.get_secret(ref)
        self.assertNotIn(fake_secret, str(err_ctx.exception))

        # Reject unsafe locator / option injection
        with self.assertRaises(SecretStoreError):
            store.get_secret("keychain://suraksha.llm/-badflag")

    # ------------------------------------------------------------------
    # Health tracking (Requirements 11-16)
    # ------------------------------------------------------------------

    def test_health_transitions_quarantine_cooldown_expiry_and_recovery(self) -> None:
        clock = _FakeClock(1000.0)
        tracker = KeyHealthTracker(
            clock=clock,
            policy=HealthPolicy(
                rate_limit_cooldown_seconds=60.0,
                transient_cooldown_seconds=10.0,
                max_cooldown_seconds=45.0,
            ),
        )

        # 11. Auth failure quarantines permanently until explicit clear_quarantine
        snap_auth = tracker.record_failure("k-auth", FailureCategory.AUTH_ERROR, reason="401 unauthorized")
        self.assertEqual(snap_auth.status, KeyHealthStatus.QUARANTINED)
        self.assertFalse(tracker.is_eligible("k-auth"))
        clock.advance(86400.0)
        self.assertFalse(tracker.is_eligible("k-auth"))
        tracker.clear_quarantine("k-auth")
        self.assertTrue(tracker.is_eligible("k-auth"))

        # 12 & 16. Rate limit applies cooldown and expires cleanly with clock
        snap_rl = tracker.record_failure("k-rl", FailureCategory.RATE_LIMIT, retry_after_seconds=30.0)
        self.assertEqual(snap_rl.status, KeyHealthStatus.COOLDOWN)
        self.assertFalse(tracker.is_eligible("k-rl"))
        clock.advance(29.0)
        self.assertFalse(tracker.is_eligible("k-rl"))
        clock.advance(2.0)
        self.assertTrue(tracker.is_eligible("k-rl"))
        self.assertEqual(tracker.get_snapshot("k-rl").status, KeyHealthStatus.HEALTHY)

        # 13. Repeated transient network/server errors apply bounded cooldown and never quarantine
        for attempt in range(8):
            cat = FailureCategory.NETWORK_TIMEOUT if attempt % 2 == 0 else FailureCategory.TRANSIENT_SERVER_ERROR
            snap_tmp = tracker.record_failure("k-net", cat, reason="timeout")
            self.assertEqual(snap_tmp.status, KeyHealthStatus.COOLDOWN)
            self.assertNotEqual(snap_tmp.status, KeyHealthStatus.QUARANTINED)
            self.assertLessEqual(snap_tmp.cooldown_until - clock(), 45.0)

        # 14. Success clears transient failures & restores health
        snap_ok = tracker.record_success("k-net")
        self.assertEqual(snap_ok.status, KeyHealthStatus.HEALTHY)
        self.assertEqual(snap_ok.consecutive_failures, 0)
        self.assertIsNone(snap_ok.cooldown_until)
        self.assertTrue(tracker.is_eligible("k-net"))

        # Request/schema errors never degrade credential health
        snap_req = tracker.record_failure("k-net", FailureCategory.REQUEST_ERROR, reason="bad schema")
        self.assertEqual(snap_req.status, KeyHealthStatus.HEALTHY)
        self.assertEqual(snap_req.consecutive_failures, 0)

        # 15. Disabled credentials stay ineligible regardless of health recovery attempts
        tracker.set_enabled("k-dis", False)
        self.assertFalse(tracker.is_eligible("k-dis"))
        tracker.record_success("k-dis")
        self.assertFalse(tracker.is_eligible("k-dis"))
        self.assertEqual(tracker.get_snapshot("k-dis").status, KeyHealthStatus.DISABLED)

    # ------------------------------------------------------------------
    # Quota-domain tracking (Requirements 17-20)
    # ------------------------------------------------------------------

    def test_quota_domain_sharing_isolation_reset_and_key_cooldown_interaction(self) -> None:
        clock = _FakeClock(500.0)
        manager, _, _ = self._build_env_and_mem_manager()
        health = KeyHealthTracker(clock=clock, policy=HealthPolicy(rate_limit_cooldown_seconds=40.0))
        quotas = QuotaDomainTracker(clock=clock, default_cooldown_seconds=120.0)
        reservations = CredentialReservationManager(manager, health, quotas, clock=clock)

        k_a1 = manager.register_credential(
            provider="gemini",
            alias="gem-a1",
            secret_reference="memory://gem-a1",
            quota_domain="gcp-project:project-A",
            priority=10,
            secret_value="dummy-a1",
        )
        k_a2 = manager.register_credential(
            provider="gemini",
            alias="gem-a2",
            secret_reference="memory://gem-a2",
            quota_domain="gcp-project:project-A",
            priority=20,
            secret_value="dummy-a2",
        )
        k_b1 = manager.register_credential(
            provider="gemini",
            alias="gem-b1",
            secret_reference="memory://gem-b1",
            quota_domain="gcp-project:project-B",
            priority=30,
            secret_value="dummy-b1",
        )
        # Separate unnamed keys default conservatively to one shared provider domain
        k_groq_1 = manager.register_credential(
            provider="groq", alias="groq-u1", secret_reference="memory://groq-u1", priority=10
        )
        k_groq_2 = manager.register_credential(
            provider="groq", alias="groq-u2", secret_reference="memory://groq-u2", priority=20
        )
        self.assertEqual(k_groq_1.quota_domain, k_groq_2.quota_domain)

        # 17 & 18. Exhausting project-A blocks both gem-a1 and gem-a2, leaving project-B eligible
        quotas.mark_exhausted("gcp-project:project-A", cooldown_seconds=120.0, reason="quota exceeded")
        self.assertFalse(quotas.is_domain_eligible("gcp-project:project-A"))
        self.assertTrue(quotas.is_domain_eligible("gcp-project:project-B"))

        with reservations.reserve("gemini") as res:
            self.assertEqual(res.credential_id, k_b1.credential_id)

        # 20. Apply per-key cooldown to gem-a1 while project-A expires/resets; gem-a2 becomes eligible, gem-a1 waits
        health.record_failure(k_a1.credential_id, FailureCategory.RATE_LIMIT, retry_after_seconds=40.0)
        quotas.reset_domain("gcp-project:project-A")
        self.assertTrue(quotas.is_domain_eligible("gcp-project:project-A"))
        with reservations.reserve("gemini") as res:
            self.assertEqual(res.credential_id, k_a2.credential_id)

        # 19. Advancing past gem-a1's own per-key cooldown restores gem-a1 as highest priority
        clock.advance(45.0)
        with reservations.reserve("gemini") as res:
            self.assertEqual(res.credential_id, k_a1.credential_id)

        # Default-shared groq keys both block together when default domain is exhausted
        quotas.mark_exhausted(k_groq_1.quota_domain, cooldown_seconds=60.0)
        with self.assertRaises(CredentialReservationError):
            with reservations.reserve("groq"):
                pass
        clock.advance(61.0)
        with reservations.reserve("groq") as res:
            self.assertEqual(res.credential_id, k_groq_1.credential_id)

    # ------------------------------------------------------------------
    # Concurrency & reservation guarantees (Requirements 21-25)
    # ------------------------------------------------------------------

    def test_concurrent_exclusive_reservations_and_lock_free_external_work(self) -> None:
        clock = _FakeClock(100.0)
        manager, _, _ = self._build_env_and_mem_manager()
        health = KeyHealthTracker(clock=clock)
        quotas = QuotaDomainTracker(clock=clock)
        reservations = CredentialReservationManager(
            manager, health, quotas, max_in_flight_per_credential=1, clock=clock
        )

        k1 = manager.register_credential(
            provider="gemini",
            alias="gem-only",
            secret_reference="memory://gem-only",
            quota_domain="gcp-project:solo",
            priority=10,
            secret_value="dummy-solo-secret",
        )

        # 21a & 24. Holder holds exclusive reservation while checking internal lock is NOT held;
        # second concurrent thread fails atomically instead of double-reserving k1.
        entered = threading.Event()
        release_holder = threading.Event()
        holder_lock_free: list[bool] = []
        second_results: list[str] = []

        def holder_worker() -> None:
            with reservations.reserve("gemini") as res:
                self.assertEqual(res.credential_id, k1.credential_id)
                self.assertEqual(reservations.get_in_flight_count(k1.credential_id), 1)
                self.assertEqual(health.get_snapshot(k1.credential_id).in_flight_count, 1)
                holder_lock_free.append(reservations.lock_is_free())
                entered.set()
                release_holder.wait(timeout=2.0)

        def contender_worker() -> None:
            entered.wait(timeout=2.0)
            try:
                with reservations.reserve("gemini"):
                    second_results.append("reserved")
            except CredentialReservationError:
                second_results.append("rejected_busy")

        t1 = threading.Thread(target=holder_worker)
        t2 = threading.Thread(target=contender_worker)
        t1.start()
        t2.start()
        t2.join(timeout=2.0)
        release_holder.set()
        t1.join(timeout=2.0)

        self.assertEqual(holder_lock_free, [True])
        self.assertEqual(second_results, ["rejected_busy"])
        # 22. Released after success
        self.assertEqual(reservations.get_in_flight_count(k1.credential_id), 0)
        self.assertEqual(reservations.active_reservation_count(), 0)
        self.assertEqual(health.get_snapshot(k1.credential_id).in_flight_count, 0)

        # 21b. Two keys let two threads enter concurrently on distinct keys
        k2 = manager.register_credential(
            provider="gemini",
            alias="gem-second",
            secret_reference="memory://gem-second",
            quota_domain="gcp-project:solo",
            priority=20,
            secret_value="dummy-second-secret",
        )
        barrier = threading.Barrier(2)
        seen_ids: list[str] = []
        seen_lock = threading.Lock()

        def dual_worker() -> None:
            with reservations.reserve("gemini") as res:
                with seen_lock:
                    seen_ids.append(res.credential_id)
                barrier.wait(timeout=2.0)

        threads = [threading.Thread(target=dual_worker), threading.Thread(target=dual_worker)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=2.0)

        self.assertEqual(set(seen_ids), {k1.credential_id, k2.credential_id})
        self.assertEqual(reservations.active_reservation_count(), 0)

    def test_reservation_release_on_exception_and_cancellation(self) -> None:
        clock = _FakeClock(200.0)
        manager, _, _ = self._build_env_and_mem_manager()
        health = KeyHealthTracker(clock=clock)
        quotas = QuotaDomainTracker(clock=clock)
        reservations = CredentialReservationManager(manager, health, quotas, clock=clock)

        cred = manager.register_credential(
            provider="groq",
            alias="groq-err",
            secret_reference="memory://groq-err",
            quota_domain="groq-org:err",
            secret_value="dummy-err-secret",
        )

        # 23a. Standard exception releases reservation
        with self.assertRaises(RuntimeError):
            with reservations.reserve("groq") as res:
                self.assertEqual(res.credential_id, cred.credential_id)
                raise RuntimeError("simulated request error")
        self.assertEqual(reservations.get_in_flight_count(cred.credential_id), 0)

        # 23b. BaseException cancellation releases reservation cleanly and allows reuse
        with self.assertRaises(_SimulatedCancellation):
            with reservations.reserve("groq") as res:
                self.assertEqual(reservations.get_in_flight_count(cred.credential_id), 1)
                raise _SimulatedCancellation("cancelled")
        self.assertEqual(reservations.get_in_flight_count(cred.credential_id), 0)
        self.assertEqual(reservations.active_reservation_count(), 0)

        with reservations.reserve("groq") as res2:
            self.assertEqual(res2.resolve_secret().get_secret_value(), "dummy-err-secret")
        self.assertEqual(reservations.active_reservation_count(), 0)

    def test_concurrent_health_updates_remain_consistent(self) -> None:
        clock = _FakeClock(300.0)
        tracker = KeyHealthTracker(clock=clock, policy=HealthPolicy(rate_limit_cooldown_seconds=5.0))
        tracker.ensure_registered("k-conc", enabled=True)

        workers = 8
        iterations = 50
        start_barrier = threading.Barrier(workers)

        def health_worker(worker_idx: int) -> None:
            start_barrier.wait(timeout=2.0)
            for i in range(iterations):
                if (worker_idx + i) % 2 == 0:
                    tracker.record_success("k-conc")
                else:
                    tracker.record_failure("k-conc", FailureCategory.NETWORK_TIMEOUT)

        threads = [threading.Thread(target=health_worker, args=(idx,)) for idx in range(workers)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=3.0)

        snap = tracker.get_snapshot("k-conc")
        self.assertEqual(snap.success_count + snap.failure_count, workers * iterations)
        self.assertNotEqual(snap.status, KeyHealthStatus.QUARANTINED)

    def test_milestone1_protocol_and_ollama_adapter_unchanged(self) -> None:
        adapter = OllamaJsonAdapter()
        self.assertIsInstance(adapter, StructuredJsonClient)
        self.assertEqual(adapter.config, OllamaConfig())

    def test_example_config_contains_no_secrets_and_loads_cleanly(self) -> None:
        example_path = Path(__file__).resolve().parent.parent / "docs" / "phase4" / "llm_credentials.example.json"
        self.assertTrue(example_path.exists())
        raw_text = example_path.read_text(encoding="utf-8")
        self.assertNotIn("AIza", raw_text)
        self.assertNotIn("gsk_", raw_text)
        manager = APIKeyManager(secret_store=InMemorySecretStore(), metadata_path=example_path)
        self.assertEqual(len(manager.list_credentials("gemini")), 2)
        self.assertEqual(len(manager.list_credentials("groq")), 2)
        self.assertFalse(manager.get_credential_metadata("cred-groq-backup").enabled)


if __name__ == "__main__":
    unittest.main()
