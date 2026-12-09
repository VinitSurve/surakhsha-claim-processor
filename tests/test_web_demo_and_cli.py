"""Tests for Suraksha CLI, package entrypoint, local HTTP web UI, and upload/authority security."""

from __future__ import annotations

import base64
import json
import stat
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from suraksha_claim_processor import main as pkg_main
from suraksha_claim_processor.cli import main as cli_main
from suraksha_claim_processor.human_review import WORKFLOW_PENDING_HUMAN_DECISION
from suraksha_claim_processor.web_demo import (
    DemoInputError,
    sanitize_upload_filename,
    start_demo_server,
    validate_claim_id,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _http_json(url: str, *, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = json.loads(exc.read().decode("utf-8"))
        return exc.code, body


class TestCliAndWebDemoSecurity(unittest.TestCase):
    """Verify CLI subcommands, local HTTP demo endpoints, upload traversal guards, and authority controls."""

    def test_cli_entrypoints_and_cost_scenarios(self) -> None:
        self.assertEqual(pkg_main(["scenarios"]), 0)
        self.assertEqual(cli_main(["cost", "--days", "25"]), 0)

        with tempfile.TemporaryDirectory() as tmp:
            audit_file = Path(tmp) / "cli_audit.jsonl"
            rc = cli_main(
                [
                    "process",
                    "--claim-id",
                    "C-7781",
                    "--officer-id",
                    "OFFICER-101",
                    "--decision",
                    "APPROVED_WITH_DEDUCTIONS",
                    "--reason",
                    "Verified CLI adjudication",
                    "--audit-log",
                    str(audit_file),
                ]
            )
            self.assertEqual(rc, 0)
            self.assertEqual(stat.S_IMODE(audit_file.stat().st_mode), 0o600)
            lines = audit_file.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            rec = json.loads(lines[0])
            self.assertEqual(rec["decision"], "APPROVED_WITH_DEDUCTIONS")
            self.assertEqual(rec["approved_payout"], 63000.0)

    def test_path_traversal_and_filename_sanitization(self) -> None:
        for bad_id in ("../etc", "C-7781/../../x", "a\\b", "", "bad id!"):
            with self.assertRaises(DemoInputError, msg=bad_id):
                validate_claim_id(bad_id)

        for bad_name in (
            "../../etc/passwd",
            "../evil.pdf",
            "subdir/hospital_bill.pdf",
            r"C:\fakepath\claim_form.pdf",
            "bad\x00.pdf",
            "script.exe",
            "empty",
            "..",
        ):
            with self.assertRaises(DemoInputError, msg=bad_name):
                sanitize_upload_filename(bad_name)

        self.assertEqual(sanitize_upload_filename("hospital_bill.pdf"), "hospital_bill.pdf")
        self.assertEqual(sanitize_upload_filename("claim_form.png"), "claim_form.png")

    def test_web_demo_end_to_end_catalog_upload_and_authority_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            audit_file = Path(tmp) / "web_audit.jsonl"
            srv = start_demo_server(host="127.0.0.1", port=0, audit_log_path=audit_file, background=True)
            assert srv is not None
            try:
                # 1. HTML dashboard renders clean UI elements
                with urllib.request.urlopen(f"{srv.base_url}/", timeout=5.0) as html_resp:
                    self.assertEqual(html_resp.status, 200)
                    html_text = html_resp.read().decode("utf-8")
                self.assertIn("Suraksha Health Insurance", html_text)
                self.assertIn("Authorized Human Officer Adjudication", html_text)

                # 2. Health, cost, and catalog endpoints expose safe non-secret state
                st_h, health = _http_json(f"{srv.base_url}/api/health")
                self.assertEqual(st_h, 200)
                self.assertEqual(health["privacy_policy"], "LOCAL_ONLY_SENSITIVE_DEFAULT")
                self.assertFalse(health["cloud_transmission_enabled"])
                self.assertEqual(health["mac_max_ollama_rss_gb"], 6.5)

                st_cost, cost = _http_json(f"{srv.base_url}/api/cost")
                self.assertEqual(st_cost, 200)
                self.assertAlmostEqual(cost["assignment_comparison"]["planner_executor"]["total_cost_per_claim_inr"], 2.254, places=4)

                st_cat, cat = _http_json(f"{srv.base_url}/api/claims/catalog")
                self.assertEqual(st_cat, 200)
                self.assertTrue(any(c["claim_id"] == "C-7781" for c in cat["claims"]))

                # 3. Evaluate built-in valid deduction claim C-7781 -> PENDING_HUMAN_DECISION & INR 63,000
                st_c, c7781 = _http_json(
                    f"{srv.base_url}/api/claims/evaluate",
                    method="POST",
                    payload={"claim_id": "C-7781"},
                )
                self.assertEqual(st_c, 200)
                self.assertEqual(c7781["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
                self.assertIsNone(c7781["final_decision"])
                self.assertEqual(c7781["provisional_payout"], 63000.0)
                self.assertEqual(len(c7781["plan_dag"]["tasks"]), 5)

                # 4. Evaluate built-in missing-doc claim CLM-0218 -> escalated cleanly
                st_m, missing_res = _http_json(
                    f"{srv.base_url}/api/claims/evaluate",
                    method="POST",
                    payload={"claim_id": "CLM-0218"},
                )
                self.assertEqual(st_m, 200)
                self.assertEqual(missing_res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
                self.assertEqual(missing_res["provisional_payout"], 0.0)
                self.assertIn("hospital_bill", missing_res["missing_documents"])

                # 5. Non-human actor rejected cleanly (HTTP 403) without bypassing HumanDecisionAuditLog
                st_bad_actor, bad_actor = _http_json(
                    f"{srv.base_url}/api/claims/decision",
                    method="POST",
                    payload={
                        "claim_id": "C-7781",
                        "officer_id": "AUTO-BOT-1",
                        "decision": "REJECTED",
                        "decision_reason": "Unauthorized automation attempt",
                    },
                )
                self.assertEqual(st_bad_actor, 403)
                self.assertIn("error", bad_actor)

                # 6. Authorized officer records final decision & audit log is 0o600
                st_ok_dec, decided = _http_json(
                    f"{srv.base_url}/api/claims/decision",
                    method="POST",
                    payload={
                        "claim_id": "C-7781",
                        "officer_id": "OFFICER-101",
                        "decision": "APPROVED_WITH_DEDUCTIONS",
                        "decision_reason": "Verified room-rent deduction and co-pay",
                    },
                )
                self.assertEqual(st_ok_dec, 200)
                self.assertEqual(decided["final_decision"], "APPROVED_WITH_DEDUCTIONS")
                self.assertEqual(decided["approved_payout"], 63000.0)
                self.assertEqual(stat.S_IMODE(audit_file.stat().st_mode), 0o600)

                # 7. Upload endpoint processes real synthetic PDFs & blocks unsafe filenames/traversal
                c7781_docs = REPO_ROOT / "data" / "case_studies" / "C-7781" / "documents"
                files_payload = [
                    {
                        "filename": p.name,
                        "content_base64": base64.b64encode(p.read_bytes()).decode("ascii"),
                    }
                    for p in sorted(c7781_docs.glob("*.pdf"))
                ]
                st_up, up_res = _http_json(
                    f"{srv.base_url}/api/claims/submit",
                    method="POST",
                    payload={"claim_id": "SYNTH-UP-7781", "files": files_payload},
                )
                self.assertEqual(st_up, 200)
                self.assertEqual(up_res["workflow_status"], WORKFLOW_PENDING_HUMAN_DECISION)
                self.assertEqual(up_res["provisional_payout"], 63000.0)

                st_trav, trav_res = _http_json(
                    f"{srv.base_url}/api/claims/submit",
                    method="POST",
                    payload={
                        "claim_id": "../escape",
                        "files": files_payload[:1],
                    },
                )
                self.assertEqual(st_trav, 400)
                self.assertIn("Invalid claim_id", trav_res["error"])

                st_ext, ext_res = _http_json(
                    f"{srv.base_url}/api/claims/submit",
                    method="POST",
                    payload={
                        "claim_id": "SYNTH-BAD-EXT",
                        "files": [{"filename": "malware.exe", "content_base64": base64.b64encode(b"MZ").decode("ascii")}],
                    },
                )
                self.assertEqual(st_ext, 400)
                self.assertIn("Unsupported file extension", ext_res["error"])
            finally:
                srv.stop()


if __name__ == "__main__":
    unittest.main()
