"""Environment-variable secret store for CI and testing without mutating Keychain."""

from __future__ import annotations

import os
import re
from typing import Mapping, MutableMapping

from suraksha_claim_processor.llm.credentials.errors import (
    SecretResolutionError,
    SecretStoreError,
)
from suraksha_claim_processor.llm.credentials.secret_store import parse_secret_reference

_ENV_VAR_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class EnvironmentSecretStore:
    """Resolve ``env://<VAR_NAME>`` references at runtime without persisting values."""

    scheme: str = "env"

    def __init__(
        self,
        *,
        environ: Mapping[str, str] | MutableMapping[str, str] | None = None,
        allow_mutation: bool = False,
    ) -> None:
        self._environ: Mapping[str, str] | MutableMapping[str, str] = os.environ if environ is None else environ
        self._allow_mutation = bool(allow_mutation)

    @staticmethod
    def _parse_var_name(secret_reference: str) -> str:
        _, var_name = parse_secret_reference(secret_reference, expected_scheme="env")
        if not _ENV_VAR_PATTERN.fullmatch(var_name):
            raise SecretStoreError("Environment secret reference must target a valid POSIX variable name.")
        return var_name

    def get_secret(self, secret_reference: str) -> str:
        var_name = self._parse_var_name(secret_reference)
        value = self._environ.get(var_name)
        if not isinstance(value, str) or not value.strip():
            raise SecretResolutionError(f"Environment variable {var_name!r} is missing or empty.")
        return value

    def set_secret(self, secret_reference: str, secret_value: str) -> None:
        var_name = self._parse_var_name(secret_reference)
        if not self._allow_mutation or not isinstance(self._environ, MutableMapping):
            raise SecretStoreError(
                f"Cannot write environment secret {var_name!r}: EnvironmentSecretStore is read-only."
            )
        if not isinstance(secret_value, str) or not secret_value.strip():
            raise SecretStoreError("Environment secret value cannot be empty.")
        self._environ[var_name] = secret_value

    def delete_secret(self, secret_reference: str) -> bool:
        var_name = self._parse_var_name(secret_reference)
        if not self._allow_mutation or not isinstance(self._environ, MutableMapping):
            raise SecretStoreError(
                f"Cannot delete environment secret {var_name!r}: EnvironmentSecretStore is read-only."
            )
        return self._environ.pop(var_name, None) is not None

    def __repr__(self) -> str:
        return f"EnvironmentSecretStore(allow_mutation={self._allow_mutation!r})"

    def __str__(self) -> str:
        return self.__repr__()
