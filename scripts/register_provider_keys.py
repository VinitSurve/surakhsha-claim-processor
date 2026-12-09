#!/usr/bin/env python3
"""Interactive macOS Keychain registration utility for Suraksha Gemini & Groq keys.

Reuses ``MacOSKeychainSecretStore`` and ``APIKeyManager`` directly without Keypool:
- Secrets are read exclusively via ``getpass.getpass`` (never CLI args or files).
- Secrets are stored in macOS Keychain via ``/usr/bin/security -q -i`` stdin pipes.
- Non-secret credential metadata is persisted with ``0o600`` permissions under
  ``~/.config/suraksha-claim-processor/llm_credentials.json`` (outside the Git tree).
- Duplicate aliases and existing Keychain entries are never overwritten silently.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from pathlib import Path
from typing import Callable, TextIO

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from suraksha_claim_processor.llm.credentials.errors import (
    REDACTED_TOKEN,
    CredentialError,
    SecretResolutionError,
    redact_text,
)
from suraksha_claim_processor.llm.credentials.keychain_store import MacOSKeychainSecretStore
from suraksha_claim_processor.llm.credentials.manager import APIKeyManager
from suraksha_claim_processor.llm.credentials.models import (
    SUPPORTED_API_PROVIDERS,
    normalize_provider,
    validate_alias,
    validate_quota_domain,
)
from suraksha_claim_processor.llm.credentials.secret_store import CompositeSecretStore, SecretStore

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "suraksha-claim-processor"
DEFAULT_METADATA_PATH = DEFAULT_CONFIG_DIR / "llm_credentials.json"
DEFAULT_AUDIT_LOG_PATH = DEFAULT_CONFIG_DIR / "llm_credentials_audit.jsonl"

_SUGGESTED_ALIASES: dict[str, str] = {
    "gemini": "gemini-primary",
    "groq": "groq-primary",
}


def resolve_metadata_paths(
    metadata_path: str | Path | None = None,
    audit_log_path: str | Path | None = None,
) -> tuple[Path, Path]:
    """Resolve private non-secret metadata & audit file paths cleanly outside Git."""
    env_meta = os.environ.get("SURAKSHA_CREDENTIALS_METADATA_PATH")
    m_path = Path(metadata_path or env_meta or DEFAULT_METADATA_PATH).expanduser().resolve()
    a_path = (
        Path(audit_log_path).expanduser().resolve()
        if audit_log_path is not None
        else m_path.with_name(f"{m_path.stem}_audit.jsonl")
    )
    m_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(m_path.parent, 0o700)
    except OSError:
        pass
    return m_path, a_path


def build_keychain_secret_reference(provider: str, alias: str) -> str:
    """Build deterministic single-slash Keychain reference ``keychain://suraksha.llm.<provider>/<alias>``."""
    norm_p = normalize_provider(provider)
    clean_a = validate_alias(alias).replace("/", "_")
    return f"keychain://suraksha.llm.{norm_p}/{clean_a}"


def create_credential_manager(
    *,
    metadata_path: Path,
    audit_log_path: Path,
    secret_store: SecretStore | None = None,
) -> tuple[APIKeyManager, SecretStore]:
    """Construct an APIKeyManager backed by macOS Keychain by default."""
    store = secret_store or CompositeSecretStore({"keychain": MacOSKeychainSecretStore()})
    manager = APIKeyManager(
        secret_store=store,
        metadata_path=metadata_path,
        audit_log_path=audit_log_path,
    )
    return manager, store


def _keychain_entry_exists(store: SecretStore, secret_reference: str) -> bool:
    """Probe Keychain existence without ever surfacing the stored secret string."""
    try:
        val = store.get_secret(secret_reference)
        return isinstance(val, str) and bool(val)
    except SecretResolutionError:
        return False


def _prompt_provider(input_fn: Callable[[str], str], out: TextIO) -> str:
    allowed = "/".join(sorted(SUPPORTED_API_PROVIDERS))
    while True:
        raw = input_fn(f"Provider ({allowed}): ").strip().lower()
        try:
            return normalize_provider(raw)
        except CredentialError as exc:
            print(f"Invalid provider: {exc}", file=out)


def _prompt_alias(
    *,
    provider: str,
    manager: APIKeyManager,
    input_fn: Callable[[str], str],
    out: TextIO,
) -> str:
    existing = {m.alias for m in manager.list_credentials(provider, include_disabled=True)}
    default_hint = _SUGGESTED_ALIASES.get(provider, f"{provider}-primary")
    if default_hint in existing:
        default_hint = f"{provider}-secondary" if f"{provider}-secondary" not in existing else ""
    hint_suffix = f" [{default_hint}]" if default_hint else ""
    while True:
        raw = input_fn(f"Credential alias (e.g., gemini-primary, gemini-secondary, groq-primary){hint_suffix}: ").strip()
        candidate = raw or default_hint
        try:
            clean = validate_alias(candidate)
        except CredentialError as exc:
            print(f"Invalid alias: {exc}", file=out)
            continue
        if clean in existing:
            print(
                f"Alias {clean!r} is already registered for {provider!r}; "
                "refusing to overwrite silently. Choose a distinct alias.",
                file=out,
            )
            continue
        return clean


def _prompt_quota_domain(provider: str, input_fn: Callable[[str], str], out: TextIO) -> str:
    default_domain = f"{provider}:default"
    print(
        f"Note: Multiple keys under the same GCP project or Groq org share one quota domain "
        f"(default: {default_domain!r}; rotation does not multiply quota).",
        file=out,
    )
    while True:
        raw = input_fn(f"Quota domain [{default_domain}]: ").strip()
        candidate = raw or default_domain
        try:
            return validate_quota_domain(candidate, provider=provider)
        except CredentialError as exc:
            print(f"Invalid quota domain: {exc}", file=out)


def _prompt_priority(alias: str, input_fn: Callable[[str], str], out: TextIO) -> int:
    default_prio = 10 if "primary" in alias else (20 if "secondary" in alias else 100)
    while True:
        raw = input_fn(f"Selection priority (lower = preferred) [{default_prio}]: ").strip()
        if not raw:
            return default_prio
        try:
            return int(raw)
        except ValueError:
            print("Priority must be an integer.", file=out)


def _prompt_yes_no(prompt: str, *, default: bool, input_fn: Callable[[str], str]) -> bool:
    suffix = " [Y/n]: " if default else " [y/N]: "
    raw = input_fn(prompt + suffix).strip().lower()
    if not raw:
        return default
    return raw in ("y", "yes")


def register_interactive(
    manager: APIKeyManager,
    *,
    secret_store: SecretStore | None = None,
    input_fn: Callable[[str], str] = input,
    secret_prompt_fn: Callable[[str], str] = getpass.getpass,
    out: TextIO = sys.stdout,
) -> list[dict[str, object]]:
    """Interactively register one or more Gemini/Groq keys without exposing secrets."""
    registered: list[dict[str, object]] = []
    print(
        "Suraksha Secure Credential Registration (macOS Keychain via stdin; zero disk/CLI secrets)",
        file=out,
    )

    while True:
        provider = _prompt_provider(input_fn, out)
        alias = _prompt_alias(provider=provider, manager=manager, input_fn=input_fn, out=out)
        secret_ref = build_keychain_secret_reference(provider, alias)

        if secret_store is not None and _keychain_entry_exists(secret_store, secret_ref):
            print(
                f"Existing Keychain entry already exists at {secret_ref!r}; "
                "refusing to overwrite silently. Delete it explicitly or use a new alias.",
                file=out,
            )
            if not _prompt_yes_no("Try registering a different key?", default=False, input_fn=input_fn):
                break
            continue

        quota_domain = _prompt_quota_domain(provider, input_fn, out)
        priority = _prompt_priority(alias, input_fn, out)
        enabled = _prompt_yes_no("Enable credential immediately?", default=True, input_fn=input_fn)

        secret_value = ""
        try:
            secret_value = secret_prompt_fn(f"Enter API key for {provider}/{alias} (hidden): ").strip()
            if not secret_value:
                print("Aborted: API key cannot be empty.", file=out)
                if not _prompt_yes_no("Register another key?", default=False, input_fn=input_fn):
                    break
                continue

            meta = manager.register_credential(
                provider=provider,
                alias=alias,
                secret_reference=secret_ref,
                quota_domain=quota_domain,
                enabled=enabled,
                priority=priority,
                secret_value=secret_value,
            )
            # Immediate verification without ever printing the secret value
            verified_box = manager.resolve_secret(
                meta.credential_id,
                caller="register_provider_keys_verify",
                allow_disabled=True,
            )
            verified_ok = bool(verified_box.get_secret_value())
            print(
                f"Registered & verified: provider={meta.provider}, alias={meta.alias}, "
                f"credential_id={meta.credential_id}, quota_domain={meta.quota_domain}, "
                f"enabled={meta.enabled}, secret={REDACTED_TOKEN}, resolved={verified_ok}",
                file=out,
            )
            registered.append(meta.to_dict())
        except Exception as exc:
            safe_err = redact_text(str(exc), (secret_value,) if secret_value else ())
            print(f"Registration failed ({type(exc).__name__}): {safe_err}", file=out)
        finally:
            secret_value = ""

        if not _prompt_yes_no("Register another key?", default=False, input_fn=input_fn):
            break

    return registered


def list_credentials_safe(manager: APIKeyManager, *, provider: str | None = None, out: TextIO = sys.stdout) -> int:
    """Print non-secret credential metadata as JSON cleanly."""
    items = [m.to_dict() for m in manager.list_credentials(provider=provider, include_disabled=True)]
    print(json.dumps({"credentials": items, "count": len(items)}, indent=2), file=out)
    return 0


def verify_credentials_safe(
    manager: APIKeyManager,
    *,
    provider: str | None = None,
    alias: str | None = None,
    out: TextIO = sys.stdout,
) -> int:
    """Verify Keychain secret presence for registered credentials without revealing values."""
    if alias and not provider:
        print("Error: --provider is required when specifying --alias.", file=out)
        return 2

    if provider and alias:
        targets = [manager.get_credential_metadata(provider=provider, alias=alias)]
    else:
        targets = manager.list_credentials(provider=provider, include_disabled=True)

    if not targets:
        print(json.dumps({"verified": [], "all_ok": False, "message": "No registered credentials matched."}, indent=2), file=out)
        return 1

    results: list[dict[str, object]] = []
    all_ok = True
    for meta in targets:
        resolved = False
        err = None
        try:
            box = manager.resolve_secret(
                meta.credential_id,
                caller="register_provider_keys_verify",
                allow_disabled=True,
            )
            resolved = bool(box.get_secret_value())
        except Exception as exc:
            resolved = False
            err = redact_text(str(exc))
        if not resolved:
            all_ok = False
        results.append(
            {
                "credential_id": meta.credential_id,
                "provider": meta.provider,
                "alias": meta.alias,
                "enabled": meta.enabled,
                "quota_domain": meta.quota_domain,
                "secret_reference": meta.secret_reference,
                "secret_status": REDACTED_TOKEN if resolved else "MISSING_OR_UNRESOLVED",
                "resolved": resolved,
                "error": err,
            }
        )
    print(json.dumps({"verified": results, "all_ok": all_ok}, indent=2), file=out)
    return 0 if all_ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Secure macOS Keychain API credential management for Suraksha (no CLI secret arguments).",
    )
    parser.add_argument(
        "--action",
        choices=("register", "list", "verify", "enable", "disable"),
        default="register",
        help="Operation to perform (default: register interactively via getpass).",
    )
    parser.add_argument(
        "--provider",
        choices=sorted(SUPPORTED_API_PROVIDERS),
        default=None,
        help="Provider identifier (used by list, verify, enable, disable).",
    )
    parser.add_argument(
        "--alias",
        default=None,
        help="Credential alias (used by verify, enable, disable).",
    )
    parser.add_argument(
        "--metadata-path",
        default=None,
        help=f"Optional override for non-secret metadata file (default: {DEFAULT_METADATA_PATH}).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    m_path, a_path = resolve_metadata_paths(args.metadata_path)
    manager, store = create_credential_manager(metadata_path=m_path, audit_log_path=a_path)

    try:
        if args.action == "register":
            register_interactive(manager, secret_store=store)
            return 0
        if args.action == "list":
            return list_credentials_safe(manager, provider=args.provider)
        if args.action == "verify":
            return verify_credentials_safe(manager, provider=args.provider, alias=args.alias)
        if args.action in ("enable", "disable"):
            if not args.provider or not args.alias:
                print("Error: --provider and --alias are required for enable/disable.", file=sys.stderr)
                return 2
            meta = (
                manager.enable_credential(provider=args.provider, alias=args.alias)
                if args.action == "enable"
                else manager.disable_credential(provider=args.provider, alias=args.alias)
            )
            print(json.dumps(meta.to_dict(), indent=2))
            return 0
    except CredentialError as exc:
        print(f"Error ({type(exc).__name__}): {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
