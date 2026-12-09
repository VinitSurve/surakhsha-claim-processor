"""Native thread-safe API credential manager with non-secret metadata and audit events."""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any, Callable, Mapping

from suraksha_claim_processor.llm.credentials.environment_store import EnvironmentSecretStore
from suraksha_claim_processor.llm.credentials.errors import (
    CredentialDisabledError,
    CredentialError,
    CredentialNotFoundError,
    DuplicateAliasError,
    SecretResolutionError,
    SecretStoreError,
    looks_like_raw_secret,
    redact_text,
)
from suraksha_claim_processor.llm.credentials.keychain_store import MacOSKeychainSecretStore
from suraksha_claim_processor.llm.credentials.models import (
    FORBIDDEN_METADATA_KEYS,
    CredentialMetadata,
    SecretValue,
    normalize_provider,
    utc_now_iso,
    validate_alias,
    validate_credential_id,
    validate_quota_domain,
    validate_secret_reference,
)
from suraksha_claim_processor.llm.credentials.secret_store import (
    CompositeSecretStore,
    SecretStore,
)


def _assert_no_secret_keys(payload: Any) -> None:
    if isinstance(payload, Mapping):
        for k, v in payload.items():
            if str(k).strip().lower() in FORBIDDEN_METADATA_KEYS:
                raise CredentialError(f"Refusing to persist or log forbidden secret key {k!r}.")
            _assert_no_secret_keys(v)
    elif isinstance(payload, list):
        for item in payload:
            _assert_no_secret_keys(item)
    elif isinstance(payload, str) and looks_like_raw_secret(payload):
        raise CredentialError("Refusing to persist or log text resembling a raw secret.")


def _write_private_text(path: Path, flags: int, file_mode: str, content: str) -> None:
    """Write and fsync text using owner-only 0o600 permissions without leaking file descriptors."""
    fd = os.open(path, flags, 0o600)
    try:
        handle = os.fdopen(fd, file_mode, encoding="utf-8")
    except Exception:
        os.close(fd)
        raise
    with handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(path, 0o600)


def _write_private_json(path: Path, payload: Any) -> None:
    """Atomically write JSON metadata with owner-only 0o600 permissions."""
    _assert_no_secret_keys(payload)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.tmp.{os.getpid()}.{threading.get_ident()}")
    raw = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    try:
        _write_private_text(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, "w", raw)
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _append_private_jsonl(path: Path, entry: Mapping[str, Any]) -> None:
    """Append one non-secret audit record with owner-only 0o600 permissions."""
    _assert_no_secret_keys(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(dict(entry), sort_keys=True) + "\n"
    _write_private_text(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, "a", line)


class APIKeyManager:
    """Manages multi-provider API credential metadata and safe runtime secret resolution."""

    def __init__(
        self,
        *,
        secret_store: SecretStore | None = None,
        metadata_path: str | Path | None = None,
        audit_log_path: str | Path | None = None,
        clock: Callable[[], dt.datetime] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._clock = clock
        self._secret_store: SecretStore = secret_store or CompositeSecretStore(
            {
                "keychain": MacOSKeychainSecretStore(),
                "env": EnvironmentSecretStore(),
            }
        )
        self._metadata_path = Path(metadata_path) if metadata_path is not None else None
        self._audit_log_path = Path(audit_log_path) if audit_log_path is not None else None
        self._by_id: dict[str, CredentialMetadata] = {}
        self._id_by_provider_alias: dict[tuple[str, str], str] = {}
        self._audit_events: list[dict[str, Any]] = []

        if self._metadata_path is not None and self._metadata_path.exists():
            self._load_metadata_file()

    def _load_metadata_file(self) -> None:
        raw = json.loads(self._metadata_path.read_text(encoding="utf-8"))
        items = raw.get("credentials", raw) if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            raise CredentialError("Invalid credential metadata file structure.")
        for entry in items:
            meta = CredentialMetadata.from_dict(entry)
            key = (meta.provider, meta.alias)
            if meta.credential_id in self._by_id or key in self._id_by_provider_alias:
                raise DuplicateAliasError(
                    f"Duplicate credential entry found while loading metadata for {meta.provider}/{meta.alias}."
                )
            self._by_id[meta.credential_id] = meta
            self._id_by_provider_alias[key] = meta.credential_id

    def _persist_metadata_locked(self) -> None:
        if self._metadata_path is None:
            return
        ordered = [
            meta.to_dict()
            for meta in sorted(
                self._by_id.values(),
                key=lambda item: (item.provider, item.priority, item.alias, item.credential_id),
            )
        ]
        _write_private_json(self._metadata_path, {"version": 1, "credentials": ordered})

    def _record_audit_locked(
        self,
        *,
        event_type: str,
        provider: str | None = None,
        credential_id: str | None = None,
        alias: str | None = None,
        secret_reference: str | None = None,
        caller: str | None = None,
        detail: str = "",
        extra_secrets: tuple[str, ...] = (),
    ) -> None:
        entry = {
            "timestamp": utc_now_iso(self._clock),
            "event_type": event_type,
            "provider": provider,
            "credential_id": credential_id,
            "alias": alias,
            "secret_reference": secret_reference,
            "caller": caller,
            "detail": redact_text(detail, extra_secrets) if detail else "",
        }
        _assert_no_secret_keys(entry)
        self._audit_events.append(entry)
        if self._audit_log_path is not None:
            _append_private_jsonl(self._audit_log_path, entry)

    def _lookup_locked(
        self,
        credential_id: str | None = None,
        *,
        provider: str | None = None,
        alias: str | None = None,
    ) -> CredentialMetadata:
        if credential_id is not None:
            cid = validate_credential_id(credential_id)
            meta = self._by_id.get(cid)
            if meta is None:
                raise CredentialNotFoundError(f"Credential ID {cid!r} not found.")
            if provider is not None and meta.provider != normalize_provider(provider):
                raise CredentialNotFoundError(f"Credential ID {cid!r} does not belong to provider {provider!r}.")
            if alias is not None and meta.alias != validate_alias(alias):
                raise CredentialNotFoundError(f"Credential ID {cid!r} does not match alias {alias!r}.")
            return meta
        if provider is None or alias is None:
            raise CredentialError("Provide either 'credential_id' or both 'provider' and 'alias'.")
        norm_provider = normalize_provider(provider)
        clean_alias = validate_alias(alias)
        cid = self._id_by_provider_alias.get((norm_provider, clean_alias))
        if cid is None or cid not in self._by_id:
            raise CredentialNotFoundError(f"Credential {norm_provider}/{clean_alias} not found.")
        return self._by_id[cid]

    def register_credential(
        self,
        *,
        provider: str,
        alias: str,
        secret_reference: str,
        quota_domain: str | None = None,
        enabled: bool = True,
        priority: int = 100,
        credential_id: str | None = None,
        secret_value: str | None = None,
    ) -> CredentialMetadata:
        """Register a credential with unique provider-scoped alias and optional secret insertion."""
        norm_provider = normalize_provider(provider)
        clean_alias = validate_alias(alias)
        clean_ref = validate_secret_reference(secret_reference)
        clean_domain = validate_quota_domain(quota_domain, provider=norm_provider)
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise CredentialError("priority must be an integer.")
        if not isinstance(enabled, bool):
            raise CredentialError("enabled must be a bool.")

        cid = validate_credential_id(credential_id) if credential_id is not None else f"cred-{uuid.uuid4().hex[:12]}"
        ts_now = utc_now_iso(self._clock)

        with self._lock:
            if (norm_provider, clean_alias) in self._id_by_provider_alias:
                raise DuplicateAliasError(
                    f"Credential alias {clean_alias!r} is already registered for provider {norm_provider!r}."
                )
            if cid in self._by_id:
                raise DuplicateAliasError(f"Credential ID {cid!r} already exists.")

        if secret_value is not None:
            try:
                self._secret_store.set_secret(clean_ref, secret_value)
            except Exception as exc:
                raise SecretStoreError(
                    f"Failed storing secret for {norm_provider}/{clean_alias}: {exc}",
                    extra_secrets=(secret_value,),
                ) from None

        meta = CredentialMetadata(
            credential_id=cid,
            provider=norm_provider,
            alias=clean_alias,
            secret_reference=clean_ref,
            enabled=enabled,
            quota_domain=clean_domain,
            priority=priority,
            created_at=ts_now,
            updated_at=ts_now,
        )

        with self._lock:
            if (norm_provider, clean_alias) in self._id_by_provider_alias:
                raise DuplicateAliasError(
                    f"Credential alias {clean_alias!r} is already registered for provider {norm_provider!r}."
                )
            if cid in self._by_id:
                raise DuplicateAliasError(f"Credential ID {cid!r} already exists.")
            self._by_id[cid] = meta
            self._id_by_provider_alias[(norm_provider, clean_alias)] = cid
            self._persist_metadata_locked()
            self._record_audit_locked(
                event_type="credential_registered",
                provider=meta.provider,
                credential_id=meta.credential_id,
                alias=meta.alias,
                secret_reference=meta.secret_reference,
                detail=f"enabled={meta.enabled}, quota_domain={meta.quota_domain}, priority={meta.priority}",
                extra_secrets=(secret_value,) if secret_value else (),
            )
            return meta

    def get_credential_metadata(
        self,
        credential_id: str | None = None,
        *,
        provider: str | None = None,
        alias: str | None = None,
    ) -> CredentialMetadata:
        """Return non-secret metadata for one credential."""
        with self._lock:
            return self._lookup_locked(credential_id, provider=provider, alias=alias)

    def list_credentials(
        self,
        provider: str | None = None,
        *,
        include_disabled: bool = True,
    ) -> list[CredentialMetadata]:
        """List non-secret credential metadata, optionally filtered by provider."""
        norm_provider = normalize_provider(provider) if provider is not None else None
        with self._lock:
            items = [
                meta
                for meta in self._by_id.values()
                if (norm_provider is None or meta.provider == norm_provider)
                and (include_disabled or meta.enabled)
            ]
        return sorted(items, key=lambda item: (item.provider, item.priority, item.alias, item.credential_id))

    def _set_enabled(
        self,
        enabled: bool,
        credential_id: str | None = None,
        *,
        provider: str | None = None,
        alias: str | None = None,
    ) -> CredentialMetadata:
        with self._lock:
            current = self._lookup_locked(credential_id, provider=provider, alias=alias)
            if current.enabled == enabled:
                return current
            updated = CredentialMetadata(
                credential_id=current.credential_id,
                provider=current.provider,
                alias=current.alias,
                secret_reference=current.secret_reference,
                enabled=enabled,
                quota_domain=current.quota_domain,
                priority=current.priority,
                created_at=current.created_at,
                updated_at=utc_now_iso(self._clock),
            )
            self._by_id[updated.credential_id] = updated
            self._persist_metadata_locked()
            self._record_audit_locked(
                event_type="credential_enabled" if enabled else "credential_disabled",
                provider=updated.provider,
                credential_id=updated.credential_id,
                alias=updated.alias,
                secret_reference=updated.secret_reference,
            )
            return updated

    def enable_credential(
        self,
        credential_id: str | None = None,
        *,
        provider: str | None = None,
        alias: str | None = None,
    ) -> CredentialMetadata:
        """Mark a credential enabled in non-secret metadata."""
        return self._set_enabled(True, credential_id, provider=provider, alias=alias)

    def disable_credential(
        self,
        credential_id: str | None = None,
        *,
        provider: str | None = None,
        alias: str | None = None,
    ) -> CredentialMetadata:
        """Mark a credential disabled so it cannot be reserved or resolved normally."""
        return self._set_enabled(False, credential_id, provider=provider, alias=alias)

    def delete_credential(
        self,
        credential_id: str | None = None,
        *,
        provider: str | None = None,
        alias: str | None = None,
        delete_secret: bool = False,
    ) -> bool:
        """Remove credential metadata and optionally delete its backing secret by reference."""
        with self._lock:
            current = self._lookup_locked(credential_id, provider=provider, alias=alias)
            self._by_id.pop(current.credential_id, None)
            self._id_by_provider_alias.pop((current.provider, current.alias), None)
            self._persist_metadata_locked()
            self._record_audit_locked(
                event_type="credential_deleted",
                provider=current.provider,
                credential_id=current.credential_id,
                alias=current.alias,
                secret_reference=current.secret_reference,
                detail=f"delete_secret={delete_secret}",
            )

        if delete_secret:
            try:
                self._secret_store.delete_secret(current.secret_reference)
            except Exception as exc:
                raise SecretStoreError(
                    f"Metadata removed, but deleting backing secret failed for {current.provider}/{current.alias}: {exc}"
                ) from None
        return True

    def resolve_secret(
        self,
        credential_id: str | None = None,
        *,
        provider: str | None = None,
        alias: str | None = None,
        caller: str = "runtime",
        allow_disabled: bool = False,
    ) -> SecretValue:
        """Resolve a secret at runtime for an authorized caller without logging its value."""
        if not isinstance(caller, str) or not caller.strip():
            raise CredentialError("Authorized caller identifier cannot be blank.")
        clean_caller = caller.strip()

        with self._lock:
            meta = self._lookup_locked(credential_id, provider=provider, alias=alias)
            if not meta.enabled and not allow_disabled:
                self._record_audit_locked(
                    event_type="secret_resolution_blocked_disabled",
                    provider=meta.provider,
                    credential_id=meta.credential_id,
                    alias=meta.alias,
                    secret_reference=meta.secret_reference,
                    caller=clean_caller,
                )
                raise CredentialDisabledError(
                    f"Credential {meta.provider}/{meta.alias} is disabled and cannot be resolved."
                )

        try:
            raw_secret = self._secret_store.get_secret(meta.secret_reference)
        except Exception as exc:
            with self._lock:
                self._record_audit_locked(
                    event_type="secret_resolution_failed",
                    provider=meta.provider,
                    credential_id=meta.credential_id,
                    alias=meta.alias,
                    secret_reference=meta.secret_reference,
                    caller=clean_caller,
                    detail=f"{type(exc).__name__}: {exc}",
                )
            if isinstance(exc, CredentialError):
                raise
            raise SecretResolutionError(
                f"Failed to resolve secret for {meta.provider}/{meta.alias}: {exc}"
            ) from None

        if not isinstance(raw_secret, str) or not raw_secret.strip():
            raise SecretResolutionError(f"Secret store returned empty value for {meta.provider}/{meta.alias}.")

        with self._lock:
            self._record_audit_locked(
                event_type="secret_resolved",
                provider=meta.provider,
                credential_id=meta.credential_id,
                alias=meta.alias,
                secret_reference=meta.secret_reference,
                caller=clean_caller,
                extra_secrets=(raw_secret,),
            )

        return SecretValue(
            credential_id=meta.credential_id,
            provider=meta.provider,
            alias=meta.alias,
            secret_reference=meta.secret_reference,
            _secret_value=raw_secret,
        )

    def get_audit_events(self) -> list[dict[str, Any]]:
        """Return deep copies of recorded non-secret audit events."""
        with self._lock:
            return copy.deepcopy(self._audit_events)

    def export_non_secret_config(self) -> list[dict[str, Any]]:
        """Export registered credential metadata strictly without secret values."""
        return [meta.to_dict() for meta in self.list_credentials(include_disabled=True)]

    def __repr__(self) -> str:
        with self._lock:
            providers = sorted({m.provider for m in self._by_id.values()})
            count = len(self._by_id)
        return f"APIKeyManager(providers={providers!r}, credential_count={count})"
