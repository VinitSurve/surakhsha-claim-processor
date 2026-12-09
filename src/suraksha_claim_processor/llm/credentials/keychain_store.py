"""macOS Keychain secret store backed safely by ``/usr/bin/security``."""

from __future__ import annotations

import re
import subprocess
from typing import Callable

from suraksha_claim_processor.llm.credentials.errors import (
    SecretResolutionError,
    SecretStoreError,
)
from suraksha_claim_processor.llm.credentials.secret_store import parse_secret_reference

_KEYCHAIN_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9._:@-]+$")
_KEYCHAIN_NOT_FOUND_RC = 44


def parse_keychain_locator(secret_reference: str) -> tuple[str, str]:
    """Parse ``keychain://<service>/<account>`` into validated Keychain identifiers."""
    _, locator = parse_secret_reference(secret_reference, expected_scheme="keychain")
    if "/" not in locator:
        raise SecretStoreError("Keychain secret reference must use 'keychain://<service>/<account>' format.")
    service, account = locator.split("/", 1)
    if not service or not account or "/" in account:
        raise SecretStoreError("Keychain secret reference must contain exactly one '<service>/<account>' pair.")
    for label, part in (("service", service), ("account", account)):
        if part.startswith("-") or not _KEYCHAIN_TOKEN_PATTERN.fullmatch(part):
            raise SecretStoreError(f"Keychain {label} contains unsafe characters.")
    return service, account


class MacOSKeychainSecretStore:
    """SecretStore implementation using macOS ``/usr/bin/security`` without shell or argv secrets."""

    scheme: str = "keychain"

    def __init__(
        self,
        *,
        executable: str = "/usr/bin/security",
        runner: Callable[..., subprocess.CompletedProcess[str]] | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self.executable = executable
        self._runner = runner or subprocess.run
        self.timeout_seconds = float(timeout_seconds)

    def set_secret(self, secret_reference: str, secret_value: str) -> None:
        """Insert or update a generic password via ``security -q -i`` stdin pipe (no secret in argv)."""
        service, account = parse_keychain_locator(secret_reference)
        if not isinstance(secret_value, str) or not secret_value or "\x00" in secret_value:
            raise SecretStoreError("Secret value must be a non-empty string without NUL bytes.")

        hex_secret = secret_value.encode("utf-8").hex()
        interactive_command = f"add-generic-password -U -a {account} -s {service} -X {hex_secret}\n"
        try:
            proc = self._runner(
                [self.executable, "-q", "-i"],
                input=interactive_command,
                shell=False,
                capture_output=True,
                text=True,
                check=False,
                timeout=self.timeout_seconds,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SecretStoreError(
                f"Failed to invoke Keychain utility while storing service={service!r}, account={account!r} "
                f"({type(exc).__name__})."
            ) from None

        if proc.returncode != 0:
            raise SecretStoreError(
                f"Keychain store failed for service={service!r}, account={account!r} (exit={proc.returncode})."
            )

    def get_secret(self, secret_reference: str) -> str:
        """Retrieve a generic password by symbolic reference without exposing output in errors/logs."""
        service, account = parse_keychain_locator(secret_reference)
        try:
            proc = self._runner(
                [self.executable, "find-generic-password", "-a", account, "-s", service, "-w"],
                shell=False,
                capture_output=True,
                text=True,
                check=False,
                timeout=self.timeout_seconds,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SecretStoreError(
                f"Failed to invoke Keychain utility while reading service={service!r}, account={account!r} "
                f"({type(exc).__name__})."
            ) from None

        if proc.returncode == _KEYCHAIN_NOT_FOUND_RC:
            raise SecretResolutionError(
                f"Keychain entry not found for service={service!r}, account={account!r}."
            )
        if proc.returncode != 0:
            raise SecretStoreError(
                f"Keychain lookup failed for service={service!r}, account={account!r} (exit={proc.returncode})."
            )

        value = (proc.stdout or "").rstrip("\r\n")
        if not value:
            raise SecretResolutionError(
                f"Keychain returned empty secret for service={service!r}, account={account!r}."
            )
        return value

    def delete_secret(self, secret_reference: str) -> bool:
        """Delete a generic password item by reference; return False if absent."""
        service, account = parse_keychain_locator(secret_reference)
        try:
            proc = self._runner(
                [self.executable, "delete-generic-password", "-a", account, "-s", service],
                shell=False,
                capture_output=True,
                text=True,
                check=False,
                timeout=self.timeout_seconds,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise SecretStoreError(
                f"Failed to invoke Keychain utility while deleting service={service!r}, account={account!r} "
                f"({type(exc).__name__})."
            ) from None

        if proc.returncode == 0:
            return True
        if proc.returncode == _KEYCHAIN_NOT_FOUND_RC:
            return False
        raise SecretStoreError(
            f"Keychain delete failed for service={service!r}, account={account!r} (exit={proc.returncode})."
        )

    def __repr__(self) -> str:
        return f"MacOSKeychainSecretStore(executable={self.executable!r}, timeout_seconds={self.timeout_seconds!r})"
