"""Offline integrity, provenance, and executor-honesty tests for data/real_indian/."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from validate_real_indian_audit import validate_real_indian_audit

INDIAN_ROOT = REPO_ROOT / "data" / "real_indian"


class TestRealIndianAuditIntegrity(unittest.TestCase):
    def test_manifests_schema_compatibility_and_governance(self) -> None:
        report = validate_real_indian_audit(require_raw_downloads=False)
        self.assertTrue(report["validation_passed"], msg=str(report["errors"]))
        self.assertEqual(report["reference_artifacts_logged"], 17)
        self.assertEqual(report["ombudsman_books_verified_http_200"], 19)
        self.assertEqual(report["ombudsman_unique_cases_audited"], 449)
        self.assertGreaterEqual(report["fields_mapped"], 37)

    def test_local_reference_artifacts_sha256_when_present(self) -> None:
        raw_root = INDIAN_ROOT / "raw"
        if not raw_root.exists() or not any(raw_root.rglob("*")):
            self.skipTest("Gitignored reference artifacts not downloaded locally")
        report = validate_real_indian_audit(require_raw_downloads=True)
        self.assertTrue(report["validation_passed"], msg=str(report["errors"]))
        self.assertEqual(report["reference_artifacts_sha256_verified"], 17)
        self.assertEqual(report["reference_artifacts_absent_locally"], 0)

    def test_honest_separation_of_us_cms_ombudsman_and_synthetic_rejects(self) -> None:
        prov = json.loads((INDIAN_ROOT / "manifests" / "provenance_summary.json").read_text(encoding="utf-8"))
        by_id = {s["source_id"]: s for s in prov["sources"]}

        self.assertEqual(by_id["CIO_OMBUDSMAN_MEDICLAIM_BOOKS"]["classification"], "OFFICIAL_OMBUDSMAN_DISPUTE_NARRATIVE")
        self.assertEqual(by_id["CIO_OMBUDSMAN_MEDICLAIM_BOOKS"]["genuine_claims_acquired"], 0)
        self.assertEqual(by_id["CIO_OMBUDSMAN_MEDICLAIM_BOOKS"]["partial_dispute_award_narratives_audited"], 449)
        self.assertEqual(by_id["INTERNET_OPEN_REPO_REJECTS"]["classification"], "EXCLUDED_SYNTHETIC_OR_UNVERIFIED")
        self.assertEqual(by_id["INTERNET_OPEN_REPO_REJECTS"]["genuine_claims_acquired"], 0)
        self.assertEqual(by_id["EXISTING_US_CMS_MEDICARE"]["genuine_claims_acquired"], 1000)
        self.assertFalse(by_id["EXISTING_US_CMS_MEDICARE"]["indian_claims"])

    def test_executor_suitability_and_unsent_request_drafts(self) -> None:
        ex_doc = json.loads((INDIAN_ROOT / "manifests" / "executor_suitability.json").read_text(encoding="utf-8"))["executors"]
        self.assertEqual(ex_doc["EndToEndPipeline"]["verdict"], "NOT_EVALUABLE_FROM_PUBLIC_OPEN_SOURCES")
        self.assertEqual(ex_doc["DocumentExtractionExecutor"]["iib_irdai_f15"]["status"], "NOT_EVALUABLE")

        drafts = (INDIAN_ROOT / "documentation" / "ACCESS_REQUEST_DRAFTS.md").read_text(encoding="utf-8")
        for heading in ("Draft 1", "Draft 2", "Draft 3", "Draft 4", "DPDP Act"):
            self.assertIn(heading, drafts)


if __name__ == "__main__":
    unittest.main()
