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


class OutcomeCertainty(str, Enum):
    """Whether a failure definitely occurred pre-execution or has an ambiguous remote outcome."""

    DEFINITIVE_FAILURE = "DEFINITIVE_FAILURE"
    AMBIGUOUS_OUTCOME = "AMBIGUOUS_OUTCOME"


class AdapterCallError(RuntimeError):
    """Internal normalized exception emitted during single-adapter execution."""

    def __init__(
        self,
        category: ProviderErrorCategory,
        message: str,
        *,
        status_code: int | None = None,
        outcome_certainty: OutcomeCertainty | None = None,
        extra_secrets: Iterable[str] = (),
    ) -> None:
        self.category = category
        self.status_code = status_code
        self.outcome_certainty = outcome_certainty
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
    # Transient TPM/RPM 429s from Groq append a promotional "settings/billing" URL; never
    # treat that marketing URL as permanent billing/daily quota exhaustion.
    cleaned_lower = combined_lower.replace("https://console.groq.com/settings/billing", "")
    is_transient_rate_msg = any(
        marker in cleaned_lower
        for marker in (
            "rate_limit_exceeded",
            "rate limit reached",
            "tokens per minute",
            "requests per minute",
            "try again in ",
        )
    )
    if is_transient_rate_msg and not any(
        hard in cleaned_lower
        for hard in (
            "limit: 0",
            "quota_limit_value",
            "insufficient_quota",
            "daily quota",
            "monthly quota",
            "tokens per day",
            "(tpd)",
            "requests per day",
            "(rpd)",
        )
    ):
        return False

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
        "tokens per day",
        "(tpd)",
        "requests per day",
        "(rpd)",
        "resource has been exhausted",
    )
    if status_text == "RESOURCE_EXHAUSTED" and ("quota" in cleaned_lower or "billing" in cleaned_lower):
        return True
    return any(marker in cleaned_lower for marker in quota_markers)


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


_PRE_DISPATCH_FAILURE_MARKERS: tuple[str, ...] = (
    "connect timeout",
    "connecttimeout",
    "connection refused",
    "failed to establish a new connection",
    "name or service not known",
    "nodename nor servname",
    "pre_dispatch",
    "before sending",
    "before dispatch",
    "rejected before processing",
    "before processing",
    "load_shed_before_processing",
    "queue_full_rejected",
    "service_unavailable_pre_dispatch",
    "ollama_unavailable",
    "ollama_unreachable",
    "ollama_model_missing",
    "ollama_memory_safeguard_rejected",
    "no_eligible_credentials_available",
)


def _has_provider_pre_dispatch_proof(chain: list[BaseException], combined_lower: str) -> bool:
    """Return True only when transport or provider metadata proves pre-processing rejection."""
    for node in chain:
        if getattr(node, "rejected_before_processing", False) is True or getattr(node, "pre_dispatch", False) is True:
            return True
        resp = getattr(node, "response", None)
        headers = getattr(resp, "headers", None)
        if headers is not None and hasattr(headers, "get"):
            for hdr in ("x-rejected-before-processing", "x-pre-dispatch-rejection", "x-pre-dispatch"):
                val = headers.get(hdr)
                if val is None and hasattr(headers, "items"):
                    for hk, hv in headers.items():
                        if str(hk).lower() == hdr:
                            val = hv
                            break
                if str(val or "").strip().lower() in ("true", "1", "yes"):
                    return True
    type_names = {cls.__name__ for node in chain for cls in type(node).__mro__}
    if type_names & {"ConnectTimeout", "ConnectError"} or any(
        isinstance(node, ConnectionRefusedError) for node in chain
    ):
        return True
    return any(marker in combined_lower for marker in _PRE_DISPATCH_FAILURE_MARKERS)


def _collect_exception_chain(exc: BaseException, *, max_depth: int = 8) -> list[BaseException]:
    chain: list[BaseException] = []
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen and len(chain) < max_depth:
        seen.add(id(cur))
        chain.append(cur)
        cur = cur.__cause__ if cur.__cause__ is not None else cur.__context__
    return chain


def classify_outcome_certainty(
    exc: BaseException | None = None,
    *,
    category: ProviderErrorCategory | None = None,
    message: str = "",
) -> OutcomeCertainty:
    """Classify whether a failure is definitively pre-execution or potentially in-flight/ambiguous.

    Conservative rule: timeouts without explicit pre-dispatch proof (ReadTimeout,
    APITimeoutError, HTTP 408/504, socket.timeout, generic NETWORK_TIMEOUT), mid-stream
    connection drops, and HTTP 500/502/503 server errors default to AMBIGUOUS_OUTCOME unless
    reliable provider-specific evidence proves the request was rejected before processing.
    """
    if isinstance(exc, AdapterCallError):
        if exc.outcome_certainty is not None:
            return exc.outcome_certainty
        if category is None:
            category = exc.category
        if exc.safe_message:
            message = f"{message} {exc.safe_message}".strip() if message else exc.safe_message

    if isinstance(exc, (CredentialDisabledError, CredentialNotFoundError, SecretResolutionError, CredentialError)):
        return OutcomeCertainty.DEFINITIVE_FAILURE

    chain = _collect_exception_chain(exc) if exc is not None else []
    type_names = {cls.__name__ for node in chain for cls in type(node).__mro__}
    status_codes: list[int] = []
    status_texts: list[str] = []
    combined_parts: list[str] = []
    for node in chain:
        code, stext, clower = _extract_status_and_details(node)
        if code is not None:
            status_codes.append(code)
        if stext:
            status_texts.append(stext)
        if clower:
            combined_parts.append(clower)
    if message:
        combined_parts.append(message.lower())
    combined_lower = " ".join(combined_parts)

    # 1. Explicit post-dispatch / ambiguous transport or gateway timeout signals
    if type_names & {
        "ReadTimeout",
        "WriteTimeout",
        "PoolTimeout",
        "RemoteProtocolError",
        "ReadError",
        "IncompleteRead",
    }:
        return OutcomeCertainty.AMBIGUOUS_OUTCOME
    if any(code in (408, 504) for code in status_codes):
        return OutcomeCertainty.AMBIGUOUS_OUTCOME

    # 2. Explicit pre-dispatch transport / provider-specific proof / local availability proof
    if _has_provider_pre_dispatch_proof(chain, combined_lower):
        return OutcomeCertainty.DEFINITIVE_FAILURE

    # 3. Remaining timeouts lack pre-dispatch proof and stay AMBIGUOUS_OUTCOME
    if (
        type_names & {"APITimeoutError", "TimeoutException", "Timeout"}
        or any(isinstance(node, (TimeoutError, socket.timeout)) for node in chain)
        or "timed out" in combined_lower
        or "timeout" in combined_lower
        or category == ProviderErrorCategory.NETWORK_TIMEOUT
    ):
        return OutcomeCertainty.AMBIGUOUS_OUTCOME

    # 4. HTTP 500/502/503, InternalServerError, ServerError, INTERNAL/UNAVAILABLE, and
    #    TRANSIENT_SERVER_ERROR default to AMBIGUOUS_OUTCOME unless Step 2 proved pre-dispatch rejection.
    if (
        any(code in (500, 502, 503) for code in status_codes)
        or any(st in ("INTERNAL", "UNAVAILABLE") for st in status_texts)
        or category == ProviderErrorCategory.TRANSIENT_SERVER_ERROR
        or "InternalServerError" in type_names
        or "ServerError" in type_names
    ):
        return OutcomeCertainty.AMBIGUOUS_OUTCOME

    # 5. Explicit protocol/API response categories rejected cleanly or validated locally
    if category in (
        ProviderErrorCategory.AUTH_ERROR,
        ProviderErrorCategory.RATE_LIMIT,
        ProviderErrorCategory.QUOTA_EXHAUSTED,
        ProviderErrorCategory.INVALID_MODEL,
        ProviderErrorCategory.INVALID_REQUEST,
        ProviderErrorCategory.INVALID_JSON,
        ProviderErrorCategory.SCHEMA_VALIDATION_ERROR,
    ):
        return OutcomeCertainty.DEFINITIVE_FAILURE
    if any(code in (400, 401, 403, 404, 422, 429) for code in status_codes):
        return OutcomeCertainty.DEFINITIVE_FAILURE

    # 6. Generic connection drops and unknown errors default fail-closed to AMBIGUOUS_OUTCOME
    if type_names & {"APIConnectionError", "NetworkError", "ConnectionError"} or any(
        isinstance(node, OSError) for node in chain
    ):
        return OutcomeCertainty.AMBIGUOUS_OUTCOME

    return OutcomeCertainty.AMBIGUOUS_OUTCOME


@dataclass(frozen=True)
class ProviderInvocationOutcome:
    """Intermediate typed carrier used inside adapters before building protocol dict."""

    ok: bool
    data: dict[str, Any] | None
    error_category: ProviderErrorCategory | None
    error_message: str | None
    outcome_certainty: OutcomeCertainty | None = None
