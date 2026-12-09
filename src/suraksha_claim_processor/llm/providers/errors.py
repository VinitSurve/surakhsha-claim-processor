"""Provider-neutral error normalization and secret-safe message scrubbing."""

from __future__ import annotations

import socket
from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable

from suraksha_claim_processor.llm.credentials.errors import (
    CredentialDisabledError,
    CredentialError,
    CredentialNotFoundError,
    SecretResolutionError,
    redact_text,
)


class ProviderErrorCategory(str, Enum):
    """Normalized failure categories shared across Gemini, Groq, and local providers."""

    AUTH_ERROR = "AUTH_ERROR"
    RATE_LIMIT = "RATE_LIMIT"
    QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
    TRANSIENT_SERVER_ERROR = "TRANSIENT_SERVER_ERROR"
    NETWORK_TIMEOUT = "NETWORK_TIMEOUT"
    INVALID_MODEL = "INVALID_MODEL"
    INVALID_REQUEST = "INVALID_REQUEST"
    INVALID_JSON = "INVALID_JSON"
    SCHEMA_VALIDATION_ERROR = "SCHEMA_VALIDATION_ERROR"
    UNKNOWN_PROVIDER_ERROR = "UNKNOWN_PROVIDER_ERROR"


class AdapterCallError(RuntimeError):
    """Internal normalized exception emitted during single-adapter execution."""

    def __init__(
        self,
        category: ProviderErrorCategory,
        message: str,
        *,
        status_code: int | None = None,
        extra_secrets: Iterable[str] = (),
    ) -> None:
        self.category = category
        self.status_code = status_code
        self.safe_message = sanitize_error_message(message, extra_secrets=extra_secrets)
        super().__init__(self.safe_message)

    def __str__(self) -> str:
        return self.safe_message

    def __repr__(self) -> str:
        return f"AdapterCallError(category={self.category.value!r}, message={self.safe_message!r})"


def sanitize_error_message(message: str, *, extra_secrets: Iterable[str] = ()) -> str:
    """Scrub secret tokens and bearer headers from error diagnostics."""
    return redact_text(message, extra_secrets)


def _extract_status_and_details(exc: BaseException) -> tuple[int | None, str, str]:
    status_code = getattr(exc, "status_code", None)
    if status_code is None:
        code_attr = getattr(exc, "code", None)
        if isinstance(code_attr, int):
            status_code = code_attr
    if status_code is None:
        resp = getattr(exc, "response", None)
        resp_code = getattr(resp, "status_code", None)
        if isinstance(resp_code, int):
            status_code = resp_code

    provider_status = str(getattr(exc, "status", "") or "").upper()
    parts = [str(exc), str(getattr(exc, "message", "") or ""), str(getattr(exc, "details", "") or "")]
    body = getattr(exc, "body", None)
    if body is not None:
        parts.append(str(body))
    combined = " ".join(p for p in parts if p).lower()
    return status_code, provider_status, combined


def _is_timeout_exception(exc: BaseException, combined_lower: str) -> bool:
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return True
    for cls in type(exc).__mro__:
        cls_name = cls.__name__
        if cls_name in (
            "APITimeoutError",
            "TimeoutException",
            "ReadTimeout",
            "ConnectTimeout",
            "WriteTimeout",
            "PoolTimeout",
            "Timeout",
        ):
            return True
    if "timed out" in combined_lower or "timeout" in combined_lower:
        return True
    return False


def _is_connection_exception(exc: BaseException) -> bool:
    for cls in type(exc).__mro__:
        if cls.__name__ in (
            "APIConnectionError",
            "ConnectError",
            "NetworkError",
            "RemoteProtocolError",
            "ConnectionError",
        ):
            return True
    return isinstance(exc, OSError)


def _looks_like_auth_failure(combined_lower: str) -> bool:
    auth_markers = (
        "api_key_invalid",
        "api key not valid",
        "invalid api key",
        "invalid_api_key",
        "incorrect api key",
        "authentication failed",
        "unauthorized",
        "unauthenticated",
        "invalid credentials",
    )
    return any(marker in combined_lower for marker in auth_markers)


def _looks_like_quota_exhausted(status_text: str, combined_lower: str) -> bool:
    quota_markers = (
        "insufficient_quota",
        "quota exceeded",
        "exceeded your current quota",
        "quota_exhausted",
        "billing",
        "free tier limit",
        "limit: 0",
        "daily quota",
        "monthly quota",
        "resource has been exhausted",
    )
    if status_text == "RESOURCE_EXHAUSTED" and ("quota" in combined_lower or "billing" in combined_lower):
        return True
    return any(marker in combined_lower for marker in quota_markers)


def _looks_like_invalid_model(combined_lower: str) -> bool:
    model_markers = (
        "model_not_found",
        "model not found",
        "is not found for api version",
        "does not exist or you do not have access",
        "unknown model",
        "model_decommissioned",
        "decommissioned",
        "not supported for generatecontent",
    )
    return any(marker in combined_lower for marker in model_markers)


def classify_provider_exception(
    exc: BaseException,
    *,
    extra_secrets: Iterable[str] = (),
) -> tuple[ProviderErrorCategory, str]:
    """Deterministically normalize a provider/SDK/credential exception and scrub secrets."""
    if isinstance(exc, AdapterCallError):
        return exc.category, sanitize_error_message(exc.safe_message, extra_secrets=extra_secrets)

    if isinstance(exc, (CredentialDisabledError, CredentialNotFoundError, SecretResolutionError, CredentialError)):
        return ProviderErrorCategory.AUTH_ERROR, sanitize_error_message(str(exc), extra_secrets=extra_secrets)

    status_code, status_text, combined_lower = _extract_status_and_details(exc)
    type_names = {cls.__name__ for cls in type(exc).__mro__}
    safe_msg = sanitize_error_message(f"{type(exc).__name__}: {exc}", extra_secrets=extra_secrets)

    # 1. Timeout check BEFORE generic APIConnectionError (since APITimeoutError subclasses APIConnectionError)
    if _is_timeout_exception(exc, combined_lower) or status_code in (408, 504):
        return ProviderErrorCategory.NETWORK_TIMEOUT, safe_msg

    # 2. Authentication / invalid key errors (check message too: Gemini sometimes wraps API_KEY_INVALID in 400)
    if (
        "AuthenticationError" in type_names
        or status_code == 401
        or status_text == "UNAUTHENTICATED"
        or _looks_like_auth_failure(combined_lower)
    ):
        return ProviderErrorCategory.AUTH_ERROR, safe_msg

    # 3. Permission denied: distinguish quota/billing exhaustion vs auth/permission failure
    if "PermissionDeniedError" in type_names or status_code == 403 or status_text == "PERMISSION_DENIED":
        if _looks_like_quota_exhausted(status_text, combined_lower):
            return ProviderErrorCategory.QUOTA_EXHAUSTED, safe_msg
        return ProviderErrorCategory.AUTH_ERROR, safe_msg

    # 4. Rate limit vs Quota exhausted on 429 / RESOURCE_EXHAUSTED
    if "RateLimitError" in type_names or status_code == 429 or status_text == "RESOURCE_EXHAUSTED":
        if _looks_like_quota_exhausted(status_text, combined_lower):
            return ProviderErrorCategory.QUOTA_EXHAUSTED, safe_msg
        return ProviderErrorCategory.RATE_LIMIT, safe_msg

    # 5. Model not found / invalid model
    if "NotFoundError" in type_names or status_code == 404 or _looks_like_invalid_model(combined_lower):
        return ProviderErrorCategory.INVALID_MODEL, safe_msg

    # 6. Malformed request / schema rejected by server
    if (
        "BadRequestError" in type_names
        or "UnprocessableEntityError" in type_names
        or status_code in (400, 422)
        or status_text == "INVALID_ARGUMENT"
    ):
        if _looks_like_quota_exhausted(status_text, combined_lower):
            return ProviderErrorCategory.QUOTA_EXHAUSTED, safe_msg
        if _looks_like_invalid_model(combined_lower):
            return ProviderErrorCategory.INVALID_MODEL, safe_msg
        return ProviderErrorCategory.INVALID_REQUEST, safe_msg

    # 7. Server errors and connection drops
    if (
        "InternalServerError" in type_names
        or "ServerError" in type_names
        or (status_code is not None and 500 <= status_code < 600)
        or status_text in ("INTERNAL", "UNAVAILABLE")
        or _is_connection_exception(exc)
    ):
        return ProviderErrorCategory.TRANSIENT_SERVER_ERROR, safe_msg

    if _looks_like_quota_exhausted(status_text, combined_lower):
        return ProviderErrorCategory.QUOTA_EXHAUSTED, safe_msg

    return ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR, safe_msg


@dataclass(frozen=True)
class ProviderInvocationOutcome:
    """Intermediate typed carrier used inside adapters before building protocol dict."""

    ok: bool
    data: dict[str, Any] | None
    error_category: ProviderErrorCategory | None
    error_message: str | None
