"""Configurable local Ollama API client with strict JSON schema validation and telemetry."""

from __future__ import annotations

import copy
import datetime as dt
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

import jsonschema


@dataclass(frozen=True)
class OllamaConfig:
    """Controlled runtime configuration for local Ollama qwen3:8b inference."""

    base_url: str = "http://localhost:11434"
    model: str = "qwen3:8b"
    temperature: float = 0.0
    top_p: float = 0.9
    num_ctx: int = 6144
    num_predict: int = 1024
    think: bool = False
    timeout_seconds: float = 45.0
    max_technical_retries: int = 1
    keep_alive: str = "15m"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class OllamaCallError(RuntimeError):
    """Structured error carrying failure classification for safe escalation."""

    def __init__(self, error_type: str, message: str) -> None:
        super().__init__(message)
        self.error_type = error_type
        self.message = message


TransportFn = Callable[[str, dict[str, Any], float], dict[str, Any]]


def _default_http_transport(url: str, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        if exc.code == 404 or "not found" in body.lower():
            raise OllamaCallError("model_unavailable", f"HTTP {exc.code}: {body or exc.reason}") from exc
        raise OllamaCallError("http_error", f"HTTP {exc.code}: {body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise OllamaCallError("timeout", f"Ollama request timed out after {timeout}s") from exc
        raise OllamaCallError("ollama_unavailable", f"Cannot reach Ollama at {url}: {exc.reason}") from exc
    except (TimeoutError, socket.timeout) as exc:
        raise OllamaCallError("timeout", f"Ollama request timed out after {timeout}s") from exc

    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise OllamaCallError("malformed_transport_json", f"Invalid JSON from Ollama HTTP response: {exc}") from exc


class OllamaClient:
    """Thread-safe local Ollama chat client with schema validation and append-only telemetry."""

    def __init__(
        self,
        config: OllamaConfig | None = None,
        *,
        log_path: str | Path | None = None,
        transport: TransportFn | None = None,
    ) -> None:
        self.config = config or OllamaConfig()
        self._log_path = Path(log_path) if log_path is not None else None
        self._transport = transport or _default_http_transport
        self._lock = threading.Lock()
        self._call_logs: list[dict[str, Any]] = []

    def check_availability(self) -> dict[str, Any]:
        """Verify local Ollama /api/tags reachability and configured model presence."""
        url = f"{self.config.base_url.rstrip('/')}/api/tags"
        try:
            with urllib.request.urlopen(url, timeout=5.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            return {"reachable": False, "model_present": False, "error": str(exc)}

        models = data.get("models", [])
        names = [m.get("name") for m in models]
        matched = next((m for m in models if m.get("name") == self.config.model), None)
        return {
            "reachable": True,
            "model_present": matched is not None,
            "available_models": names,
            "model_details": matched,
        }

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
                    handle.write(json.dumps(entry) + "\n")
                    handle.flush()
                os.chmod(self._log_path, 0o600)

    def get_call_logs(self) -> list[dict[str, Any]]:
        with self._lock:
            return copy.deepcopy(self._call_logs)

    def chat_json(
        self,
        *,
        claim_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
    ) -> dict[str, Any]:
        """Invoke /api/chat with structured JSON validation and bounded technical retries.

        Returns a result dictionary containing either:
          ``{"ok": True, "data": <validated dict>, "telemetry": {...}}``
        or:
          ``{"ok": False, "error_type": ..., "error_message": ..., "telemetry": {...}}``
        Never silently fabricates fallback domain values when Ollama fails.
        """
        url = f"{self.config.base_url.rstrip('/')}/api/chat"
        validator = jsonschema.Draft202012Validator(schema)

        max_attempts = 1 + max(0, int(self.config.max_technical_retries))
        last_error_type = "unknown_error"
        last_error_msg = "Unknown Ollama failure"
        total_latency_ms = 0.0
        attempts_used = 0
        retries_used = 0

        for attempt in range(1, max_attempts + 1):
            attempts_used = attempt
            is_retry = attempt > 1
            if is_retry:
                retries_used += 1

            payload: dict[str, Any] = {
                "model": self.config.model,
                "stream": False,
                "think": self.config.think,
                "keep_alive": self.config.keep_alive,
                "format": schema,
                "options": {
                    "temperature": self.config.temperature,
                    "top_p": self.config.top_p,
                    "num_ctx": self.config.num_ctx,
                    "num_predict": self.config.num_predict,
                },
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }

            t0 = time.perf_counter()
            prompt_tokens: int | None = None
            eval_tokens: int | None = None
            schema_valid = False
            error_type: str | None = None
            error_msg: str | None = None
            parsed: dict[str, Any] | None = None

            try:
                raw_resp = self._transport(url, payload, self.config.timeout_seconds)
                prompt_tokens = raw_resp.get("prompt_eval_count")
                eval_tokens = raw_resp.get("eval_count")
                content = (raw_resp.get("message") or {}).get("content")
                if not isinstance(content, str) or not content.strip():
                    raise OllamaCallError("empty_response", "Model returned empty message content")

                # Strip optional markdown code fences if a mock or model emits them
                clean = content.strip()
                if clean.startswith("```"):
                    lines = clean.splitlines()
                    if len(lines) >= 3 and lines[-1].strip().startswith("```"):
                        clean = "\n".join(lines[1:-1]).strip()

                try:
                    loaded = json.loads(clean)
                except json.JSONDecodeError as exc:
                    raise OllamaCallError("malformed_json", f"Malformed model JSON output: {exc}") from exc

                if not isinstance(loaded, dict):
                    raise OllamaCallError("schema_validation_failed", "Model JSON output must be an object")

                errors = list(validator.iter_errors(loaded))
                if errors:
                    raise OllamaCallError(
                        "schema_validation_failed",
                        f"Schema validation error on {errors[0].path or '<root>'}: {errors[0].message}",
                    )
                parsed = loaded
                schema_valid = True
            except OllamaCallError as exc:
                error_type = exc.error_type
                error_msg = exc.message
            except Exception as exc:
                error_type = "unexpected_error"
                error_msg = str(exc)

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            total_latency_ms = round(total_latency_ms + elapsed_ms, 2)

            log_entry = {
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "claim_id": claim_id,
                "agent_name": agent_name,
                "model": self.config.model,
                "attempt": attempt,
                "is_technical_retry": is_retry,
                "latency_ms": elapsed_ms,
                "prompt_eval_count": prompt_tokens,
                "eval_count": eval_tokens,
                "schema_valid": schema_valid,
                "error_type": error_type,
                "error_message": error_msg,
            }
            self._append_log(log_entry)

            if parsed is not None:
                return {
                    "ok": True,
                    "data": parsed,
                    "telemetry": {
                        "attempts": attempts_used,
                        "technical_retries": retries_used,
                        "total_latency_ms": total_latency_ms,
                        "prompt_eval_count": prompt_tokens,
                        "eval_count": eval_tokens,
                    },
                }

            last_error_type = error_type or "unknown_error"
            last_error_msg = error_msg or "Unknown error"

            # Do not retry hard unavailability errors
            if last_error_type in ("ollama_unavailable", "model_unavailable"):
                break

        return {
            "ok": False,
            "error_type": last_error_type,
            "error_message": last_error_msg,
            "telemetry": {
                "attempts": attempts_used,
                "technical_retries": retries_used,
                "total_latency_ms": total_latency_ms,
                "prompt_eval_count": None,
                "eval_count": None,
            },
        }
