"""Typed metadata and non-leaking secret wrapper models for API credentials."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from suraksha_claim_processor.llm.credentials.errors import (
    REDACTED_TOKEN,
    CredentialError,
    InvalidAliasError,
    InvalidProviderError,
    looks_like_raw_secret,
)

SUPPORTED_API_PROVIDERS: frozenset[str] = frozenset({"gemini", "groq"})

FORBIDDEN_METADATA_KEYS: frozenset[str] = frozenset(
    {
        "secret",
        "secret_value",
        "api_key",
        "apikey",
        "password",
        "token",
        "raw_secret",
    }
)

_ALIAS_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
_CREDENTIAL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SECRET_REF_PATTERN = re.compile(r"^[a-z][a-z0-9+.-]*://[^\s\x00-\x1f\x7f]+$")
_QUOTA_DOMAIN_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


def utc_now_iso(clock: Callable[[], dt.datetime] | None = None) -> str:
    """Return an ISO-8601 UTC timestamp string with a trailing Z."""
    now = clock() if clock is not None else dt.datetime.now(dt.timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    else:
        now = now.astimezone(dt.timezone.utc)
    return now.isoformat().replace("+00:00", "Z")


def normalize_provider(provider: str) -> str:
    """Validate and normalize an API credential provider identifier."""
    if not isinstance(provider, str) or provider != provider.strip():
        raise InvalidProviderError("Provider identifier must be a non-empty normalized string.")
    normalized = provider.lower()
    if normalized not in SUPPORTED_API_PROVIDERS:
        raise InvalidProviderError(
            f"Unsupported API credential provider {provider!r}; expected one of {sorted(SUPPORTED_API_PROVIDERS)}."
        )
    return normalized


def validate_alias(alias: str) -> str:
    """Validate a non-secret human-readable credential alias."""
    if not isinstance(alias, str) or not alias.strip() or alias != alias.strip():
        raise InvalidAliasError("Credential alias must be a non-blank string without outer whitespace.")
    if looks_like_raw_secret(alias) or not _ALIAS_PATTERN.fullmatch(alias):
        raise InvalidAliasError("Credential alias contains disallowed characters or resembles a raw API key.")
    return alias


def validate_credential_id(credential_id: str) -> str:
    """Validate a stable non-secret credential identifier."""
    if not isinstance(credential_id, str) or not credential_id.strip() or credential_id != credential_id.strip():
        raise CredentialError("credential_id must be a non-blank string without outer whitespace.")
    if not _CREDENTIAL_ID_PATTERN.fullmatch(credential_id):
        raise CredentialError("credential_id contains unsupported characters.")
    return credential_id


def validate_secret_reference(secret_reference: str) -> str:
    """Validate a symbolic secret reference URI (never an inline raw secret)."""
    if not isinstance(secret_reference, str) or not secret_reference.strip():
        raise CredentialError("secret_reference cannot be empty.")
    if secret_reference != secret_reference.strip() or looks_like_raw_secret(secret_reference):
        raise CredentialError("secret_reference must be a valid store URI, never a raw secret.")
    if not _SECRET_REF_PATTERN.fullmatch(secret_reference):
        raise CredentialError("secret_reference must use '<scheme>://<locator>' format without whitespace.")
    return secret_reference


def validate_quota_domain(quota_domain: str | None, *, provider: str) -> str:
    """Validate or derive a conservative shared quota domain identifier."""
    if quota_domain is None:
        return f"{provider}:default"
    if not isinstance(quota_domain, str) or not quota_domain.strip() or quota_domain != quota_domain.strip():
        raise CredentialError("quota_domain must be a non-blank string when provided.")
    if not _QUOTA_DOMAIN_PATTERN.fullmatch(quota_domain):
        raise CredentialError("quota_domain contains unsupported characters.")
    return quota_domain


@dataclass(frozen=True)
class CredentialMetadata:
    """Typed non-secret metadata describing one registered provider credential."""

    credential_id: str
    provider: str
    alias: str
    secret_reference: str
    enabled: bool = True
    quota_domain: str = ""
    priority: int = 100
    created_at: str = ""
    updated_at: str = ""

    def __post_init__(self) -> None:
        cid = validate_credential_id(self.credential_id)
        prov = normalize_provider(self.provider)
        al = validate_alias(self.alias)
        sref = validate_secret_reference(self.secret_reference)
        if not isinstance(self.enabled, bool):
            raise CredentialError("enabled must be a bool.")
        if isinstance(self.priority, bool) or not isinstance(self.priority, int):
            raise CredentialError("priority must be an integer.")
        qdom = validate_quota_domain(self.quota_domain or None, provider=prov) if not self.quota_domain else validate_quota_domain(self.quota_domain, provider=prov)
        ts_now = utc_now_iso()
        c_at = self.created_at if isinstance(self.created_at, str) and self.created_at.strip() else ts_now
        u_at = self.updated_at if isinstance(self.updated_at, str) and self.updated_at.strip() else c_at

        object.__setattr__(self, "credential_id", cid)
        object.__setattr__(self, "provider", prov)
        object.__setattr__(self, "alias", al)
        object.__setattr__(self, "secret_reference", sref)
        object.__setattr__(self, "quota_domain", qdom)
        object.__setattr__(self, "created_at", c_at)
        object.__setattr__(self, "updated_at", u_at)

    def to_dict(self) -> dict[str, Any]:
        """Serialize non-secret credential metadata to a plain dictionary."""
        return {
            "credential_id": self.credential_id,
            "provider": self.provider,
            "alias": self.alias,
            "secret_reference": self.secret_reference,
            "enabled": self.enabled,
            "quota_domain": self.quota_domain,
            "priority": self.priority,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> CredentialMetadata:
        """Construct metadata from a dictionary, rejecting forbidden secret fields."""
        if not isinstance(payload, Mapping):
            raise CredentialError("Credential metadata payload must be a mapping.")
        forbidden = [k for k in payload.keys() if str(k).strip().lower() in FORBIDDEN_METADATA_KEYS]
        if forbidden:
            raise CredentialError(f"Secret fields are forbidden in credential metadata: {sorted(forbidden)}")
        return cls(
            credential_id=str(payload["credential_id"]),
            provider=str(payload["provider"]),
            alias=str(payload["alias"]),
            secret_reference=str(payload["secret_reference"]),
            enabled=bool(payload.get("enabled", True)),
            quota_domain=str(payload["quota_domain"]) if payload.get("quota_domain") is not None else "",
            priority=int(payload.get("priority", 100)),
            created_at=str(payload.get("created_at") or ""),
            updated_at=str(payload.get("updated_at") or ""),
        )

    def __repr__(self) -> str:
        return (
            "CredentialMetadata("
            f"credential_id={self.credential_id!r}, "
            f"provider={self.provider!r}, "
            f"alias={self.alias!r}, "
            f"secret_reference={self.secret_reference!r}, "
            f"enabled={self.enabled!r}, "
            f"quota_domain={self.quota_domain!r}, "
            f"priority={self.priority!r}, "
            f"created_at={self.created_at!r}, "
            f"updated_at={self.updated_at!r})"
        )


@dataclass(frozen=True)
class SecretValue:
    """Runtime secret container that redacts its secret value in str, repr, and format."""

    credential_id: str
    provider: str
    alias: str
    secret_reference: str
    _secret_value: str = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self._secret_value, str) or not self._secret_value:
            raise CredentialError("Resolved secret value cannot be empty.")

    def get_secret_value(self) -> str:
        """Return the raw secret string explicitly for authorized outbound client code."""
        return self._secret_value

    def __repr__(self) -> str:
        return (
            "SecretValue("
            f"credential_id={self.credential_id!r}, "
            f"provider={self.provider!r}, "
            f"alias={self.alias!r}, "
            f"secret_reference={self.secret_reference!r}, "
            f"value={REDACTED_TOKEN!r})"
        )

    def __str__(self) -> str:
        return REDACTED_TOKEN

    def __format__(self, format_spec: str) -> str:
        return REDACTED_TOKEN
