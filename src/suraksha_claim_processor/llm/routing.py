"""Deterministic, non-secret routing configuration for Gemini, Groq, and local Ollama."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from suraksha_claim_processor.llm.credentials.errors import CredentialError, looks_like_raw_secret
from suraksha_claim_processor.llm.credentials.models import FORBIDDEN_METADATA_KEYS
from suraksha_claim_processor.llm.privacy import CloudPrivacyPolicy
from suraksha_claim_processor.llm.registry import validate_routed_provider_name


def _assert_no_secret_fields(payload: Any) -> None:
    if isinstance(payload, Mapping):
        for k, v in payload.items():
            if str(k).strip().lower() in FORBIDDEN_METADATA_KEYS:
                raise CredentialError(f"Secret field {k!r} is forbidden in routing configuration.")
            _assert_no_secret_fields(v)
    elif isinstance(payload, list):
        for item in payload:
            _assert_no_secret_fields(item)
    elif isinstance(payload, str) and looks_like_raw_secret(payload):
        raise CredentialError("Raw secret values are forbidden in routing configuration; use credential IDs/aliases.")


@dataclass(frozen=True)
class ProviderRouteConfig:
    """Explicit per-provider routing constraints (references/IDs only, never secrets)."""

    provider: str
    enabled: bool = True
    model: str | None = None
    credential_ids: tuple[str, ...] = ()
    timeout_seconds: float | None = None
    max_key_attempts: int | None = None

    def __post_init__(self) -> None:
        norm = validate_routed_provider_name(self.provider)
        object.__setattr__(self, "provider", norm)
        if not isinstance(self.enabled, bool):
            raise ValueError("ProviderRouteConfig.enabled must be a bool.")
        if self.model is not None and (not isinstance(self.model, str) or not self.model.strip()):
            raise ValueError("ProviderRouteConfig.model cannot be blank.")
        if self.timeout_seconds is not None and float(self.timeout_seconds) <= 0:
            raise ValueError("ProviderRouteConfig.timeout_seconds must be > 0.")
        if self.max_key_attempts is not None:
            if isinstance(self.max_key_attempts, bool) or self.max_key_attempts < 1:
                raise ValueError("ProviderRouteConfig.max_key_attempts must be >= 1 when specified.")

        cleaned_ids: list[str] = []
        for cid in self.credential_ids:
            if not isinstance(cid, str) or not cid.strip() or looks_like_raw_secret(cid):
                raise CredentialError("credential_ids must contain non-empty non-secret credential IDs or aliases.")
            cleaned_ids.append(cid.strip())
        object.__setattr__(self, "credential_ids", tuple(cleaned_ids))


@dataclass(frozen=True)
class RouterConfig:
    """Deterministic multi-provider, privacy-gated router configuration."""

    primary_provider: str = "ollama"
    fallback_providers: tuple[str, ...] = ()
    routes: dict[str, ProviderRouteConfig] = field(default_factory=dict)
    max_provider_attempts: int = 3
    max_total_attempts: int = 6
    allow_ambiguous_failover: bool = False
    privacy_policy: CloudPrivacyPolicy = field(default_factory=CloudPrivacyPolicy)

    def __post_init__(self) -> None:
        primary = validate_routed_provider_name(self.primary_provider)
        fallbacks = tuple(validate_routed_provider_name(p) for p in self.fallback_providers)
        if isinstance(self.max_provider_attempts, bool) or self.max_provider_attempts < 1:
            raise ValueError("max_provider_attempts must be >= 1.")
        if isinstance(self.max_total_attempts, bool) or self.max_total_attempts < 1:
            raise ValueError("max_total_attempts must be >= 1.")
        if not isinstance(self.allow_ambiguous_failover, bool):
            raise ValueError("allow_ambiguous_failover must be a bool.")
        if not isinstance(self.privacy_policy, CloudPrivacyPolicy):
            raise ValueError("privacy_policy must be a CloudPrivacyPolicy instance.")

        normalized_routes: dict[str, ProviderRouteConfig] = {}
        for k, route in self.routes.items():
            norm_k = validate_routed_provider_name(k)
            if route.provider != norm_k:
                raise ValueError(f"Route key {norm_k!r} mismatches ProviderRouteConfig.provider {route.provider!r}.")
            normalized_routes[norm_k] = route

        object.__setattr__(self, "primary_provider", primary)
        object.__setattr__(self, "fallback_providers", fallbacks)
        object.__setattr__(self, "routes", normalized_routes)

    def ordered_providers(self) -> tuple[str, ...]:
        """Return deterministic deduplicated order: [primary_provider, *fallback_providers]."""
        ordered: list[str] = []
        for provider in (self.primary_provider, *self.fallback_providers):
            if provider not in ordered:
                ordered.append(provider)
        return tuple(ordered)

    def get_route(self, provider: str) -> ProviderRouteConfig:
        norm = validate_routed_provider_name(provider)
        return self.routes.get(norm, ProviderRouteConfig(provider=norm))

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> RouterConfig:
        """Load non-secret routing configuration cleanly while rejecting embedded secrets."""
        _assert_no_secret_fields(payload)
        raw_routes = payload.get("routes") or {}
        if not isinstance(raw_routes, Mapping):
            raise ValueError("routes must be a mapping keyed by provider.")
        parsed_routes: dict[str, ProviderRouteConfig] = {}
        for prov_key, raw_cfg in raw_routes.items():
            if not isinstance(raw_cfg, Mapping):
                raise ValueError(f"Route entry for {prov_key!r} must be a mapping.")
            raw_max_key = raw_cfg.get("max_key_attempts")
            parsed_routes[str(prov_key)] = ProviderRouteConfig(
                provider=str(raw_cfg.get("provider", prov_key)),
                enabled=bool(raw_cfg.get("enabled", True)),
                model=raw_cfg.get("model"),
                credential_ids=tuple(raw_cfg.get("credential_ids") or ()),
                timeout_seconds=raw_cfg.get("timeout_seconds"),
                max_key_attempts=int(raw_max_key) if raw_max_key is not None else None,
            )

        return cls(
            primary_provider=str(payload.get("primary_provider", "ollama")),
            fallback_providers=tuple(payload.get("fallback_providers") or ()),
            routes=parsed_routes,
            max_provider_attempts=int(payload.get("max_provider_attempts", 3)),
            max_total_attempts=int(payload.get("max_total_attempts", 6)),
            allow_ambiguous_failover=bool(payload.get("allow_ambiguous_failover", False)),
            privacy_policy=CloudPrivacyPolicy.from_dict(payload.get("privacy_policy")),
        )
