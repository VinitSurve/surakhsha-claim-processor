"""Groq structured JSON adapter implementing StructuredJsonClient."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from suraksha_claim_processor.llm.credentials.health import KeyHealthTracker
from suraksha_claim_processor.llm.credentials.manager import APIKeyManager
from suraksha_claim_processor.llm.credentials.quotas import QuotaDomainTracker
from suraksha_claim_processor.llm.providers._base import BaseCloudJsonAdapter
from suraksha_claim_processor.llm.providers.errors import (
    AdapterCallError,
    ProviderErrorCategory,
    classify_provider_exception,
)
from suraksha_claim_processor.llm.providers.schema_adapter import prepare_groq_json_schema
from suraksha_claim_processor.llm.providers.telemetry import (
    extract_groq_usage_and_finish_reason,
    sanitize_groq_schema_name,
)


@dataclass(frozen=True)
class GroqConfig:
    """Configuration for Groq Cloud structured JSON completions."""

    model: str = "openai/gpt-oss-120b"
    temperature: float = 0.0
    top_p: float = 0.9
    max_completion_tokens: int = 1024
    timeout_seconds: float = 45.0
    strict_schema: bool = True
    base_url: str | None = None


def _import_groq_sdk() -> Any:
    try:
        import groq
    except ImportError as exc:
        raise AdapterCallError(
            ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR,
            f"groq SDK is not installed ({exc}). Install with 'uv sync --extra groq'.",
        ) from None
    return groq


class GroqJsonAdapter(BaseCloudJsonAdapter):
    """Groq structured JSON adapter backed by official ``groq`` SDK and ``APIKeyManager``."""

    provider_name: str = "groq"

    def __init__(
        self,
        config: GroqConfig | None = None,
        *,
        credential_id: str | None = None,
        key_manager: APIKeyManager | None = None,
        health_tracker: KeyHealthTracker | None = None,
        quota_tracker: QuotaDomainTracker | None = None,
        client: Any = None,
        client_factory: Callable[..., Any] | None = None,
        log_path: str | Path | None = None,
    ) -> None:
        super().__init__(
            config=config or GroqConfig(),
            credential_id=credential_id,
            key_manager=key_manager,
            health_tracker=health_tracker,
            quota_tracker=quota_tracker,
            client=client,
            client_factory=client_factory,
            log_path=log_path,
        )

    def _build_default_client(self, api_key: str) -> Any:
        groq = _import_groq_sdk()
        kwargs: dict[str, Any] = {
            "api_key": api_key,
            "timeout": float(self.config.timeout_seconds),
            "max_retries": 0,
        }
        if self.config.base_url:
            kwargs["base_url"] = self.config.base_url
        return groq.Groq(**kwargs)

    def check_availability(self) -> dict[str, Any]:
        """Inspect credential eligibility and configured Groq model availability cleanly."""
        secret_box = None
        try:
            sdk_client, secret_box, _ = self._resolve_sdk_client(build_default_fn=self._build_default_client)
            model_info = sdk_client.models.retrieve(self.config.model)
            return {
                "reachable": True,
                "provider": self.provider_name,
                "model": self.config.model,
                "model_present": model_info is not None,
            }
        except Exception as exc:
            extra = (secret_box.get_secret_value(),) if secret_box is not None else ()
            err_cat, safe_msg = classify_provider_exception(exc, extra_secrets=extra)
            return {
                "reachable": False,
                "provider": self.provider_name,
                "model": self.config.model,
                "model_present": False,
                "error_category": err_cat.value,
                "error": safe_msg,
            }

    def chat_json(
        self,
        *,
        claim_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute one Groq structured JSON completion and validate against Draft 2020-12 schema."""

        def _invoke(
            sdk_client: Any,
            wire_schema: dict[str, Any],
        ) -> tuple[str | None, int | None, int | None, int | None, str | None]:
            response_format = {
                "type": "json_schema",
                "json_schema": {
                    "name": sanitize_groq_schema_name(agent_name),
                    "strict": self.config.strict_schema,
                    "schema": wire_schema,
                },
            }
            completion = sdk_client.chat.completions.create(
                model=self.config.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=self.config.temperature,
                top_p=self.config.top_p,
                max_completion_tokens=self.config.max_completion_tokens,
                response_format=response_format,
                timeout=float(self.config.timeout_seconds),
            )
            prompt_tok, comp_tok, total_tok, finish_reason = extract_groq_usage_and_finish_reason(completion)
            choices = getattr(completion, "choices", None) or []
            raw_text: str | None = None
            if choices:
                msg = getattr(choices[0], "message", None)
                raw_text = getattr(msg, "content", None)
            return raw_text, prompt_tok, comp_tok, total_tok, finish_reason

        return self._execute_chat_json(
            claim_id=claim_id,
            agent_name=agent_name,
            schema=schema,
            prepare_schema_fn=lambda sch: prepare_groq_json_schema(sch, strict=self.config.strict_schema),
            build_default_client_fn=self._build_default_client,
            invoke_client_fn=_invoke,
        )
