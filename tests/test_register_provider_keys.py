"""Offline tests for interactive macOS Keychain registration CLI (no real Keychain/API mutation)."""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import register_provider_keys as reg_cli
from suraksha_claim_processor.llm.credentials.keychain_store import MacOSKeychainSecretStore
from suraksha_claim_processor.llm.credentials.secret_store import CompositeSecretStore


class _FakeSecurityBinary:
    """In-memory fake for /usr/bin/security enforcing no secrets in argv."""

    def __init__(self, *, fail_next_add: bool = False) -> None:
        self.items: dict[tuple[str, str], str] = {}
        self.argv_history: list[list[str]] = []
        self.fail_next_add = fail_next_add

    def __call__(self, args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        self.argv_history.append(list(args))
        if len(args) >= 3 and args[1] == "-q" and args[2] == "-i":
            if self.fail_next_add:
                self.fail_next_add = False
                return subprocess.CompletedProcess(args, 50, stdout="", stderr="simulated keychain lock error")
            raw_in = str(kwargs.get("input") or "").strip()
            parts = raw_in.split()
            # add-generic-password -U -a <account> -s <service> -X <hex>
            acc = parts[parts.index("-a") + 1]
            svc = parts[parts.index("-s") + 1]
            hex_val = parts[parts.index("-X") + 1]
            self.items[(svc, acc)] = bytes.fromhex(hex_val).decode("utf-8")
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

        if len(args) >= 2 and args[1] == "find-generic-password":
            acc = args[args.index("-a") + 1]
            svc = args[args.index("-s") + 1]
            if (svc, acc) not in self.items:
                return subprocess.CompletedProcess(args, 44, stdout="", stderr="SecKeychainSearchCopyNext: item not found")
            return subprocess.CompletedProcess(args, 0, stdout=self.items[(svc, acc)] + "\n", stderr="")

        if len(args) >= 2 and args[1] == "delete-generic-password":
            acc = args[args.index("-a") + 1]
            svc = args[args.index("-s") + 1]
            if (svc, acc) not in self.items:
                return subprocess.CompletedProcess(args, 44, stdout="", stderr="not found")
            del self.items[(svc, acc)]
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")

        return subprocess.CompletedProcess(args, 1, stdout="", stderr="unsupported command")


class TestRegisterProviderKeysCLI(unittest.TestCase):
    """Verify Keychain stdin handling, zero secret exposure, duplicate protection, and enable/disable."""

    def test_register_multiple_gemini_and_groq_keys_never_leaks_secrets(self) -> None:
        fake_sec = _FakeSecurityBinary()
        store = CompositeSecretStore({"keychain": MacOSKeychainSecretStore(runner=fake_sec)})
        gemini_1 = "AIzaSyFakeGeminiPrimaryKeyForOfflineTest01"
        gemini_2 = "AIzaSyFakeGeminiSecondaryKeyForOfflineTest02"
        groq_1 = "gsk_FakeGroqPrimarySecretForOfflineTest00001"
        all_secrets = [gemini_1, gemini_2, groq_1]

        with tempfile.TemporaryDirectory() as tmp:
            meta_path = Path(tmp) / "creds.json"
            audit_path = Path(tmp) / "creds_audit.jsonl"
            mgr, bound_store = reg_cli.create_credential_manager(
                metadata_path=meta_path,
                audit_log_path=audit_path,
                secret_store=store,
            )

            inputs = iter(
                [
                    "gemini",
                    "gemini-primary",
                    "gcp-project:suraksha-dev",
                    "10",
                    "y",
                    "y",  # add another
                    "gemini",
                    "gemini-secondary",
                    "gcp-project:suraksha-dev",
                    "20",
                    "y",
                    "y",  # add another
                    "groq",
                    "groq-primary",
                    "",  # default groq:default quota domain
                    "",  # default priority 10
                    "y",
                    "n",  # stop
                ]
            )
            secrets = iter(all_secrets)
            out = io.StringIO()

            created = reg_cli.register_interactive(
                mgr,
                secret_store=bound_store,
                input_fn=lambda _p: next(inputs),
                secret_prompt_fn=lambda _p: next(secrets),
                out=out,
            )

            self.assertEqual(len(created), 3)
            self.assertEqual([c["alias"] for c in created], ["gemini-primary", "gemini-secondary", "groq-primary"])
            self.assertEqual(created[0]["quota_domain"], "gcp-project:suraksha-dev")
            self.assertEqual(created[2]["quota_domain"], "groq:default")

            # Raw secrets stored in fake macOS Keychain cleanly without appearing in argv
            self.assertEqual(fake_sec.items[("suraksha.llm.gemini", "gemini-primary")], gemini_1)
            self.assertEqual(fake_sec.items[("suraksha.llm.gemini", "gemini-secondary")], gemini_2)
            self.assertEqual(fake_sec.items[("suraksha.llm.groq", "groq-primary")], groq_1)
            for argv in fake_sec.argv_history:
                for s in all_secrets:
                    self.assertNotIn(s, " ".join(argv))

            # Verify output, metadata JSON (0o600), and audit log (0o600) contain zero raw secrets
            out_text = out.getvalue()
            meta_raw = meta_path.read_text(encoding="utf-8")
            audit_raw = audit_path.read_text(encoding="utf-8")
            for blob in (out_text, meta_raw, audit_raw):
                for s in all_secrets:
                    self.assertNotIn(s, blob)
            self.assertIn("[REDACTED]", out_text)
            self.assertEqual(stat.S_IMODE(os.stat(meta_path).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(audit_path).st_mode), 0o600)

            # Verify list & verify commands emit no secrets
            list_out = io.StringIO()
            self.assertEqual(reg_cli.list_credentials_safe(mgr, out=list_out), 0)
            self.assertEqual(json.loads(list_out.getvalue())["count"], 3)

            ver_out = io.StringIO()
            self.assertEqual(reg_cli.verify_credentials_safe(mgr, out=ver_out), 0)
            ver_data = json.loads(ver_out.getvalue())
            self.assertTrue(ver_data["all_ok"])
            self.assertTrue(all(item["secret_status"] == "[REDACTED]" for item in ver_data["verified"]))
            for s in all_secrets:
                self.assertNotIn(s, ver_out.getvalue())

            # Enable/disable persistence reloads accurately across fresh manager instance
            mgr.disable_credential(provider="gemini", alias="gemini-secondary")
            reloaded, _ = reg_cli.create_credential_manager(
                metadata_path=meta_path,
                audit_log_path=audit_path,
                secret_store=store,
            )
            self.assertFalse(reloaded.get_credential_metadata(provider="gemini", alias="gemini-secondary").enabled)
            reloaded.enable_credential(provider="gemini", alias="gemini-secondary")
            self.assertTrue(reloaded.get_credential_metadata(provider="gemini", alias="gemini-secondary").enabled)

    def test_single_key_and_no_silent_overwrite_and_error_redaction(self) -> None:
        fake_sec = _FakeSecurityBinary()
        # Pre-seed an existing Keychain entry without metadata entry to confirm refusal to overwrite silently
        fake_sec.items[("suraksha.llm.gemini", "preexisting")] = "AIzaSyDoNotOverwriteExistingSecret001"
        store = CompositeSecretStore({"keychain": MacOSKeychainSecretStore(runner=fake_sec)})

        with tempfile.TemporaryDirectory() as tmp:
            meta_path = Path(tmp) / "creds.json"
            audit_path = Path(tmp) / "creds_audit.jsonl"
            mgr, bound_store = reg_cli.create_credential_manager(
                metadata_path=meta_path,
                audit_log_path=audit_path,
                secret_store=store,
            )

            # Register single gemini key (no second key required)
            inputs_single = iter(["gemini", "gemini-primary", "", "", "y", "n"])
            sec_single = iter(["AIzaSySingleValidKeyForTest0000000009"])
            out_single = io.StringIO()
            created = reg_cli.register_interactive(
                mgr,
                secret_store=bound_store,
                input_fn=lambda _p: next(inputs_single),
                secret_prompt_fn=lambda _p: next(sec_single),
                out=out_single,
            )
            self.assertEqual(len(created), 1)

            # Duplicate alias & preexisting Keychain entry both refused cleanly without overwrite
            inputs_dup = iter(
                [
                    "gemini",
                    "gemini-primary",  # already in metadata -> reprompted cleanly!
                    "preexisting",     # exists in Keychain without metadata -> refused!
                    "n",
                ]
            )
            out_dup = io.StringIO()
            res_dup = reg_cli.register_interactive(
                mgr,
                secret_store=bound_store,
                input_fn=lambda _p: next(inputs_dup),
                secret_prompt_fn=lambda _p: self.fail("Should never prompt for secret when colliding"),
                out=out_dup,
            )
            self.assertEqual(res_dup, [])
            self.assertIn("refusing to overwrite silently", out_dup.getvalue())
            self.assertEqual(
                fake_sec.items[("suraksha.llm.gemini", "preexisting")],
                "AIzaSyDoNotOverwriteExistingSecret001",
            )

            # Secret storage failure never leaks secret in error output
            fake_sec.fail_next_add = True
            fail_secret = "gsk_SecretValueThatMustNeverLeakInError999"
            inputs_err = iter(["groq", "groq-primary", "", "", "y", "n"])
            out_err = io.StringIO()
            res_err = reg_cli.register_interactive(
                mgr,
                secret_store=bound_store,
                input_fn=lambda _p: next(inputs_err),
                secret_prompt_fn=lambda _p: fail_secret,
                out=out_err,
            )
            self.assertEqual(res_err, [])
            self.assertIn("Registration failed", out_err.getvalue())
            self.assertNotIn(fail_secret, out_err.getvalue())

    def test_cli_rejects_secret_flag_and_requires_no_secrets_on_argv(self) -> None:
        parser = reg_cli.build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["--secret", "AIzaShouldBeRejected"])

    def test_main_subcommands_list_enable_disable_verify_and_missing_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            meta_path = Path(tmp) / "creds.json"
            # Seed metadata without touching real Keychain
            meta_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "credentials": [
                            {
                                "credential_id": "cred-g1",
                                "provider": "gemini",
                                "alias": "gemini-primary",
                                "secret_reference": "keychain://suraksha.llm.gemini/gemini-primary",
                                "enabled": True,
                                "quota_domain": "gemini:default",
                                "priority": 10,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(reg_cli.main(["--action", "list", "--metadata-path", str(meta_path)]), 0)
            self.assertEqual(
                reg_cli.main(
                    ["--action", "disable", "--provider", "gemini", "--alias", "gemini-primary", "--metadata-path", str(meta_path)]
                ),
                0,
            )
            self.assertEqual(
                reg_cli.main(
                    ["--action", "enable", "--provider", "gemini", "--alias", "gemini-primary", "--metadata-path", str(meta_path)]
                ),
                0,
            )
            self.assertEqual(
                reg_cli.main(
                    ["--action", "enable", "--provider", "gemini", "--alias", "missing-alias", "--metadata-path", str(meta_path)]
                ),
                1,
            )


if __name__ == "__main__":
    unittest.main()
