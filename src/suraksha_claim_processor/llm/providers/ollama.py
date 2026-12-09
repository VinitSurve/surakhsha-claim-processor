"""Ollama adapter implementing the provider-neutral StructuredJsonClient protocol."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from suraksha_claim_processor.llm_client import OllamaClient, OllamaConfig, TransportFn


class OllamaJsonAdapter:
    """Adapter wrapping ``OllamaClient`` under ``StructuredJsonClient``.

    Delegates availability checks, HTTP transport injection, bounded technical
    retries, local Draft 2020-12 JSON Schema validation, error classification,
    and call logging to the existing ``OllamaClient`` without altering defaults.
    """

    provider_name: str = "ollama"

    def __init__(
        self,
        config: OllamaConfig | None = None,
        *,
        log_path: str | Path | None = None,
        transport: TransportFn | None = None,
        client: OllamaClient | None = None,
    ) -> None:
        if client is not None and any(x is not None for x in (config, log_path, transport)):
            raise ValueError("Pass either 'client' or (config, log_path, transport), not both.")
        self._client = client or OllamaClient(
            config=config,
            log_path=log_path,
            transport=transport,
        )

    @property
    def config(self) -> OllamaConfig:
        """Expose wrapped ``OllamaConfig`` for memory lifecycle callers."""
        return self._client.config

    @property
    def client(self) -> OllamaClient:
        """Expose underlying ``OllamaClient`` instance."""
        return self._client

    def check_availability(self) -> dict[str, Any]:
        """Delegate local Ollama reachability and model check."""
        return self._client.check_availability()

    def get_call_logs(self) -> list[dict[str, Any]]:
        """Delegate deep-copied call telemetry log retrieval."""
        return self._client.get_call_logs()

    def chat_json(
        self,
        *,
        claim_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        """Delegate structured JSON inference to the wrapped ``OllamaClient``."""
        return self._client.chat_json(
            claim_id=claim_id,
            agent_name=agent_name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=schema,
        )
