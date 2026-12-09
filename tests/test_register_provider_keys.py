"""Offline tests for simplified macOS Keychain registration CLI (no real Keychain/API mutation)."""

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
    """Verify simplified 2-question flow, auto-increment aliases, Keychain safety, and admin CLI."""

    def test_simplified_interactive_auto_aliases_and_zero_secret_leaks(self) -> None:
        fake_sec = _FakeSecurityBinary()
        store = CompositeSecretStore({"keychain": MacOSKeychainSecretStore(runner=fake_sec)})
        gem_1 = "AIzaSyFakeGeminiKeyOneForOfflineTest001"
        groq_1 = "gsk_FakeGroqKeyOneForOfflineTest00000001"
        gem_2 = "AIzaSyFakeGeminiKeyTwoForOfflineTest002"
        gem_3 = "AIzaSyFakeGeminiKeyThreeForOfflineTest3"
        all_secrets = [gem_1, groq_1, gem_2, gem_3]

        with tempfile.TemporaryDirectory() as tmp:
            meta_path = Path(tmp) / "creds.json"
            audit_path = Path(tmp) / "creds_audit.jsonl"
            mgr, bound_store = reg_cli.create_credential_manager(
                metadata_path=meta_path,
                audit_log_path=audit_path,
                secret_store=store,
            )

            seen_prompts: list[str] = []
            inputs = iter(["Gemini", "y", "Groq", "y", "gemini", "n"])
            secrets = iter([gem_1, groq_1, gem_2])
            out = io.StringIO()

            def _capture_input(prompt: str) -> str:
                seen_prompts.append(prompt)
                return next(inputs)

            def _capture_secret(prompt: str) -> str:
                seen_prompts.append(prompt)
                return next(secrets)

            created = reg_cli.register_interactive(
                mgr,
                secret_store=bound_store,
                input_fn=_capture_input,
                secret_prompt_fn=_capture_secret,
                out=out,
            )

            self.assertEqual(len(created), 3)
            self.assertEqual([c["alias"] for c in created], ["gemini-key-001", "groq-key-001", "gemini-key-002"])
            self.assertEqual(created[0]["quota_domain"], "gemini:default")
            self.assertEqual(created[1]["quota_domain"], "groq:default")

            # Ensure exact minimal prompt set — no alias/primary/secondary/quota prompts
            self.assertEqual(
                seen_prompts,
                [
                    "Select provider (Gemini / Groq): ",
                    "Paste your API key: ",
                    "Add another API key? (y/n): ",
                    "Select provider (Gemini / Groq): ",
                    "Paste your API key: ",
                    "Add another API key? (y/n): ",
                    "Select provider (Gemini / Groq): ",
                    "Paste your API key: ",
                    "Add another API key? (y/n): ",
                ],
            )

            # Verify restarting manager increments to gemini-key-003 for a 3rd key seamlessly
            reloaded, reloaded_store = reg_cli.create_credential_manager(
                metadata_path=meta_path,
                audit_log_path=audit_path,
                secret_store=store,
            )
            inputs2 = iter(["gemini", "n"])
            secrets2 = iter([gem_3])
            created2 = reg_cli.register_interactive(
                reloaded,
                secret_store=reloaded_store,
                input_fn=lambda _p: next(inputs2),
                secret_prompt_fn=lambda _p: next(secrets2),
                out=out,
            )
            self.assertEqual([c["alias"] for c in created2], ["gemini-key-003"])

            # Verify secrets in fake Keychain without argv leakage
            self.assertEqual(fake_sec.items[("suraksha.llm.gemini", "gemini-key-001")], gem_1)
            self.assertEqual(fake_sec.items[("suraksha.llm.groq", "groq-key-001")], groq_1)
            self.assertEqual(fake_sec.items[("suraksha.llm.gemini", "gemini-key-002")], gem_2)
            self.assertEqual(fake_sec.items[("suraksha.llm.gemini", "gemini-key-003")], gem_3)
            for argv in fake_sec.argv_history:
                for s in all_secrets:
                    self.assertNotIn(s, " ".join(argv))

            # Verify files (0o600) and outputs never contain raw secrets
            out_text = out.getvalue()
            meta_raw = meta_path.read_text(encoding="utf-8")
            audit_raw = audit_path.read_text(encoding="utf-8")
            for blob in (out_text, meta_raw, audit_raw):
                for s in all_secrets:
                    self.assertNotIn(s, blob)
            self.assertIn("[REDACTED]", out_text)
            self.assertEqual(stat.S_IMODE(os.stat(meta_path).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(audit_path).st_mode), 0o600)

            # List, verify, enable, disable work seamlessly with auto-generated aliases
            list_out = io.StringIO()
            self.assertEqual(reg_cli.list_credentials_safe(reloaded, out=list_out), 0)
            self.assertEqual(json.loads(list_out.getvalue())["count"], 4)

            ver_out = io.StringIO()
            self.assertEqual(reg_cli.verify_credentials_safe(reloaded, out=ver_out), 0)
            ver_data = json.loads(ver_out.getvalue())
            self.assertTrue(ver_data["all_ok"])
            self.assertTrue(all(item["secret_status"] == "[REDACTED]" for item in ver_data["verified"]))
            for s in all_secrets:
                self.assertNotIn(s, ver_out.getvalue())

            reloaded.disable_credential(provider="gemini", alias="gemini-key-002")
            self.assertFalse(reloaded.get_credential_metadata(provider="gemini", alias="gemini-key-002").enabled)
            reloaded.enable_credential(provider="gemini", alias="gemini-key-002")
            self.assertTrue(reloaded.get_credential_metadata(provider="gemini", alias="gemini-key-002").enabled)

    def test_auto_increment_skips_preexisting_keychain_and_redacts_errors(self) -> None:
        fake_sec = _FakeSecurityBinary()
        fake_sec.items[("suraksha.llm.gemini", "gemini-key-001")] = "AIzaSyPreexistingKeyOne000000001"
        fake_sec.items[("suraksha.llm.gemini", "gemini-key-002")] = "AIzaSyPreexistingKeyTwo000000002"
        store = CompositeSecretStore({"keychain": MacOSKeychainSecretStore(runner=fake_sec)})

        with tempfile.TemporaryDirectory() as tmp:
            meta_path = Path(tmp) / "creds.json"
            audit_path = Path(tmp) / "creds_audit.jsonl"
            mgr, bound_store = reg_cli.create_credential_manager(
                metadata_path=meta_path,
                audit_log_path=audit_path,
                secret_store=store,
            )

            # Empty secret skips cleanly; next valid registration skips occupied 001 & 002 -> gemini-key-003
            inputs = iter(["gemini", "y", "gemini", "n"])
            secrets = iter(["", "AIzaSyFreshKeyThree0000000000003"])
            out = io.StringIO()
            created = reg_cli.register_interactive(
                mgr,
                secret_store=bound_store,
                input_fn=lambda _p: next(inputs),
                secret_prompt_fn=lambda _p: next(secrets),
                out=out,
            )
            self.assertEqual([c["alias"] for c in created], ["gemini-key-003"])
            self.assertEqual(fake_sec.items[("suraksha.llm.gemini", "gemini-key-001")], "AIzaSyPreexistingKeyOne000000001")
            self.assertEqual(fake_sec.items[("suraksha.llm.gemini", "gemini-key-002")], "AIzaSyPreexistingKeyTwo000000002")

            # Keychain store error never prints secret
            fake_sec.fail_next_add = True
            fail_secret = "gsk_SecretThatMustStayHiddenOnError999"
            inputs_err = iter(["groq", "n"])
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

    def test_cli_rejects_secret_flag_and_main_subcommands_work_with_auto_aliases(self) -> None:
        parser = reg_cli.build_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(["--secret", "AIzaShouldBeRejected"])

        with tempfile.TemporaryDirectory() as tmp:
            meta_path = Path(tmp) / "creds.json"
            meta_path.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "credentials": [
                            {
                                "credential_id": "cred-g1",
                                "provider": "gemini",
                                "alias": "gemini-key-001",
                                "secret_reference": "keychain://suraksha.llm.gemini/gemini-key-001",
                                "enabled": True,
                                "quota_domain": "gemini:default",
                                "priority": 100,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(reg_cli.main(["--action", "list", "--metadata-path", str(meta_path)]), 0)
            self.assertEqual(
                reg_cli.main(
                    ["--action", "disable", "--provider", "gemini", "--alias", "gemini-key-001", "--metadata-path", str(meta_path)]
                ),
                0,
            )
            self.assertEqual(
                reg_cli.main(
                    ["--action", "enable", "--provider", "gemini", "--alias", "gemini-key-001", "--metadata-path", str(meta_path)]
                ),
                0,
            )
            self.assertEqual(
                reg_cli.main(
                    ["--action", "enable", "--provider", "gemini", "--alias", "gemini-key-999", "--metadata-path", str(meta_path)]
                ),
                1,
            )


if __name__ == "__main__":
    unittest.main()
