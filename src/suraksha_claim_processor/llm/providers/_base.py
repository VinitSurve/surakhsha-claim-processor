"""Shared credential-aware execution helper for single-provider StructuredJsonClient adapters."""

from __future__ import annotations

import copy
import inspect
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from suraksha_claim_processor.llm.credentials.errors import CredentialError
from suraksha_claim_processor.llm.credentials.health import (
    FailureCategory,
    KeyHealthStatus,
    KeyHealthTracker,
)
from suraksha_claim_processor.llm.credentials.manager import APIKeyManager
from suraksha_claim_processor.llm.credentials.models import CredentialMetadata, SecretValue
from suraksha_claim_processor.llm.credentials.quotas import QuotaDomainTracker
from suraksha_claim_processor.llm.providers.errors import (
    AdapterCallError,
    OutcomeCertainty,
    ProviderErrorCategory,
    classify_outcome_certainty,
    classify_provider_exception,
)
from suraksha_claim_processor.llm.providers.schema_adapter import (
    PreparedProviderSchema,
    parse_and_validate_json,
)
from suraksha_claim_processor.llm.providers.telemetry import (
    build_call_log_entry,
    build_telemetry_dict,
)


def _is_truncated_finish_reason(finish_reason: str | None) -> bool:
    """Return True when the provider terminated generation due to output/completion token limits."""
    if not finish_reason:
        return False
    norm = str(finish_reason).strip().lower()
    return norm in {"length", "max_tokens", "max_output_tokens"} or norm.endswith(".max_tokens")


def _is_truncation_exception_message(message: str) -> bool:
    """Detect provider error messages indicating completion token exhaustion before valid JSON finished."""
    lower = (message or "").lower()
    return (
        "max completion tokens reached" in lower
        or "truncated to fit max_completion_tokens" in lower
        or ("completion token limit" in lower and "truncated" in lower)
    )


def _call_client_factory(
    factory: Callable[..., Any],
    *,
    api_key: str | None,
    config: Any,
) -> Any:
    """Invoke an injected client factory flexibly without leaking credentials."""
    try:
        sig = inspect.signature(factory)
        params = sig.parameters
        accepts_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        kwargs: dict[str, Any] = {}
        if accepts_kwargs or "api_key" in params:
            kwargs["api_key"] = api_key
        if accepts_kwargs or "config" in params:
            kwargs["config"] = config
        if accepts_kwargs or "timeout_seconds" in params:
            kwargs["timeout_seconds"] = getattr(config, "timeout_seconds", None)
        if kwargs or accepts_kwargs:
            return factory(**kwargs)
        return factory()
    except TypeError:
        return factory(api_key=api_key, config=config)


class BaseCloudJsonAdapter:
    """Shared non-routing foundation handling credentials, schema validation, and telemetry."""

    provider_name: str = ""

    def __init__(
        self,
        *,
        config: Any,
        credential_id: str | None = None,
        key_manager: APIKeyManager | None = None,
        health_tracker: KeyHealthTracker | None = None,
        quota_tracker: QuotaDomainTracker | None = None,
        client: Any = None,
        client_factory: Callable[..., Any] | None = None,
        log_path: str | Path | None = None,
    ) -> None:
        if client is not None and client_factory is not None:
            raise ValueError("Pass either 'client' or 'client_factory', not both.")
        if credential_id is not None and key_manager is None:
            raise CredentialError("key_manager is required when credential_id is specified.")
        if credential_id is None and client is None and client_factory is None:
            raise CredentialError(
                f"{type(self).__name__} requires credential_id with key_manager, or an injected client/client_factory."
            )

        self.config = config
        self._credential_id = credential_id
        self._key_manager = key_manager
        self._health_tracker = health_tracker
        self._quota_tracker = quota_tracker
        self._injected_client = client
        self._client_factory = client_factory
        self._log_path = Path(log_path) if log_path is not None else None
        self._lock = threading.Lock()
        self._call_logs: list[dict[str, Any]] = []

    def _append_log(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self._call_logs.append(copy.deepcopy(entry))
            if self._log_path is not None:
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(self._log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                try:
                    handle = os.fdopen(fd, "a", encoding="utf-8")
                except Exception:
                    os.close(fd)
                    raise
                with handle:
                    handle.write(json.dumps(entry, sort_keys=True) + "\n")
                    handle.flush()
                os.chmod(self._log_path, 0o600)

    def get_call_logs(self) -> list[dict[str, Any]]:
        """Return deep copies of recorded telemetry entries (never containing secrets or prompts)."""
        with self._lock:
            return copy.deepcopy(self._call_logs)

    def _resolve_runtime_credential(self) -> tuple[SecretValue | None, CredentialMetadata | None]:
        if self._credential_id is None:
            return None, None
        assert self._key_manager is not None
        meta = self._key_manager.get_credential_metadata(self._credential_id)
        if meta.provider != self.provider_name:
            raise AdapterCallError(
                ProviderErrorCategory.AUTH_ERROR,
                f"Credential {meta.credential_id!r} belongs to provider {meta.provider!r}, "
                f"expected {self.provider_name!r}.",
            )
        if not meta.enabled:
            raise AdapterCallError(
                ProviderErrorCategory.AUTH_ERROR,
                f"Credential {meta.provider}/{meta.alias} is disabled.",
            )
        if self._health_tracker is not None and not self._health_tracker.is_eligible(
            meta.credential_id, enabled=meta.enabled
        ):
            snap = self._health_tracker.get_snapshot(meta.credential_id)
            cat = (
                ProviderErrorCategory.RATE_LIMIT
                if snap.status == KeyHealthStatus.COOLDOWN
                else ProviderErrorCategory.AUTH_ERROR
            )
            raise AdapterCallError(
                cat,
                f"Credential {meta.provider}/{meta.alias} is ineligible (status={snap.status.value}).",
            )
        if self._quota_tracker is not None and not self._quota_tracker.is_domain_eligible(meta.quota_domain):
            raise AdapterCallError(
                ProviderErrorCategory.QUOTA_EXHAUSTED,
                f"Quota domain {meta.quota_domain!r} is currently exhausted.",
            )

        secret_box = self._key_manager.resolve_secret(
            meta.credential_id,
            caller=f"{self.provider_name}_adapter",
        )
        return secret_box, meta

    def _resolve_sdk_client(self, *, build_default_fn: Callable[[str], Any]) -> tuple[Any, SecretValue | None, CredentialMetadata | None]:
        secret_box, meta = self._resolve_runtime_credential()
        api_key = secret_box.get_secret_value() if secret_box is not None else None

        if self._injected_client is not None:
            return self._injected_client, secret_box, meta
        if self._client_factory is not None:
            return (
                _call_client_factory(self._client_factory, api_key=api_key, config=self.config),
                secret_box,
                meta,
            )
        if not api_key:
            raise AdapterCallError(
                ProviderErrorCategory.AUTH_ERROR,
                f"No resolved API key available to initialize {self.provider_name} SDK client.",
            )
        return build_default_fn(api_key), secret_box, meta

    def _record_trackers(
        self,
        *,
        ok: bool,
        meta: CredentialMetadata | None,
        error_category: ProviderErrorCategory | None,
        error_message: str | None,
    ) -> None:
        if meta is None:
            return
        if ok:
            if self._health_tracker is not None:
                self._health_tracker.record_success(meta.credential_id)
            return

        if error_category == ProviderErrorCategory.QUOTA_EXHAUSTED:
            if self._quota_tracker is not None:
                self._quota_tracker.mark_exhausted(meta.quota_domain, reason=error_message or "")
            if self._health_tracker is not None:
                self._health_tracker.record_failure(
                    meta.credential_id,
                    FailureCategory.QUOTA_EXHAUSTED,
                    reason=error_message or "",
                )
            return

        if self._health_tracker is None:
            return

        mapping = {
            ProviderErrorCategory.AUTH_ERROR: FailureCategory.AUTH_ERROR,
            ProviderErrorCategory.RATE_LIMIT: FailureCategory.RATE_LIMIT,
            ProviderErrorCategory.TRANSIENT_SERVER_ERROR: FailureCategory.TRANSIENT_SERVER_ERROR,
            ProviderErrorCategory.NETWORK_TIMEOUT: FailureCategory.NETWORK_TIMEOUT,
            ProviderErrorCategory.INVALID_MODEL: FailureCategory.INVALID_MODEL,
        }
        mapped = mapping.get(error_category)
        if mapped is not None:
            self._health_tracker.record_failure(meta.credential_id, mapped, reason=error_message or "")

    def _execute_chat_json(
        self,
        *,
        claim_id: str,
        agent_name: str,
        schema: dict[str, Any],
        prepare_schema_fn: Callable[[dict[str, Any]], PreparedProviderSchema],
        build_default_client_fn: Callable[[str], Any],
        invoke_client_fn: Callable[[Any, dict[str, Any]], tuple[str | None, int | None, int | None, int | None, str | None]],
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        total_tokens: int | None = None
        finish_reason: str | None = None
        stripped_keywords: tuple[str, ...] = ()
        meta: CredentialMetadata | None = None
        secret_box: SecretValue | None = None
        budget_fn = getattr(self.config, "resolve_max_completion_tokens", None)
        completion_budget: int | None = (
            int(budget_fn(agent_name))
            if callable(budget_fn)
            else getattr(self.config, "max_completion_tokens", getattr(self.config, "max_output_tokens", None))
        )

        try:
            prepared = prepare_schema_fn(schema)
            stripped_keywords = prepared.stripped_keywords
            sdk_client, secret_box, meta = self._resolve_sdk_client(build_default_fn=build_default_client_fn)
            extra_secrets = (secret_box.get_secret_value(),) if secret_box is not None else ()
            raw_text, prompt_tokens, completion_tokens, total_tokens, finish_reason = invoke_client_fn(
                sdk_client, prepared.wire_schema
            )
            if _is_truncated_finish_reason(finish_reason):
                raise AdapterCallError(
                    ProviderErrorCategory.INVALID_JSON,
                    f"{self.provider_name} response truncated due to completion token limit "
                    f"(finish_reason={finish_reason!r}, budget={completion_budget}); partial output rejected without parsing.",
                    outcome_certainty=OutcomeCertainty.DEFINITIVE_FAILURE,
                    extra_secrets=extra_secrets,
                )
            parsed = parse_and_validate_json(
                raw_text,
                schema=schema,
                provider=self.provider_name,
                extra_secrets=extra_secrets,
            )
        except Exception as exc:
            extra_secrets = (secret_box.get_secret_value(),) if secret_box is not None else ()
            error_cat, safe_msg = classify_provider_exception(exc, extra_secrets=extra_secrets)
            certainty = classify_outcome_certainty(exc, category=error_cat, message=safe_msg)
            truncated_flag = _is_truncated_finish_reason(finish_reason) or _is_truncation_exception_message(safe_msg)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            telemetry = build_telemetry_dict(
                provider=self.provider_name,
                model=self.config.model,
                claim_id=claim_id,
                agent_name=agent_name,
                credential_id=self._credential_id,
                duration_ms=elapsed_ms,
                success=False,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                finish_reason=finish_reason,
                error_category=error_cat.value,
                outcome_certainty=certainty.value,
                stripped_schema_keywords=stripped_keywords,
                completion_token_budget=completion_budget,
                truncated=truncated_flag,
            )
            self._append_log(
                build_call_log_entry(telemetry=telemetry, error_message=safe_msg, extra_secrets=extra_secrets)
            )
            self._record_trackers(
                ok=False,
                meta=meta,
                error_category=error_cat,
                error_message=safe_msg,
            )
            return {
                "ok": False,
                "error_type": error_cat.value,
                "error_message": safe_msg,
                "telemetry": telemetry,
            }

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        telemetry = build_telemetry_dict(
            provider=self.provider_name,
            model=self.config.model,
            claim_id=claim_id,
            agent_name=agent_name,
            credential_id=self._credential_id,
            duration_ms=elapsed_ms,
            success=True,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            finish_reason=finish_reason,
            error_category=None,
            stripped_schema_keywords=stripped_keywords,
            completion_token_budget=completion_budget,
            truncated=False,
        )
        self._append_log(build_call_log_entry(telemetry=telemetry))
        self._record_trackers(ok=True, meta=meta, error_category=None, error_message=None)
        return {
            "ok": True,
            "data": parsed,
            "telemetry": telemetry,
        }

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(provider={self.provider_name!r}, "
            f"model={getattr(self.config, 'model', None)!r}, "
            f"credential_id={self._credential_id!r})"
        )
