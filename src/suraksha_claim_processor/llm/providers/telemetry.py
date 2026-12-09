"""Provider-neutral usage extraction, call telemetry, and schema-name helpers."""

from __future__ import annotations

import datetime as dt
import re
from typing import Any, Iterable

from suraksha_claim_processor.llm.providers.errors import sanitize_error_message


def sanitize_groq_schema_name(agent_name: str) -> str:
    """Normalize schema name to match Groq's ``^[a-zA-Z0-9_-]{1,64}$`` rule."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "_", (agent_name or "").strip()).strip("_")
    if not cleaned:
        return "structured_response"
    return cleaned[:64]


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _enum_str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    raw = getattr(value, "value", value)
    text = str(raw).strip()
    return text or None


def extract_gemini_usage_and_finish_reason(response: Any) -> tuple[int | None, int | None, int | None, str | None]:
    """Extract prompt/completion/total counts and finish reason from Gemini response cleanly."""
    usage = getattr(response, "usage_metadata", None)
    prompt_tokens = _int_or_none(getattr(usage, "prompt_token_count", None)) if usage is not None else None
    completion_tokens = _int_or_none(getattr(usage, "candidates_token_count", None)) if usage is not None else None
    total_tokens = _int_or_none(getattr(usage, "total_token_count", None)) if usage is not None else None

    finish_reason: str | None = None
    candidates = getattr(response, "candidates", None)
    if isinstance(candidates, (list, tuple)) and candidates:
        finish_reason = _enum_str_or_none(getattr(candidates[0], "finish_reason", None))
    return prompt_tokens, completion_tokens, total_tokens, finish_reason


def extract_groq_usage_and_finish_reason(response: Any) -> tuple[int | None, int | None, int | None, str | None]:
    """Extract prompt/completion/total counts and finish reason from Groq ChatCompletion cleanly."""
    usage = getattr(response, "usage", None)
    prompt_tokens = _int_or_none(getattr(usage, "prompt_tokens", None)) if usage is not None else None
    completion_tokens = _int_or_none(getattr(usage, "completion_tokens", None)) if usage is not None else None
    total_tokens = _int_or_none(getattr(usage, "total_tokens", None)) if usage is not None else None

    finish_reason: str | None = None
    choices = getattr(response, "choices", None)
    if isinstance(choices, (list, tuple)) and choices:
        finish_reason = _enum_str_or_none(getattr(choices[0], "finish_reason", None))
    return prompt_tokens, completion_tokens, total_tokens, finish_reason


def build_telemetry_dict(
    *,
    provider: str,
    model: str,
    claim_id: str,
    agent_name: str,
    credential_id: str | None,
    duration_ms: float,
    success: bool,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    total_tokens: int | None,
    finish_reason: str | None,
    error_category: str | None,
    outcome_certainty: str | None = None,
    stripped_schema_keywords: tuple[str, ...] = (),
    completion_token_budget: int | None = None,
    truncated: bool = False,
) -> dict[str, Any]:
    """Build a provider-neutral telemetry dictionary without fabricating missing token metrics."""
    return {
        "provider": provider,
        "model": model,
        "credential_id": credential_id,
        "claim_id": claim_id,
        "agent_name": agent_name,
        "success": bool(success),
        "schema_valid": bool(success),
        "duration_ms": round(float(duration_ms), 2),
        "total_latency_ms": round(float(duration_ms), 2),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "prompt_eval_count": prompt_tokens,
        "eval_count": completion_tokens,
        "finish_reason": finish_reason,
        "completion_token_budget": completion_token_budget,
        "truncated": bool(truncated),
        "error_category": error_category,
        "error_type": error_category,
        "outcome_certainty": outcome_certainty,
        "attempts": 1,
        "technical_retries": 0,
        "stripped_schema_keywords": list(stripped_schema_keywords),
    }


def build_call_log_entry(
    *,
    telemetry: dict[str, Any],
    error_message: str | None = None,
    extra_secrets: Iterable[str] = (),
) -> dict[str, Any]:
    """Create an append-only sanitized call log entry excluding prompts and secrets."""
    entry = dict(telemetry)
    entry["timestamp_utc"] = dt.datetime.now(dt.timezone.utc).isoformat().replace("+00:00", "Z")
    entry["error_message"] = (
        sanitize_error_message(error_message, extra_secrets=extra_secrets) if error_message else None
    )
    return entry
