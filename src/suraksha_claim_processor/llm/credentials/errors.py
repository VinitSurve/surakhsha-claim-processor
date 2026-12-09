"""Typed exceptions and secret-redaction helpers for native credential management."""

from __future__ import annotations

import re
from typing import Iterable

REDACTED_TOKEN = "[REDACTED]"

_KNOWN_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bAIza[0-9A-Za-z\-_]{10,}\b"),
    re.compile(r"\bgsk_[0-9A-Za-z\-_]{10,}\b"),
    re.compile(r"\bsk-[0-9A-Za-z\-_]{10,}\b"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{8,}"),
    re.compile(r"(?i)((?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?)([^\s'\",;]{4,})(['\"]?)"),
)


def redact_text(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Scrub known API key patterns and explicit secrets from arbitrary strings."""
    if not isinstance(text, str):
        return REDACTED_TOKEN
    scrubbed = text
    for secret in sorted((s for s in extra_secrets if isinstance(s, str) and len(s) >= 4), key=len, reverse=True):
        scrubbed = scrubbed.replace(secret, REDACTED_TOKEN)
    scrubbed = _KNOWN_SECRET_PATTERNS[0].sub(REDACTED_TOKEN, scrubbed)
    scrubbed = _KNOWN_SECRET_PATTERNS[1].sub(REDACTED_TOKEN, scrubbed)
    scrubbed = _KNOWN_SECRET_PATTERNS[2].sub(REDACTED_TOKEN, scrubbed)
    scrubbed = _KNOWN_SECRET_PATTERNS[3].sub(rf"\1{REDACTED_TOKEN}", scrubbed)
    scrubbed = _KNOWN_SECRET_PATTERNS[4].sub(rf"\1{REDACTED_TOKEN}\3", scrubbed)
    return scrubbed


def looks_like_raw_secret(value: str) -> bool:
    """Return True if text resembles a raw API key rather than a symbolic reference."""
    candidate = value.strip()
    if any(candidate.startswith(prefix) for prefix in ("AIza", "gsk_", "sk-")):
        return True
    return False


class CredentialError(Exception):
    """Base error for Suraksha credential management with automatic secret scrubbing."""

    def __init__(self, message: str, *, extra_secrets: Iterable[str] = ()) -> None:
        self.safe_message = redact_text(message, extra_secrets)
        super().__init__(self.safe_message)

    def __str__(self) -> str:
        return self.safe_message

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.safe_message!r})"


class InvalidProviderError(CredentialError):
    """Raised when a provider identifier is unsupported or malformed."""


class InvalidAliasError(CredentialError):
    """Raised when a credential alias is blank, malformed, or unsafe."""


class DuplicateAliasError(CredentialError):
    """Raised when two credentials under the same provider share an alias."""


class CredentialNotFoundError(CredentialError):
    """Raised when a credential ID or provider/alias lookup does not exist."""


class CredentialDisabledError(CredentialError):
    """Raised when attempting runtime secret resolution for a disabled credential."""


class SecretResolutionError(CredentialError):
    """Raised when a backing secret store cannot resolve a configured reference."""


class SecretStoreError(CredentialError):
    """Raised when a backing secret store fails to store, validate, or delete a secret."""


class CredentialReservationError(CredentialError):
    """Raised when no eligible credential can be atomically reserved for a provider."""
