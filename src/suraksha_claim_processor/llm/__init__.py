"""Provider-neutral LLM interfaces, routing, privacy gates, and provider adapters for Suraksha."""

from suraksha_claim_processor.llm.fallback import (
    FallbackAction,
    FallbackDecision,
    MacMemoryCheckResult,
    evaluate_failure_policy,
    evaluate_local_ollama_memory,
    normalize_error_category,
    normalize_outcome_certainty,
)
from suraksha_claim_processor.llm.providers.errors import OutcomeCertainty, classify_outcome_certainty
from suraksha_claim_processor.llm.privacy import (
    CloudDataClassification,
    CloudPrivacyPolicy,
    PrivacyDecision,
    PrivacyRequestContext,
    evaluate_cloud_privacy,
)
from suraksha_claim_processor.llm.protocol import StructuredJsonClient
from suraksha_claim_processor.llm.registry import (
    SUPPORTED_ROUTED_PROVIDERS,
    ProviderRegistration,
    ProviderRegistry,
)
from suraksha_claim_processor.llm.routed_client import RoutedLLMClient
from suraksha_claim_processor.llm.routing import ProviderRouteConfig, RouterConfig
from suraksha_claim_processor.llm.routing_telemetry import RoutingAuditEvent, RoutingTelemetryRecorder

__all__ = [
    "CloudDataClassification",
    "CloudPrivacyPolicy",
    "FallbackAction",
    "FallbackDecision",
    "MacMemoryCheckResult",
    "OutcomeCertainty",
    "PrivacyDecision",
    "PrivacyRequestContext",
    "ProviderRegistration",
    "ProviderRegistry",
    "ProviderRouteConfig",
    "RoutedLLMClient",
    "RouterConfig",
    "RoutingAuditEvent",
    "RoutingTelemetryRecorder",
    "SUPPORTED_ROUTED_PROVIDERS",
    "StructuredJsonClient",
    "classify_outcome_certainty",
    "evaluate_cloud_privacy",
    "evaluate_failure_policy",
    "evaluate_local_ollama_memory",
    "normalize_error_category",
    "normalize_outcome_certainty",
]
