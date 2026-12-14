"""Automated integrity, provenance, and leakage tests for the acquired real-world dataset."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from validate_real_dataset import validate_real_dataset


class TestRealClaimsDatasetIntegrity(unittest.TestCase):
    def test_real_dataset_passes_all_provenance_schema_and_leakage_checks(self) -> None:
        manifest_path = REPO_ROOT / "data" / "real" / "manifests" / "real_dataset_manifest.json"
        if not manifest_path.exists():
            self.skipTest("data/real/manifests not generated")
        raw_csv = (
            REPO_ROOT
            / "data"
            / "real"
            / "raw"
            / "cms"
            / "inpatient_2008"
            / "extracted"
            / "2008_BSA_Inpatient_Claims_PUF.csv"
        )
        if not raw_csv.exists():
            self.skipTest("Raw CMS BSA Inpatient CSV not downloaded locally")

        report = validate_real_dataset()
        self.assertTrue(report["validation_passed"], msg=str(report["errors"]))
        self.assertEqual(report["verified_real_claims"], 1000)
        self.assertEqual(report["unique_claim_ids"], 1000)
        self.assertEqual(report["schema_errors"], 0)
        self.assertEqual(report["claim_id_overlap_across_splits"], 0)
        self.assertEqual(report["feature_group_overlap_across_splits"], 0)
        self.assertEqual(report["synthetic_overlap"], 0)

    def test_non_claim_aggregated_and_synthetic_sources_excluded_from_count(self) -> None:
        prov = json.loads(
            (REPO_ROOT / "data" / "real" / "manifests" / "provenance_summary.json").read_text(encoding="utf-8")
        )
        by_id = {s["source_id"]: s for s in prov["sources"]}

        self.assertEqual(by_id["CMS_2008_BSA_INPATIENT_PUF"]["classification"], "REAL_DEIDENTIFIED")
        self.assertEqual(by_id["CMS_2008_BSA_INPATIENT_PUF"]["selected_benchmark_claims"], 1000)

        for agg_id in (
            "CMS_2010_BSA_OUTPATIENT_PUF",
            "CMS_2010_BSA_CARRIER_PUF",
            "CMS_2010_BSA_DME_PUF",
        ):
            self.assertEqual(by_id[agg_id]["classification"], "REAL_AGGREGATED")
            self.assertEqual(by_id[agg_id]["valid_real_claims"], 0)

        self.assertEqual(by_id["CMS_DE_SYNPUF_SAMPLE1"]["classification"], "SYNTHETIC")
        self.assertEqual(by_id["CMS_DE_SYNPUF_SAMPLE1"]["valid_real_claims"], 0)

        self.assertEqual(by_id["KAGGLE_UNVERIFIED_CANDIDATES"]["classification"], "UNKNOWN_PROVENANCE")
        self.assertEqual(by_id["KAGGLE_UNVERIFIED_CANDIDATES"]["valid_real_claims"], 0)

    def test_missing_procedures_and_unsupported_suraksha_fields_stay_null(self) -> None:
        proc_path = (
            REPO_ROOT
            / "data"
            / "real"
            / "processed"
            / "us_cms_medicare"
            / "verified_real_claims_1000.jsonl"
        )
        if not proc_path.exists():
            self.skipTest("Processed real claims JSONL not generated")

        lines = [json.loads(ln) for ln in proc_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        self.assertEqual(len(lines), 1000)
        missing_proc_count = sum(1 for r in lines if r["raw_cms_fields"]["IP_CLM_ICD9_PRCDR_CD"] is None)
        self.assertEqual(missing_proc_count, 512)

        for r in lines:
            self.assertFalse(r["is_synthetic"])
            self.assertEqual(r["currency"], "USD")
            comp = r["suraksha_compatibility"]
            self.assertIsNone(comp["billed_amount"])
            self.assertIsNone(comp["allowed_amount"])
            self.assertIsNone(comp["individual_insurer_payment"])
            self.assertIsNone(comp["policy_id"])
            self.assertIsNone(comp["room_rent_limit"])
            self.assertIsNone(comp["co_payment_pct"])
            self.assertEqual(comp["supporting_documents"], [])
            ev = r["executor_evaluability"]
            self.assertEqual(ev["document_extraction"], "NOT_EVALUABLE")
            self.assertEqual(ev["policy_check"], "NOT_EVALUABLE")
            self.assertEqual(ev["fraud_score"], "NOT_EVALUABLE")
            self.assertEqual(ev["payout_calculator"], "NOT_EVALUABLE")
