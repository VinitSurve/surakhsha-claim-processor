#!/usr/bin/env python3
"""Simple interactive macOS Keychain registration utility for Suraksha Gemini & Groq keys.

Reuses ``MacOSKeychainSecretStore`` and ``APIKeyManager`` directly without Keypool:
- Asks only for provider (Gemini / Groq) and hidden API key (``getpass``).
- Auto-generates unique sequential aliases (e.g. ``gemini-key-001``, ``groq-key-001``)
  without overwriting existing metadata or Keychain items.
- Writes secrets only to macOS Keychain via ``/usr/bin/security -q -i`` stdin pipes.
- Writes only non-secret metadata with ``0o600`` permissions under
  ``~/.config/suraksha-claim-processor/llm_credentials.json``.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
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
)
from suraksha_claim_processor.llm.credentials.secret_store import CompositeSecretStore, SecretStore

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "suraksha-claim-processor"
DEFAULT_METADATA_PATH = DEFAULT_CONFIG_DIR / "llm_credentials.json"
DEFAULT_AUDIT_LOG_PATH = DEFAULT_CONFIG_DIR / "llm_credentials_audit.jsonl"


def resolve_metadata_paths(
    metadata_path: str | Path | None = None,
    audit_log_path: str | Path | None = None,
) -> tuple[Path, Path]:
    """Resolve private non-secret metadata and audit file paths outside Git."""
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
    """Build single-slash Keychain reference ``keychain://suraksha.llm.<provider>/<alias>``."""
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
    """Check whether a Keychain item already exists without exposing its secret value."""
    try:
        val = store.get_secret(secret_reference)
        return isinstance(val, str) and bool(val)
    except SecretResolutionError:
        return False


def generate_next_alias(
    *,
    provider: str,
    manager: APIKeyManager,
    secret_store: SecretStore | None = None,
) -> tuple[str, str]:
    """Generate the next unique ``<provider>-key-NNN`` alias & Keychain reference cleanly."""
    norm_p = normalize_provider(provider)
    existing = manager.list_credentials(norm_p, include_disabled=True)
    existing_aliases = {m.alias for m in existing}
    existing_refs = {m.secret_reference for m in existing}

    prefix_re = re.compile(rf"^{re.escape(norm_p)}-key-(\d+)$")
    max_num = 0
    for alias in existing_aliases:
        match = prefix_re.fullmatch(alias)
        if match:
            max_num = max(max_num, int(match.group(1)))

    idx = max_num + 1
    while True:
        candidate = f"{norm_p}-key-{idx:03d}"
        secret_ref = build_keychain_secret_reference(norm_p, candidate)
        if (
            candidate not in existing_aliases
            and secret_ref not in existing_refs
            and not (secret_store is not None and _keychain_entry_exists(secret_store, secret_ref))
        ):
            return candidate, secret_ref
        idx += 1


def _prompt_provider(input_fn: Callable[[str], str], out: TextIO) -> str:
    while True:
        raw = input_fn("Select provider (Gemini / Groq): ").strip().lower()
        try:
            return normalize_provider(raw)
        except CredentialError:
            print("Please enter Gemini or Groq.", file=out)


def _prompt_add_another(input_fn: Callable[[str], str], out: TextIO) -> bool:
    while True:
        raw = input_fn("Add another API key? (y/n): ").strip().lower()
        if raw in ("y", "yes"):
            return True
        if raw in ("n", "no", ""):
            return False
        print("Please enter y or n.", file=out)


def register_interactive(
    manager: APIKeyManager,
    *,
    secret_store: SecretStore | None = None,
    input_fn: Callable[[str], str] = input,
    secret_prompt_fn: Callable[[str], str] = getpass.getpass,
    out: TextIO = sys.stdout,
) -> list[dict[str, object]]:
    """Interactively register any number of Gemini/Groq API keys with zero manual alias config."""
    registered: list[dict[str, object]] = []

    while True:
        provider = _prompt_provider(input_fn, out)
        alias, secret_ref = generate_next_alias(
            provider=provider,
            manager=manager,
            secret_store=secret_store,
        )

        secret_value = ""
        try:
            secret_value = secret_prompt_fn("Paste your API key: ").strip()
            if not secret_value:
                print("Skipped: API key cannot be empty.", file=out)
                if not _prompt_add_another(input_fn, out):
                    break
                continue

            meta = manager.register_credential(
                provider=provider,
                alias=alias,
                secret_reference=secret_ref,
                quota_domain=f"{provider}:default",
                enabled=True,
                priority=100,
                secret_value=secret_value,
            )
            verified = manager.resolve_secret(
                meta.credential_id,
                caller="register_provider_keys_verify",
                allow_disabled=True,
            )
            if not verified.get_secret_value():
                raise CredentialError("Stored secret resolved empty during verification.")

            print(
                f"Saved {meta.alias} ({meta.provider}) to macOS Keychain ({REDACTED_TOKEN}).",
                file=out,
            )
            registered.append(meta.to_dict())
        except Exception as exc:
            safe_err = redact_text(str(exc), (secret_value,) if secret_value else ())
            print(f"Registration failed ({type(exc).__name__}): {safe_err}", file=out)
        finally:
            secret_value = ""

        if not _prompt_add_another(input_fn, out):
            break

    return registered


def list_credentials_safe(manager: APIKeyManager, *, provider: str | None = None, out: TextIO = sys.stdout) -> int:
    """Print non-secret credential metadata as JSON without exposing secrets."""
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
    """Verify Keychain secret resolution for registered credentials cleanly."""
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
        description="Simple macOS Keychain API credential manager for Suraksha (no CLI secret arguments).",
    )
    parser.add_argument(
        "--action",
        choices=("register", "list", "verify", "enable", "disable"),
        default="register",
        help="Operation to perform (default: interactive registration).",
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
        help="Credential alias, e.g. gemini-key-001 (used by verify, enable, disable).",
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
