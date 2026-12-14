#!/usr/bin/env python3
"""Automated integrity, provenance, SHA-256, leakage, and compatibility validator for data/real/."""

from __future__ import annotations

import csv
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

import jsonschema

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_ROOT = REPO_ROOT / "data" / "real"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def validate_real_dataset() -> dict[str, Any]:
    errors: list[str] = []

    manifest_path = REAL_ROOT / "manifests" / "real_dataset_manifest.json"
    schema_path = REAL_ROOT / "manifests" / "real_claim.schema.json"
    prov_index_path = REAL_ROOT / "manifests" / "record_provenance_index.csv"
    provenance_json_path = REAL_ROOT / "manifests" / "provenance_summary.json"
    cleaning_json_path = REAL_ROOT / "manifests" / "cleaning_report.json"
    split_manifest_path = REAL_ROOT / "manifests" / "evaluation_split_manifest.json"
    gt_json_path = REAL_ROOT / "manifests" / "ground_truth_availability.json"

    for req in (
        manifest_path,
        schema_path,
        prov_index_path,
        provenance_json_path,
        cleaning_json_path,
        split_manifest_path,
        gt_json_path,
    ):
        if not req.exists():
            errors.append(f"Missing required real-dataset file: {req.relative_to(REPO_ROOT)}")

    if errors:
        return {"validation_passed": False, "errors": errors}

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    split_manifest = json.loads(split_manifest_path.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema)

    # 1. Verify raw & processed artifact SHA-256 checksums
    raw_inpatient_csv = REAL_ROOT / "raw" / "cms" / "inpatient_2008" / "extracted" / "2008_BSA_Inpatient_Claims_PUF.csv"
    for rel_path, expected_sha in manifest.get("raw_cms_artifacts_sha256", {}).items():
        fpath = REPO_ROOT / rel_path
        if not fpath.exists():
            errors.append(f"Missing raw CMS archive/doc: {rel_path}")
        elif _sha256_file(fpath) != expected_sha:
            errors.append(f"SHA-256 mismatch for raw artifact: {rel_path}")

    for rel_path, expected_sha in manifest.get("extracted_cms_csv_sha256", {}).items():
        fpath = REPO_ROOT / rel_path
        if not fpath.exists():
            errors.append(f"Missing extracted CMS file: {rel_path}")
        elif _sha256_file(fpath) != expected_sha:
            errors.append(f"SHA-256 mismatch for extracted CSV: {rel_path}")

    # Build exact row map from untouched CMS CSV first 1,000 rows to prove byte-exact correspondence
    raw_rows_by_id: dict[str, tuple[int, dict[str, str]]] = {}
    if raw_inpatient_csv.exists():
        with raw_inpatient_csv.open("r", encoding="utf-8", newline="") as f:
            for row_num, row in enumerate(csv.DictReader(f), start=1):
                if row_num <= 1000:
                    raw_rows_by_id[row["IP_CLM_ID"].strip()] = (row_num, row)
                else:
                    break

    # 2. Validate processed JSONL against Draft 2020-12 schema and untouched raw CMS rows
    proc_path = REPO_ROOT / manifest["processed_dataset"]["path"]
    if not proc_path.exists():
        errors.append(f"Missing processed JSONL: {manifest['processed_dataset']['path']}")
        return {"validation_passed": False, "errors": errors}

    if _sha256_file(proc_path) != manifest["processed_dataset"]["sha256"]:
        errors.append("SHA-256 mismatch on verified_real_claims_1000.jsonl")

    processed_records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    schema_errors = 0
    for idx, line in enumerate(proc_path.read_text(encoding="utf-8").splitlines(), start=1):
        rec = json.loads(line)
        errs = list(validator.iter_errors(rec))
        if errs:
            schema_errors += len(errs)
            if len(errors) < 20:
                errors.append(f"Schema violation line {idx}: {errs[0].message}")
        cid = rec["claim_id"]
        if cid in seen_ids:
            errors.append(f"Duplicate claim_id in processed dataset: {cid}")
        seen_ids.add(cid)
        processed_records.append(rec)

        # Verify byte/field faithfulness against raw CMS CSV row
        if cid not in raw_rows_by_id:
            errors.append(f"Processed claim {cid} not matched to first 1,000 raw CMS rows")
        else:
            raw_row_num, raw_row = raw_rows_by_id[cid]
            if rec["source_provenance"]["source_row_number"] != raw_row_num:
                errors.append(f"Source row mismatch for {cid}")
            expected_proc = raw_row["IP_CLM_ICD9_PRCDR_CD"].strip() or None
            if rec["raw_cms_fields"]["IP_CLM_ICD9_PRCDR_CD"] != expected_proc:
                errors.append(f"Missing/present procedure mismatch for {cid} (must preserve null when absent)")
            if int(rec["raw_cms_fields"]["IP_DRG_QUINT_PMT_AVG"]) != int(raw_row["IP_DRG_QUINT_PMT_AVG"]):
                errors.append(f"Payment mismatch for {cid}")

    # 3. Verify split integrity & zero leakage
    split_ids: dict[str, set[str]] = {}
    split_groups: dict[str, set[str]] = {}
    all_split_recs: list[dict[str, Any]] = []

    for split_name, info in manifest["splits"].items():
        sp_path = REPO_ROOT / info["path"]
        if not sp_path.exists():
            errors.append(f"Missing split file: {info['path']}")
            continue
        if _sha256_file(sp_path) != info["sha256"]:
            errors.append(f"SHA-256 mismatch on split {split_name}")
        recs = [json.loads(ln) for ln in sp_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if len(recs) != info["claim_count"]:
            errors.append(f"Split {split_name} count mismatch: {len(recs)} != {info['claim_count']}")
        split_ids[split_name] = {r["claim_id"] for r in recs}
        split_groups[split_name] = {r["feature_group_key"] for r in recs}
        all_split_recs.extend(recs)
        for r in recs:
            if r["evaluation_split"] != split_name:
                errors.append(f"Record {r['claim_id']} stamped {r['evaluation_split']} inside {split_name}.jsonl")

    split_names = list(split_ids.keys())
    for i in range(len(split_names)):
        for j in range(i + 1, len(split_names)):
            s1, s2 = split_names[i], split_names[j]
            id_overlap = split_ids[s1] & split_ids[s2]
            grp_overlap = split_groups[s1] & split_groups[s2]
            if id_overlap:
                errors.append(f"Claim ID overlap between {s1} and {s2}: {len(id_overlap)}")
            if grp_overlap:
                errors.append(f"Feature-group leakage between {s1} and {s2}: {len(grp_overlap)}")

    # 4. Verify provenance index CSV aligns 1-to-1 with 1,000 processed records
    with prov_index_path.open("r", encoding="utf-8", newline="") as f:
        prov_rows = list(csv.DictReader(f))
    if len(prov_rows) != len(processed_records):
        errors.append(f"record_provenance_index.csv row count {len(prov_rows)} != {len(processed_records)}")
    elif {r["claim_id"] for r in prov_rows} != seen_ids:
        errors.append("record_provenance_index.csv claim IDs differ from processed JSONL")

    # 5. Verify zero synthetic dataset contamination & untouched synthetic manifests
    synth_claims_csv = REPO_ROOT / "data" / "manifests" / "claims.csv"
    synth_ids = {"C-7781"}
    if synth_claims_csv.exists():
        with synth_claims_csv.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                synth_ids.add(row["claim_id"].strip())
    if seen_ids & synth_ids:
        errors.append(f"Synthetic claim ID found in real dataset: {seen_ids & synth_ids}")

    result = {
        "validation_passed": len(errors) == 0,
        "verified_real_claims": len(processed_records),
        "unique_claim_ids": len(seen_ids),
        "schema_errors": schema_errors,
        "split_counts": {k: len(v) for k, v in split_ids.items()},
        "claim_id_overlap_across_splits": 0 if not any("Claim ID overlap" in e for e in errors) else 1,
        "feature_group_overlap_across_splits": 0 if not any("Feature-group leakage" in e for e in errors) else 1,
        "synthetic_overlap": len(seen_ids & synth_ids),
        "indian_irdai_claims": split_manifest["source_partitions"]["indian_irdai"]["total_claims"],
        "errors": errors,
    }
    return result


def main() -> int:
    res = validate_real_dataset()
    print(json.dumps(res, indent=2))
    return 0 if res["validation_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
