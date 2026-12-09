"""Provider-neutral secret store protocol, reference parser, and composite/in-memory stores."""

from __future__ import annotations

import threading
from typing import Mapping, Protocol, runtime_checkable

from suraksha_claim_processor.llm.credentials.errors import (
    REDACTED_TOKEN,
    SecretResolutionError,
    SecretStoreError,
)
from suraksha_claim_processor.llm.credentials.models import validate_secret_reference


def parse_secret_reference(secret_reference: str, *, expected_scheme: str | None = None) -> tuple[str, str]:
    """Validate and split a secret reference URI into ``(scheme, locator)``."""
    ref = validate_secret_reference(secret_reference)
    scheme, locator = ref.split("://", 1)
    if expected_scheme is not None and scheme != expected_scheme:
        raise SecretStoreError(f"Expected secret reference scheme {expected_scheme!r}, got {scheme!r}.")
    if not locator:
        raise SecretStoreError("Secret reference locator cannot be empty.")
    return scheme, locator


@runtime_checkable
class SecretStore(Protocol):
    """Interface for resolving, inserting, and deleting secrets by symbolic reference."""

    scheme: str

    def get_secret(self, secret_reference: str) -> str:
        """Resolve and return the secret value for ``secret_reference``."""
        ...

    def set_secret(self, secret_reference: str, secret_value: str) -> None:
        """Store or update ``secret_value`` at ``secret_reference``."""
        ...

    def delete_secret(self, secret_reference: str) -> bool:
        """Delete any secret stored at ``secret_reference``; return whether one existed."""
        ...


class InMemorySecretStore:
    """Thread-safe in-memory secret store intended strictly for offline tests."""

    scheme: str = "memory"

    def __init__(self, initial_secrets: Mapping[str, str] | None = None, *, scheme: str = "memory") -> None:
        self.scheme = scheme
        self._lock = threading.Lock()
        self._secrets: dict[str, str] = {}
        if initial_secrets:
            for ref, val in initial_secrets.items():
                self.set_secret(ref, val)

    def get_secret(self, secret_reference: str) -> str:
        parse_secret_reference(secret_reference, expected_scheme=self.scheme)
        with self._lock:
            val = self._secrets.get(secret_reference)
        if not val:
            raise SecretResolutionError(f"Secret reference {secret_reference!r} not found in memory store.")
        return val

    def set_secret(self, secret_reference: str, secret_value: str) -> None:
        parse_secret_reference(secret_reference, expected_scheme=self.scheme)
        if not isinstance(secret_value, str) or not secret_value.strip():
            raise SecretStoreError("Secret value cannot be empty.")
        with self._lock:
            self._secrets[secret_reference] = secret_value

    def delete_secret(self, secret_reference: str) -> bool:
        parse_secret_reference(secret_reference, expected_scheme=self.scheme)
        with self._lock:
            return self._secrets.pop(secret_reference, None) is not None

    def __repr__(self) -> str:
        with self._lock:
            count = len(self._secrets)
        return f"InMemorySecretStore(scheme={self.scheme!r}, count={count}, secrets={REDACTED_TOKEN!r})"

    def __str__(self) -> str:
        return self.__repr__()


class CompositeSecretStore:
    """Dispatches secret operations by URI scheme across multiple registered stores."""

    scheme: str = "composite"

    def __init__(self, stores: Mapping[str, SecretStore]) -> None:
        if not stores:
            raise SecretStoreError("CompositeSecretStore requires at least one registered store.")
        self._stores: dict[str, SecretStore] = {k.lower(): v for k, v in stores.items()}

    def register_store(self, scheme: str, store: SecretStore) -> None:
        self._stores[scheme.lower()] = store

    def _resolve_store(self, secret_reference: str) -> SecretStore:
        scheme, _ = parse_secret_reference(secret_reference)
        store = self._stores.get(scheme)
        if store is None:
            raise SecretStoreError(f"No secret store registered for scheme {scheme!r}.")
        return store

    def get_secret(self, secret_reference: str) -> str:
        return self._resolve_store(secret_reference).get_secret(secret_reference)

    def set_secret(self, secret_reference: str, secret_value: str) -> None:
        self._resolve_store(secret_reference).set_secret(secret_reference, secret_value)

    def delete_secret(self, secret_reference: str) -> bool:
        return self._resolve_store(secret_reference).delete_secret(secret_reference)

    def __repr__(self) -> str:
        return f"CompositeSecretStore(schemes={sorted(self._stores.keys())!r})"
