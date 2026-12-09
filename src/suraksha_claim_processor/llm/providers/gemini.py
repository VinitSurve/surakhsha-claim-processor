"""Google Gemini structured JSON adapter implementing StructuredJsonClient."""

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
from suraksha_claim_processor.llm.providers.schema_adapter import prepare_gemini_json_schema
from suraksha_claim_processor.llm.providers.telemetry import (
    extract_gemini_usage_and_finish_reason,
)


@dataclass(frozen=True)
class GeminiConfig:
    """Configuration for Google Gemini structured JSON calls."""

    model: str = "gemini-3.8-flash"
    temperature: float = 0.0
    top_p: float = 0.9
    max_output_tokens: int = 1024
    timeout_seconds: float = 45.0
    api_version: str | None = None


def _import_gemini_sdk() -> tuple[Any, Any]:
    try:
        from google import genai
        from google.genai import types
    except ImportError as exc:
        raise AdapterCallError(
            ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR,
            f"google-genai SDK is not installed ({exc}). Install with 'uv sync --extra gemini'.",
        ) from None
    return genai, types


class GeminiJsonAdapter(BaseCloudJsonAdapter):
    """Gemini structured JSON adapter backed by official ``google-genai`` SDK and ``APIKeyManager``."""

    provider_name: str = "gemini"

    def __init__(
        self,
        config: GeminiConfig | None = None,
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
            config=config or GeminiConfig(),
            credential_id=credential_id,
            key_manager=key_manager,
            health_tracker=health_tracker,
            quota_tracker=quota_tracker,
            client=client,
            client_factory=client_factory,
            log_path=log_path,
        )

    def _build_default_client(self, api_key: str) -> Any:
        genai, types = _import_gemini_sdk()
        timeout_ms = max(1, int(round(float(self.config.timeout_seconds) * 1000.0)))
        http_kwargs: dict[str, Any] = {
            "timeout": timeout_ms,
            "retry_options": types.HttpRetryOptions(attempts=1),
        }
        if self.config.api_version:
            http_kwargs["api_version"] = self.config.api_version
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(**http_kwargs),
        )

    def _build_generate_config(self, *, system_prompt: str, wire_schema: dict[str, Any]) -> Any:
        try:
            from google.genai import types

            return types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=self.config.temperature,
                top_p=self.config.top_p,
                max_output_tokens=self.config.max_output_tokens,
                response_mime_type="application/json",
                response_json_schema=wire_schema,
            )
        except ImportError:
            return {
                "system_instruction": system_prompt,
                "temperature": self.config.temperature,
                "top_p": self.config.top_p,
                "max_output_tokens": self.config.max_output_tokens,
                "response_mime_type": "application/json",
                "response_json_schema": wire_schema,
            }

    def check_availability(self) -> dict[str, Any]:
        """Inspect credential eligibility and configured Gemini model availability cleanly."""
        secret_box = None
        try:
            sdk_client, secret_box, _ = self._resolve_sdk_client(build_default_fn=self._build_default_client)
            model_info = sdk_client.models.get(model=self.config.model)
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
        """Execute one Gemini structured JSON generation and validate against Draft 2020-12 schema."""

        def _invoke(
            sdk_client: Any,
            wire_schema: dict[str, Any],
        ) -> tuple[str | None, int | None, int | None, int | None, str | None]:
            gen_config = self._build_generate_config(
                system_prompt=system_prompt,
                wire_schema=wire_schema,
            )
            response = sdk_client.models.generate_content(
                model=self.config.model,
                contents=user_prompt,
                config=gen_config,
            )
            prompt_tok, comp_tok, total_tok, finish_reason = extract_gemini_usage_and_finish_reason(response)
            raw_text = getattr(response, "text", None)
            if raw_text is None:
                candidates = getattr(response, "candidates", None) or []
                if candidates:
                    content = getattr(candidates[0], "content", None)
                    parts = getattr(content, "parts", None) or []
                    if parts:
                        raw_text = getattr(parts[0], "text", None)
            return raw_text, prompt_tok, comp_tok, total_tok, finish_reason

        return self._execute_chat_json(
            claim_id=claim_id,
            agent_name=agent_name,
            schema=schema,
            prepare_schema_fn=prepare_gemini_json_schema,
            build_default_client_fn=self._build_default_client,
            invoke_client_fn=_invoke,
        )
