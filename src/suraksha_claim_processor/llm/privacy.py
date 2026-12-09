"""Fail-closed cloud data privacy policy and explicit authorization evaluation."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping


_NON_HUMAN_AUTHORIZATION_TOKENS: tuple[str, ...] = (
    "AUTO",
    "SYSTEM",
    "BOT",
    "LLM",
    "AI",
    "EXECUTOR",
    "PIPELINE",
    "AGENT",
)


def _is_non_human_authorizer(actor: str) -> bool:
    upper = actor.strip().upper()
    return any(tok == upper or upper.startswith(tok + "-") or upper.startswith(tok + "_") for tok in _NON_HUMAN_AUTHORIZATION_TOKENS)


class CloudDataClassification(str, Enum):
    """Explicit sensitivity classification governing whether cloud inference is permitted."""

    SENSITIVE_HEALTH_CLAIM = "sensitive_health_claim"
    SYNTHETIC_NON_SENSITIVE = "synthetic_non_sensitive"


@dataclass(frozen=True)
class CloudPrivacyPolicy:
    """Typed router privacy policy defaulting to local-only for health insurance claims."""

    cloud_routing_enabled: bool = False
    local_only: bool = True
    allow_sensitive_claim_cloud: bool = False
    allow_synthetic_non_sensitive_cloud: bool = False

    def __post_init__(self) -> None:
        for attr in (
            "cloud_routing_enabled",
            "local_only",
            "allow_sensitive_claim_cloud",
            "allow_synthetic_non_sensitive_cloud",
        ):
            if not isinstance(getattr(self, attr), bool):
                raise ValueError(f"CloudPrivacyPolicy.{attr} must be a bool.")

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any] | None) -> CloudPrivacyPolicy:
        if payload is None:
            return cls()
        if not isinstance(payload, Mapping):
            raise ValueError("privacy_policy configuration must be a mapping.")
        return cls(
            cloud_routing_enabled=bool(payload.get("cloud_routing_enabled", False)),
            local_only=bool(payload.get("local_only", True)),
            allow_sensitive_claim_cloud=bool(payload.get("allow_sensitive_claim_cloud", False)),
            allow_synthetic_non_sensitive_cloud=bool(payload.get("allow_synthetic_non_sensitive_cloud", False)),
        )


@dataclass(frozen=True)
class PrivacyRequestContext:
    """Caller-asserted application authorization context for cloud routing decisions.

    IMPORTANT LIMITATION: ``authorized_by`` and ``reason`` represent caller-asserted
    application metadata, NOT independently authenticated user identity, RBAC lookup,
    or verifiable patient consent. Production cloud deployments require external IdP,
    RBAC, and consent verification before constructing sensitive cloud contexts.
    """

    data_classification: CloudDataClassification = CloudDataClassification.SENSITIVE_HEALTH_CLAIM
    cloud_authorized: bool = False
    authorized_by: str | None = None
    reason: str = "default_local_only"

    def __post_init__(self) -> None:
        if not isinstance(self.data_classification, CloudDataClassification):
            raise ValueError("data_classification must be a CloudDataClassification enum.")
        if not isinstance(self.cloud_authorized, bool):
            raise ValueError("cloud_authorized must be a bool.")

    @classmethod
    def sensitive_local_only(cls, *, reason: str = "sensitive_health_claim_local_only") -> PrivacyRequestContext:
        """Default fail-closed context permitting local inference only."""
        return cls(
            data_classification=CloudDataClassification.SENSITIVE_HEALTH_CLAIM,
            cloud_authorized=False,
            authorized_by=None,
            reason=reason,
        )

    @classmethod
    def authorized_sensitive_cloud(cls, *, authorized_by: str, reason: str) -> PrivacyRequestContext:
        """Create a caller-asserted sensitive cloud authorization context.

        Rejects blank or automated/non-human identifiers, while noting that
        production callers must bind authenticated IdP/RBAC identity externally.
        """
        if not isinstance(authorized_by, str) or not authorized_by.strip():
            raise ValueError("authorized_by cannot be empty when authorizing sensitive cloud routing.")
        if _is_non_human_authorizer(authorized_by):
            raise PermissionError(
                f"Automated or non-human identifier {authorized_by!r} cannot assert sensitive cloud authorization."
            )
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason cannot be empty when authorizing sensitive cloud routing.")
        return cls(
            data_classification=CloudDataClassification.SENSITIVE_HEALTH_CLAIM,
            cloud_authorized=True,
            authorized_by=authorized_by.strip(),
            reason=reason.strip(),
        )

    @classmethod
    def synthetic_test_request(
        cls,
        *,
        cloud_authorized: bool = True,
        reason: str = "synthetic_non_sensitive_test",
    ) -> PrivacyRequestContext:
        """Non-sensitive synthetic test request context (contains zero patient/claim data)."""
        return cls(
            data_classification=CloudDataClassification.SYNTHETIC_NON_SENSITIVE,
            cloud_authorized=bool(cloud_authorized),
            authorized_by="synthetic_test_harness" if cloud_authorized else None,
            reason=reason,
        )


@dataclass(frozen=True)
class PrivacyDecision:
    """Auditable non-sensitive record of the cloud transmission gate decision."""

    allowed: bool
    data_classification: CloudDataClassification
    reason: str
    authorized_by: str | None
    local_only_enforced: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "data_classification": self.data_classification.value,
            "reason": self.reason,
            "authorized_by": self.authorized_by,
            "local_only_enforced": self.local_only_enforced,
        }


def evaluate_cloud_privacy(
    policy: CloudPrivacyPolicy | None,
    context: PrivacyRequestContext | None,
) -> PrivacyDecision:
    """Evaluate fail-closed whether any cloud LLM adapter may receive this request."""
    if not isinstance(context, PrivacyRequestContext):
        return PrivacyDecision(
            allowed=False,
            data_classification=CloudDataClassification.SENSITIVE_HEALTH_CLAIM,
            reason="invalid_privacy_context_fail_closed",
            authorized_by=None,
            local_only_enforced=True,
        )

    if not isinstance(policy, CloudPrivacyPolicy):
        return PrivacyDecision(
            allowed=False,
            data_classification=context.data_classification,
            reason="invalid_privacy_policy_fail_closed",
            authorized_by=None,
            local_only_enforced=True,
        )

    if policy.local_only:
        return PrivacyDecision(
            allowed=False,
            data_classification=context.data_classification,
            reason="local_only_policy_enforced",
            authorized_by=None,
            local_only_enforced=True,
        )

    if not policy.cloud_routing_enabled:
        return PrivacyDecision(
            allowed=False,
            data_classification=context.data_classification,
            reason="cloud_routing_disabled",
            authorized_by=None,
            local_only_enforced=True,
        )

    if context.data_classification == CloudDataClassification.SYNTHETIC_NON_SENSITIVE:
        if not policy.allow_synthetic_non_sensitive_cloud:
            return PrivacyDecision(
                allowed=False,
                data_classification=context.data_classification,
                reason="synthetic_cloud_disabled_by_policy",
                authorized_by=None,
                local_only_enforced=True,
            )
        if not context.cloud_authorized:
            return PrivacyDecision(
                allowed=False,
                data_classification=context.data_classification,
                reason="caller_did_not_authorize_cloud",
                authorized_by=None,
                local_only_enforced=True,
            )
        return PrivacyDecision(
            allowed=True,
            data_classification=context.data_classification,
            reason=context.reason or "synthetic_non_sensitive_cloud_authorized",
            authorized_by=context.authorized_by,
            local_only_enforced=False,
        )

    # Sensitive health claim requires BOTH policy permission and explicit caller authorization
    if not policy.allow_sensitive_claim_cloud:
        return PrivacyDecision(
            allowed=False,
            data_classification=context.data_classification,
            reason="sensitive_claim_cloud_disallowed_by_policy",
            authorized_by=None,
            local_only_enforced=True,
        )
    if not context.cloud_authorized or not (context.authorized_by and context.authorized_by.strip()):
        return PrivacyDecision(
            allowed=False,
            data_classification=context.data_classification,
            reason="missing_explicit_sensitive_cloud_authorization",
            authorized_by=None,
            local_only_enforced=True,
        )
    if _is_non_human_authorizer(context.authorized_by):
        return PrivacyDecision(
            allowed=False,
            data_classification=context.data_classification,
            reason="non_human_authorizer_rejected",
            authorized_by=None,
            local_only_enforced=True,
        )
    if not (isinstance(context.reason, str) and context.reason.strip()):
        return PrivacyDecision(
            allowed=False,
            data_classification=context.data_classification,
            reason="missing_sensitive_cloud_authorization_reason",
            authorized_by=None,
            local_only_enforced=True,
        )
    return PrivacyDecision(
        allowed=True,
        data_classification=context.data_classification,
        reason=context.reason,
        authorized_by=context.authorized_by.strip(),
        local_only_enforced=False,
    )
