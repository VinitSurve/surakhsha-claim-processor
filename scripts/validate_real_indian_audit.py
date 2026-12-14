#!/usr/bin/env python3
"""Automated integrity, provenance, SHA-256, and executor-honesty validator for data/real_indian/."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import jsonschema

REPO_ROOT = Path(__file__).resolve().parent.parent
INDIAN_ROOT = REPO_ROOT / "data" / "real_indian"

REQUIRED_DOCS = (
    INDIAN_ROOT / "README.md",
    REPO_ROOT / "data" / "real_us_cms" / "README.md",
    INDIAN_ROOT / "documentation" / "PROVENANCE_AND_LICENSE_REPORT.md",
    INDIAN_ROOT / "documentation" / "IIB_DATASET_INVESTIGATION.md",
    INDIAN_ROOT / "documentation" / "IRDAI_ACCESS_REPORT.md",
    INDIAN_ROOT / "documentation" / "PMJAY_NHA_INVESTIGATION.md",
    INDIAN_ROOT / "documentation" / "DOCUMENT_LEVEL_INVESTIGATION.md",
    INDIAN_ROOT / "documentation" / "FIELD_COMPATIBILITY_MATRIX.md",
    INDIAN_ROOT / "documentation" / "EXECUTOR_SUITABILITY_REPORT.md",
    INDIAN_ROOT / "documentation" / "DATA_QUALITY_AND_ADAPTER_PROPOSAL.md",
    INDIAN_ROOT / "documentation" / "ACCESS_REQUEST_DRAFTS.md",
)

REQUIRED_MANIFESTS = (
    INDIAN_ROOT / "manifests" / "real_indian_dataset_manifest.json",
    INDIAN_ROOT / "manifests" / "real_indian_audit.schema.json",
    INDIAN_ROOT / "manifests" / "download_log.json",
    INDIAN_ROOT / "manifests" / "provenance_summary.json",
    INDIAN_ROOT / "manifests" / "field_compatibility_matrix.json",
    INDIAN_ROOT / "manifests" / "executor_suitability.json",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_real_indian_audit(*, require_raw_downloads: bool = False) -> dict[str, Any]:
    """Validate all manifests, schemas, SHA-256 digests, and strict anti-fabrication invariants."""
    errors: list[str] = []

    for req in (*REQUIRED_DOCS, *REQUIRED_MANIFESTS):
        if not req.exists():
            errors.append(f"Missing required audit file: {req.relative_to(REPO_ROOT)}")

    if errors:
        return {"validation_passed": False, "errors": errors}

    manifest = json.loads((INDIAN_ROOT / "manifests" / "real_indian_dataset_manifest.json").read_text(encoding="utf-8"))
    schema = json.loads((INDIAN_ROOT / "manifests" / "real_indian_audit.schema.json").read_text(encoding="utf-8"))
    download_log = json.loads((INDIAN_ROOT / "manifests" / "download_log.json").read_text(encoding="utf-8"))
    provenance = json.loads((INDIAN_ROOT / "manifests" / "provenance_summary.json").read_text(encoding="utf-8"))
    compat = json.loads((INDIAN_ROOT / "manifests" / "field_compatibility_matrix.json").read_text(encoding="utf-8"))
    executors = json.loads((INDIAN_ROOT / "manifests" / "executor_suitability.json").read_text(encoding="utf-8"))

    schema_errs = [e.message for e in jsonschema.Draft202012Validator(schema).iter_errors(manifest)]
    errors.extend(f"Manifest schema error: {msg}" for msg in schema_errs)

    # Verify strict anti-fabrication invariants
    acq = manifest["acquisition_summary"]
    if acq["genuine_indian_structured_claims_acquired"] != 0:
        errors.append("Expected 0 downloaded structured Indian claims given current access blocks")
    if acq["genuine_indian_cashless_document_packages_acquired"] != 0:
        errors.append("Expected 0 genuine 5-PDF Indian cashless claim packages")
    if acq["synthetics_or_fabricated_records_included"] != 0:
        errors.append("synthetics_or_fabricated_records_included must be 0")

    # Verify processed/ and documents/ contain no fabricated files
    for subdir in ("processed", "documents"):
        dpath = INDIAN_ROOT / subdir
        if dpath.exists():
            leftovers = [str(p.relative_to(REPO_ROOT)) for p in dpath.rglob("*") if p.is_file()]
            if leftovers:
                errors.append(f"Unexpected claim files in {subdir}/: {leftovers}")

    # Verify local downloaded reference SHA-256 digests
    verified_raw = 0
    missing_raw = 0
    for item in download_log.get("downloaded_artifacts", []):
        rel_path = item["relative_path"]
        fpath = REPO_ROOT / rel_path
        if not fpath.exists():
            missing_raw += 1
            if require_raw_downloads:
                errors.append(f"Missing downloaded raw artifact: {rel_path}")
            continue
        actual_bytes = fpath.stat().st_size
        if actual_bytes != item["bytes"]:
            errors.append(f"Byte-size mismatch for {rel_path}: expected {item['bytes']}, got {actual_bytes}")
        actual_sha = _sha256_file(fpath)
        if actual_sha != item["sha256"]:
            errors.append(f"SHA-256 mismatch for {rel_path}: expected {item['sha256']}, got {actual_sha}")
        verified_raw += 1

    # Verify provenance exclusions
    by_id = {s["source_id"]: s for s in provenance.get("sources", [])}
    for sid in (
        "IIB_IRDAI_F15_REPO",
        "ISB_AMPBA_POLARIS_CAPSTONE",
        "IRDAI_SAMPLEDATA_F15",
        "NHA_PMJAY_SDE_HBP_NHCX",
        "CIO_OMBUDSMAN_MEDICLAIM_BOOKS",
        "SGPGI_ICDSR_GITHUB",
        "HOSPITAL_TPA_PARTNER_DIRECT",
        "INTERNET_OPEN_REPO_REJECTS",
    ):
        if sid not in by_id:
            errors.append(f"Missing provenance source entry: {sid}")
        elif by_id[sid]["genuine_claims_acquired"] != 0:
            errors.append(f"Source {sid} must report 0 acquired cashless claims, got {by_id[sid]['genuine_claims_acquired']}")

    us_cms = by_id.get("EXISTING_US_CMS_MEDICARE")
    if not us_cms or us_cms.get("genuine_claims_acquired") != 1000 or us_cms.get("indian_claims") is not False:
        errors.append("EXISTING_US_CMS_MEDICARE must remain cleanly separated with 1000 non-Indian claims")

    # Verify compatibility matrix & executor coverage
    categories = {row["category"] for row in compat.get("fields", [])}
    required_cats = {"Claim", "Policy", "Medical", "Financial", "Document"}
    if not required_cats.issubset(categories):
        errors.append(f"Compatibility matrix missing categories: {sorted(required_cats - categories)}")
    if len(compat.get("fields", [])) < 35:
        errors.append(f"Compatibility matrix must map >=35 fields, found {len(compat.get('fields', []))}")

    exec_map = executors.get("executors", {})
    for ex_name in (
        "DocumentExtractionExecutor",
        "PolicyCheckExecutor",
        "MedicalCodeCheckExecutor",
        "FraudScoreExecutor",
        "PayoutCalculatorExecutor",
        "EndToEndPipeline",
    ):
        if ex_name not in exec_map:
            errors.append(f"Executor suitability report missing {ex_name}")

    return {
        "validation_passed": len(errors) == 0,
        "errors": errors,
        "reference_artifacts_logged": len(download_log.get("downloaded_artifacts", [])),
        "reference_artifacts_sha256_verified": verified_raw,
        "reference_artifacts_absent_locally": missing_raw,
        "ombudsman_books_verified_http_200": acq["genuine_indian_ombudsman_award_volumes_verified_http_200"],
        "ombudsman_unique_cases_audited": acq["genuine_indian_ombudsman_unique_cases_audited_locally"],
        "fields_mapped": len(compat.get("fields", [])),
    }


def main() -> int:
    report = validate_real_indian_audit(require_raw_downloads=False)
    print(json.dumps(report, indent=2))
    return 0 if report["validation_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
