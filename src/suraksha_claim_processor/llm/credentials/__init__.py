"""Native multi-provider, multi-key credential, health, quota, and reservation subsystem."""

from suraksha_claim_processor.llm.credentials.environment_store import EnvironmentSecretStore
from suraksha_claim_processor.llm.credentials.errors import (
    REDACTED_TOKEN,
    CredentialDisabledError,
    CredentialError,
    CredentialNotFoundError,
    CredentialReservationError,
    DuplicateAliasError,
    InvalidAliasError,
    InvalidProviderError,
    SecretResolutionError,
    SecretStoreError,
    redact_text,
)
from suraksha_claim_processor.llm.credentials.health import (
    CredentialHealthSnapshot,
    FailureCategory,
    HealthPolicy,
    KeyHealthStatus,
    KeyHealthTracker,
)
from suraksha_claim_processor.llm.credentials.keychain_store import (
    MacOSKeychainSecretStore,
    parse_keychain_locator,
)
from suraksha_claim_processor.llm.credentials.manager import APIKeyManager
from suraksha_claim_processor.llm.credentials.models import (
    SUPPORTED_API_PROVIDERS,
    CredentialMetadata,
    SecretValue,
)
from suraksha_claim_processor.llm.credentials.quotas import (
    QuotaDomainSnapshot,
    QuotaDomainTracker,
)
from suraksha_claim_processor.llm.credentials.reservation import (
    ActiveReservation,
    CredentialLease,
    CredentialReservationManager,
)
from suraksha_claim_processor.llm.credentials.secret_store import (
    CompositeSecretStore,
    InMemorySecretStore,
    SecretStore,
    parse_secret_reference,
)

__all__ = [
    "APIKeyManager",
    "ActiveReservation",
    "CompositeSecretStore",
    "CredentialDisabledError",
    "CredentialError",
    "CredentialHealthSnapshot",
    "CredentialLease",
    "CredentialMetadata",
    "CredentialNotFoundError",
    "CredentialReservationError",
    "CredentialReservationManager",
    "DuplicateAliasError",
    "EnvironmentSecretStore",
    "FailureCategory",
    "HealthPolicy",
    "InMemorySecretStore",
    "InvalidAliasError",
    "InvalidProviderError",
    "KeyHealthStatus",
    "KeyHealthTracker",
    "MacOSKeychainSecretStore",
    "QuotaDomainSnapshot",
    "QuotaDomainTracker",
    "REDACTED_TOKEN",
    "SUPPORTED_API_PROVIDERS",
    "SecretResolutionError",
    "SecretStore",
    "SecretStoreError",
    "SecretValue",
    "parse_keychain_locator",
    "parse_secret_reference",
    "redact_text",
]
