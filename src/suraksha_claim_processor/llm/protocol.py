"""Provider-neutral protocol for structured JSON inference clients."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class StructuredJsonClient(Protocol):
    """Protocol implemented by LLM provider adapters used across Suraksha agents.

    All adapters preserve the standardized return envelope expected by
    ``QwenPlannerAgent``, specialized Qwen extraction/validation agents, and
    ``AgentOrchestrator``:

    - Success: ``{"ok": True, "data": <dict>, "telemetry": {...}}``
    - Failure: ``{"ok": False, "error_type": <str>, "error_message": <str>, "telemetry": {...}}``
    """

    def check_availability(self) -> dict[str, Any]:
        """Inspect backend connectivity and configured model availability."""
        ...

    def get_call_logs(self) -> list[dict[str, Any]]:
        """Return deep-copied per-attempt telemetry records captured by the client."""
        ...

    def chat_json(
        self,
        *,
        claim_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        """Execute structured JSON inference validated against ``schema``."""
        ...
