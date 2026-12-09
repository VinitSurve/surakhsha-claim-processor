"""Provider registry holding validated StructuredJsonClient adapters without secrets or live calls."""

from __future__ import annotations

import inspect
import threading
from dataclasses import dataclass
from typing import Any, Callable

from suraksha_claim_processor.llm.credentials.errors import CredentialError
from suraksha_claim_processor.llm.credentials.manager import APIKeyManager
from suraksha_claim_processor.llm.protocol import StructuredJsonClient

SUPPORTED_ROUTED_PROVIDERS: frozenset[str] = frozenset({"gemini", "groq", "ollama"})


def validate_routed_provider_name(provider: str) -> str:
    """Validate and normalize a supported router provider identifier."""
    if not isinstance(provider, str) or provider != provider.strip():
        raise ValueError("Provider identifier must be a non-empty normalized string.")
    norm = provider.lower()
    if norm not in SUPPORTED_ROUTED_PROVIDERS:
        raise ValueError(
            f"Unsupported provider {provider!r}; expected one of {sorted(SUPPORTED_ROUTED_PROVIDERS)}."
        )
    return norm


@dataclass
class ProviderRegistration:
    """Non-secret metadata and adapter/factory handles for one registered provider."""

    provider: str
    enabled: bool = True
    adapter: StructuredJsonClient | None = None
    adapter_factory: Callable[..., StructuredJsonClient] | None = None
    default_model: str | None = None
    default_timeout_seconds: float | None = None


def _build_default_cloud_adapter(
    *,
    provider: str,
    credential_id: str,
    key_manager: APIKeyManager,
    model: str | None = None,
    timeout_seconds: float | None = None,
) -> StructuredJsonClient:
    if provider == "gemini":
        from suraksha_claim_processor.llm.providers.gemini import GeminiConfig, GeminiJsonAdapter

        base = GeminiConfig()
        cfg = GeminiConfig(
            model=model or base.model,
            timeout_seconds=float(timeout_seconds) if timeout_seconds is not None else base.timeout_seconds,
        )
        return GeminiJsonAdapter(cfg, credential_id=credential_id, key_manager=key_manager)

    if provider == "groq":
        from suraksha_claim_processor.llm.providers.groq import GroqConfig, GroqJsonAdapter

        base = GroqConfig()
        cfg = GroqConfig(
            model=model or base.model,
            timeout_seconds=float(timeout_seconds) if timeout_seconds is not None else base.timeout_seconds,
        )
        return GroqJsonAdapter(cfg, credential_id=credential_id, key_manager=key_manager)

    raise ValueError(f"Default credential adapter builder does not support provider {provider!r}.")


class ProviderRegistry:
    """Thread-safe registry managing provider adapters without triggering model loads or API calls."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[str, ProviderRegistration] = {}
        self._credential_adapter_cache: dict[tuple[str, str, str | None, float | None], StructuredJsonClient] = {}

    def register(
        self,
        provider: str,
        adapter: StructuredJsonClient | None = None,
        *,
        adapter_factory: Callable[..., StructuredJsonClient] | None = None,
        enabled: bool = True,
        model: str | None = None,
        timeout_seconds: float | None = None,
        replace: bool = False,
    ) -> ProviderRegistration:
        """Register a StructuredJsonClient adapter and/or lazy credential-adapter factory."""
        norm = validate_routed_provider_name(provider)
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a bool.")
        if adapter is None and adapter_factory is None:
            raise ValueError(f"Provider {norm!r} requires either an adapter or an adapter_factory.")
        if adapter is not None and not isinstance(adapter, StructuredJsonClient):
            raise TypeError(
                f"Registered adapter for {norm!r} must satisfy StructuredJsonClient protocol."
            )
        if adapter_factory is not None and not callable(adapter_factory):
            raise TypeError(f"adapter_factory for {norm!r} must be callable.")
        if timeout_seconds is not None and float(timeout_seconds) <= 0:
            raise ValueError("timeout_seconds must be > 0.")

        reg = ProviderRegistration(
            provider=norm,
            enabled=enabled,
            adapter=adapter,
            adapter_factory=adapter_factory,
            default_model=model,
            default_timeout_seconds=float(timeout_seconds) if timeout_seconds is not None else None,
        )
        with self._lock:
            if norm in self._entries and not replace:
                raise ValueError(
                    f"Provider {norm!r} is already registered. Pass replace=True to overwrite."
                )
            self._entries[norm] = reg
            if replace:
                for key in list(self._credential_adapter_cache.keys()):
                    if key[0] == norm:
                        self._credential_adapter_cache.pop(key, None)
        return reg

    def get(self, provider: str) -> ProviderRegistration:
        """Retrieve a provider registration without invoking external health or inference calls."""
        norm = validate_routed_provider_name(provider)
        with self._lock:
            reg = self._entries.get(norm)
            if reg is None:
                raise KeyError(f"Provider {norm!r} is not registered.")
            return reg

    def is_registered(self, provider: str) -> bool:
        norm = validate_routed_provider_name(provider)
        with self._lock:
            return norm in self._entries

    def list_providers(self, *, include_disabled: bool = True) -> list[str]:
        with self._lock:
            return sorted(
                name
                for name, reg in self._entries.items()
                if include_disabled or reg.enabled
            )

    def set_enabled(self, provider: str, enabled: bool) -> ProviderRegistration:
        norm = validate_routed_provider_name(provider)
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a bool.")
        with self._lock:
            reg = self._entries.get(norm)
            if reg is None:
                raise KeyError(f"Provider {norm!r} is not registered.")
            reg.enabled = enabled
            return reg

    def get_static_adapter(self, provider: str) -> StructuredJsonClient | None:
        return self.get(provider).adapter

    def get_or_build_credential_adapter(
        self,
        provider: str,
        *,
        credential_id: str,
        key_manager: APIKeyManager,
        model: str | None = None,
        timeout_seconds: float | None = None,
    ) -> StructuredJsonClient:
        """Return a cached adapter bound to ``credential_id`` without duplicating client instances."""
        norm = validate_routed_provider_name(provider)
        reg = self.get(norm)
        eff_model = model or reg.default_model
        eff_timeout = float(timeout_seconds) if timeout_seconds is not None else reg.default_timeout_seconds
        cache_key = (norm, credential_id, eff_model, eff_timeout)

        with self._lock:
            cached = self._credential_adapter_cache.get(cache_key)
            if cached is not None:
                return cached

        if reg.adapter_factory is not None:
            built = self._call_factory(
                reg.adapter_factory,
                credential_id=credential_id,
                key_manager=key_manager,
                model=eff_model,
                timeout_seconds=eff_timeout,
            )
            if not isinstance(built, StructuredJsonClient):
                raise TypeError(f"adapter_factory for {norm!r} returned non-StructuredJsonClient object.")
        elif reg.adapter is not None and getattr(reg.adapter, "_credential_id", None) == credential_id:
            built = reg.adapter
        elif reg.adapter is not None and getattr(reg.adapter, "_injected_client", None) is None and getattr(reg.adapter, "_client_factory", None) is None:
            # Pure mock protocol adapter without SDK hooks: reuse directly cleanly
            if hasattr(reg.adapter, "_key_manager"):
                # BaseCloudJsonAdapter with no injected client/factory needs default SDK build per credential_id
                built = _build_default_cloud_adapter(
                    provider=norm,
                    credential_id=credential_id,
                    key_manager=key_manager,
                    model=eff_model,
                    timeout_seconds=eff_timeout,
                )
            else:
                built = reg.adapter
        elif reg.adapter is not None:
            # Adapter already has an injected client/client_factory for testing
            injected_client = getattr(reg.adapter, "_injected_client", None)
            injected_factory = getattr(reg.adapter, "_client_factory", None)
            if injected_client is None and injected_factory is None:
                built = reg.adapter
            elif norm == "gemini":
                from suraksha_claim_processor.llm.providers.gemini import GeminiConfig, GeminiJsonAdapter

                base_cfg = reg.adapter.config
                cfg = GeminiConfig(
                    model=eff_model or base_cfg.model,
                    temperature=base_cfg.temperature,
                    top_p=base_cfg.top_p,
                    max_output_tokens=base_cfg.max_output_tokens,
                    timeout_seconds=eff_timeout if eff_timeout is not None else base_cfg.timeout_seconds,
                    api_version=base_cfg.api_version,
                )
                built = GeminiJsonAdapter(
                    cfg,
                    credential_id=credential_id,
                    key_manager=key_manager,
                    client=injected_client,
                    client_factory=injected_factory,
                )
            elif norm == "groq":
                from suraksha_claim_processor.llm.providers.groq import GroqConfig, GroqJsonAdapter

                base_cfg = reg.adapter.config
                cfg = GroqConfig(
                    model=eff_model or base_cfg.model,
                    temperature=base_cfg.temperature,
                    top_p=base_cfg.top_p,
                    max_completion_tokens=base_cfg.max_completion_tokens,
                    agent_max_completion_tokens=base_cfg.agent_max_completion_tokens,
                    timeout_seconds=eff_timeout if eff_timeout is not None else base_cfg.timeout_seconds,
                    strict_schema=base_cfg.strict_schema,
                    base_url=base_cfg.base_url,
                )
                built = GroqJsonAdapter(
                    cfg,
                    credential_id=credential_id,
                    key_manager=key_manager,
                    client=injected_client,
                    client_factory=injected_factory,
                )
            else:
                built = reg.adapter
        else:
            built = _build_default_cloud_adapter(
                provider=norm,
                credential_id=credential_id,
                key_manager=key_manager,
                model=eff_model,
                timeout_seconds=eff_timeout,
            )

        with self._lock:
            existing = self._credential_adapter_cache.get(cache_key)
            if existing is not None:
                return existing
            self._credential_adapter_cache[cache_key] = built
            return built

    @staticmethod
    def _call_factory(
        factory: Callable[..., StructuredJsonClient],
        *,
        credential_id: str,
        key_manager: APIKeyManager,
        model: str | None,
        timeout_seconds: float | None,
    ) -> StructuredJsonClient:
        sig = inspect.signature(factory)
        params = sig.parameters
        accepts_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        kwargs: dict[str, Any] = {}
        if accepts_kw or "credential_id" in params:
            kwargs["credential_id"] = credential_id
        if accepts_kw or "key_manager" in params:
            kwargs["key_manager"] = key_manager
        if accepts_kw or "model" in params:
            kwargs["model"] = model
        if accepts_kw or "timeout_seconds" in params:
            kwargs["timeout_seconds"] = timeout_seconds
        return factory(**kwargs)

    def __repr__(self) -> str:
        with self._lock:
            items = [(k, self._entries[k].enabled) for k in sorted(self._entries.keys())]
        return f"ProviderRegistry(providers={items!r})"
