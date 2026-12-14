#!/usr/bin/env python3
"""Build, deduplicate, audit, and split the verified 1,000-claim real-world dataset.

Reads only untouched downloaded CMS BSA files under ``data/real/raw/cms/`` and their
official PDF/SAS documentation, audits data quality across all 588,415 Inpatient claims
(plus excluded aggregated 2010 BSA files and synthetic DE-SynPUF), extracts a deterministic
1,000-claim unbiased uniform sample via CMS FAQ #9 (`IP_CLM_ID` order), and emits:
  - ``data/real/documentation/cms_2008_inpatient_codebook.json``
  - ``data/real/processed/us_cms_medicare/verified_real_claims_1000.jsonl``
  - ``data/real/processed/us_cms_medicare/splits/{development,validation,held_out_test}.jsonl``
  - ``data/real/manifests/{real_dataset_manifest,cleaning_report,provenance_summary,evaluation_split_manifest,ground_truth_availability}.json``
  - ``data/real/manifests/record_provenance_index.csv``
"""

from __future__ import annotations

import collections
import csv
import datetime as dt
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path
from typing import Any

import pymupdf

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_ROOT = REPO_ROOT / "data" / "real"
RAW_CMS = REAL_ROOT / "raw" / "cms"
RAW_IRDAI = REAL_ROOT / "raw" / "irdai"
DOCS_DIR = REAL_ROOT / "documentation"
MANIFESTS_DIR = REAL_ROOT / "manifests"
PROCESSED_US = REAL_ROOT / "processed" / "us_cms_medicare"
PROCESSED_IN = REAL_ROOT / "processed" / "indian_irdai"

TARGET_REAL_CLAIMS = 1000

SEX_LABELS = {"1": "Male", "2": "Female"}
AGE_LABELS = {
    "1": "Under 65",
    "2": "65 - 69",
    "3": "70 - 74",
    "4": "75 - 79",
    "5": "80 - 84",
    "6": "85 & Older",
}
# Verified against Data Dictionary & Codebook (p.15), General Documentation (p.4), and FAQ (p.1).
# Note: BSA_Inpatient_Claims_PUF_2008.sas line 51-52 erroneously prints '2-3 days' / '4-7 days'.
LOS_LABELS_CODEBOOK = {
    "1": "1 day",
    "2": "2-4 days",
    "3": "5-7 days",
    "4": "8 or more days",
}
QUINTILE_LABELS = {
    "1": "Quintile 1 (Lowest payment quintile within Base DRG)",
    "2": "Quintile 2",
    "3": "Quintile 3",
    "4": "Quintile 4",
    "5": "Quintile 5 (Highest payment quintile within Base DRG)",
}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_cms_2008_inpatient_codebook() -> dict[str, Any]:
    """Parse official Base DRG, MS-DRG list, and ICD-9-CM 2-digit procedure descriptions."""
    cb_pdf = RAW_CMS / "inpatient_2008" / "2008_bsa_inpatient_claims_puf_datadic_cb.pdf"
    dug_zip = RAW_CMS / "inpatient_2008" / "2008_bsa_inpatient_claims_puf_dugzip.zip"

    doc = pymupdf.open(cb_pdf)
    pdf_text = "\n".join(doc[i].get_text("text") for i in range(1, 12))
    blocks = re.findall(r"(?m)^(\d{1,3})\s*\n([0-9;\s]+?)\n(.*?)\n([\d,]+)\s*\n([\d.]+%)", pdf_text, re.S)

    with zipfile.ZipFile(dug_zip) as zf:
        sas = zf.read("BSA_Inpatient_Claims_PUF_2008.sas").decode("utf-8", errors="replace")

    drg_block = re.search(r"Value DRGF(.*?);", sas, re.S | re.I).group(1)
    icd_block = re.search(r"Value\s+\$ICDF(.*?);", sas, re.S | re.I).group(1)
    sas_drg = {str(int(k)): v.strip() for k, v in re.findall(r"^\s*(\d+)\s*=\s*\"(.*?)\"", drg_block, re.M)}
    sas_icd = {
        k.strip(): v.strip()
        for k, v in re.findall(r"^\s*'([^']*)'\s*=\s*'(.*?)'", icd_block, re.M)
    }

    base_drgs: dict[str, dict[str, Any]] = {}
    for code, ms_raw, desc_raw, freq_str, pct_str in blocks:
        key = str(int(code))
        ms_list = [x.strip() for x in ms_raw.split(";") if x.strip()]
        pdf_desc = re.sub(r"\s+", " ", desc_raw).strip()
        base_drgs[key] = {
            "base_drg_code": int(key),
            "description": sas_drg.get(key) or pdf_desc,
            "codebook_description": pdf_desc,
            "included_ms_drg_codes": ms_list,
            "codebook_puf_frequency": int(freq_str.replace(",", "")),
            "codebook_puf_pct": pct_str,
        }

    # Include any code from SAS not matched by PDF regex (should be 0; safety net)
    for key, desc in sas_drg.items():
        if key not in base_drgs:
            base_drgs[key] = {
                "base_drg_code": int(key),
                "description": desc,
                "codebook_description": desc,
                "included_ms_drg_codes": [],
                "codebook_puf_frequency": None,
                "codebook_puf_pct": None,
            }

    icd9_procedures = {k: v for k, v in sorted(sas_icd.items()) if k != ""}

    return {
        "source_document": str(cb_pdf.relative_to(REPO_ROOT)),
        "source_document_sha256": _sha256_file(cb_pdf),
        "sas_program_zip": str(dug_zip.relative_to(REPO_ROOT)),
        "sas_program_sha256": _sha256_file(dug_zip),
        "documentation_inconsistency_note": (
            "CMS 2008 Inpatient Data Dictionary & Codebook (p.15), General Documentation (p.4), "
            "and FAQ (p.1) define IP_CLM_DAYS_CD as 1='1 day', 2='2-4 days', 3='5-7 days', 4='8 or more days'. "
            "The companion SAS program (BSA_Inpatient_Claims_PUF_2008.sas lines 51-52) erroneously defines LOSF "
            "as 2='2-3 days' and 3='4-7 days'. Suraksha uses the authoritative PDF Codebook/GenDoc definitions."
        ),
        "sex_codes": SEX_LABELS,
        "age_category_codes": AGE_LABELS,
        "los_category_codes": LOS_LABELS_CODEBOOK,
        "quintile_codes": QUINTILE_LABELS,
        "base_drgs": base_drgs,
        "icd9_2digit_procedures": icd9_procedures,
    }


def _audit_excluded_aggregated_csv(path: Path, count_col: str) -> dict[str, Any]:
    rows = 0
    total_units = 0
    with path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames or []
        for row in reader:
            rows += 1
            total_units += int(row[count_col])
    return {
        "file": str(path.relative_to(REPO_ROOT)),
        "sha256": _sha256_file(path),
        "columns": cols,
        "has_claim_id": any("clm_id" in c.lower() or "claim_id" in c.lower() for c in cols),
        "rows": rows,
        "count_column": count_col,
        "aggregated_entity_sum": total_units,
    }


def _audit_inpatient_full_and_sample(csv_path: Path, codebook: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Audit all 588,415 rows and build the first 1,000 uniform-ID claims without modification."""
    csv_sha = _sha256_file(csv_path)
    base_drgs = codebook["base_drgs"]
    icd9_procs = codebook["icd9_2digit_procedures"]

    total_rows = 0
    seen_ids: set[str] = set()
    dup_id_count = 0
    seen_full_rows: set[tuple[str, ...]] = set()
    dup_full_row_count = 0
    missing_counts: collections.Counter[str] = collections.Counter()
    invalid_counts: collections.Counter[str] = collections.Counter()
    zero_payment_claims: list[str] = []
    negative_payment_count = 0
    unmapped_drg = 0
    unmapped_icd = 0
    pmt_values: list[int] = []
    selected_records: list[dict[str, Any]] = []

    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames or []
        for row_num, row in enumerate(reader, start=1):
            total_rows += 1
            cid = row["IP_CLM_ID"].strip()
            if cid in seen_ids:
                dup_id_count += 1
            else:
                seen_ids.add(cid)

            tup = tuple(row[c] for c in cols)
            if tup in seen_full_rows:
                dup_full_row_count += 1
            else:
                seen_full_rows.add(tup)

            for c in cols:
                if row[c] is None or row[c].strip() == "":
                    missing_counts[c] += 1

            sex = row["BENE_SEX_IDENT_CD"].strip()
            age = row["BENE_AGE_CAT_CD"].strip()
            drg_raw = row["IP_CLM_BASE_DRG_CD"].strip()
            proc_raw = row["IP_CLM_ICD9_PRCDR_CD"].strip()
            days = row["IP_CLM_DAYS_CD"].strip()
            pmt_avg_raw = row["IP_DRG_QUINT_PMT_AVG"].strip()
            pmt_cd = row["IP_DRG_QUINT_PMT_CD"].strip()

            row_invalid = False
            if sex not in SEX_LABELS:
                invalid_counts["BENE_SEX_IDENT_CD"] += 1
                row_invalid = True
            if age not in AGE_LABELS:
                invalid_counts["BENE_AGE_CAT_CD"] += 1
                row_invalid = True
            if days not in LOS_LABELS_CODEBOOK:
                invalid_counts["IP_CLM_DAYS_CD"] += 1
                row_invalid = True
            if pmt_cd not in QUINTILE_LABELS:
                invalid_counts["IP_DRG_QUINT_PMT_CD"] += 1
                row_invalid = True

            try:
                drg_key = str(int(drg_raw))
                if drg_key not in base_drgs:
                    unmapped_drg += 1
                    row_invalid = True
            except ValueError:
                invalid_counts["IP_CLM_BASE_DRG_CD"] += 1
                row_invalid = True
                drg_key = drg_raw

            if proc_raw != "" and proc_raw not in icd9_procs:
                unmapped_icd += 1
                invalid_counts["IP_CLM_ICD9_PRCDR_CD"] += 1
                row_invalid = True

            try:
                pmt_val = int(pmt_avg_raw)
                pmt_values.append(pmt_val)
                if pmt_val < 0:
                    negative_payment_count += 1
                    row_invalid = True
                elif pmt_val == 0:
                    zero_payment_claims.append(cid)
            except ValueError:
                invalid_counts["IP_DRG_QUINT_PMT_AVG"] += 1
                row_invalid = True
                pmt_val = 0

            if len(selected_records) < TARGET_REAL_CLAIMS and not row_invalid:
                drg_info = base_drgs[drg_key]
                proc_code = proc_raw if proc_raw != "" else None
                proc_desc = icd9_procs[proc_code] if proc_code is not None else None
                feature_tuple_str = f"{sex}|{age}|{drg_key}|{proc_code or 'NONE'}|{days}|{pmt_cd}"
                selected_records.append(
                    {
                        "schema_version": "1.0-real",
                        "claim_id": cid,
                        "dataset_partition": "us_cms_medicare",
                        "provenance_classification": "REAL_DEIDENTIFIED",
                        "is_synthetic": False,
                        "reporting_year": 2008,
                        "currency": "USD",
                        "source_provenance": {
                            "source_id": "CMS_2008_BSA_INPATIENT",
                            "publisher": "Centers for Medicare & Medicaid Services (CMS), U.S. Department of Health and Human Services",
                            "dataset_title": "CMS 2008 Basic Stand Alone (BSA) Inpatient Claims Public Use File (PUF)",
                            "source_url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2008_bsa_inpatient_claims_puf.zip",
                            "source_file": str(csv_path.relative_to(REPO_ROOT)),
                            "source_file_sha256": csv_sha,
                            "source_row_number": row_num,
                            "original_record_id": cid,
                            "selection_method": "First 1,000 rows in CMS cryptographic IP_CLM_ID uniform random sort order (per CMS FAQ #9)",
                        },
                        "raw_cms_fields": {
                            "IP_CLM_ID": cid,
                            "BENE_SEX_IDENT_CD": int(sex),
                            "BENE_AGE_CAT_CD": int(age),
                            "IP_CLM_BASE_DRG_CD": int(drg_key),
                            "IP_CLM_ICD9_PRCDR_CD": proc_code,
                            "IP_CLM_DAYS_CD": int(days),
                            "IP_DRG_QUINT_PMT_AVG": pmt_val,
                            "IP_DRG_QUINT_PMT_CD": int(pmt_cd),
                        },
                        "decoded_cms_reference": {
                            "beneficiary_sex": SEX_LABELS[sex],
                            "beneficiary_age_category": AGE_LABELS[age],
                            "base_drg_description": drg_info["description"],
                            "included_ms_drg_codes": drg_info["included_ms_drg_codes"],
                            "icd9_primary_procedure_code_2digit": proc_code,
                            "icd9_primary_procedure_description": proc_desc,
                            "primary_procedure_present": proc_code is not None,
                            "length_of_stay_category": LOS_LABELS_CODEBOOK[days],
                            "drg_quintile_payment_tier": int(pmt_cd),
                            "drg_quintile_average_medicare_payment_usd": pmt_val,
                        },
                        "feature_group_key": hashlib.sha256(feature_tuple_str.encode("utf-8")).hexdigest()[:16],
                        "feature_tuple": feature_tuple_str,
                        "suraksha_compatibility": {
                            "billed_amount": None,
                            "allowed_amount": None,
                            "individual_insurer_payment": None,
                            "drg_quintile_avg_payment_usd": pmt_val,
                            "patient_responsibility": None,
                            "deductible": None,
                            "copayment": None,
                            "policy_id": None,
                            "sum_insured": None,
                            "room_rent_limit": None,
                            "co_payment_pct": None,
                            "consumables_covered": None,
                            "icd10_diagnosis_codes": None,
                            "supporting_documents": [],
                            "fraud_ground_truth": None,
                            "adjudication_decision_outcome": None,
                            "missing_policy_terms_reason": "US Medicare Fee-for-Service inpatient claim PUF; Indian IRDAI cashless policy rules and PDFs are not part of CMS data.",
                        },
                        "executor_evaluability": {
                            "document_extraction": "NOT_EVALUABLE",
                            "policy_check": "NOT_EVALUABLE",
                            "medical_code_check": "PARTIAL_US_DRG_ICD9_ONLY",
                            "fraud_score": "NOT_EVALUABLE",
                            "payout_calculator": "NOT_EVALUABLE",
                        },
                    }
                )

    sorted_pmt = sorted(pmt_values)
    audit = {
        "file": str(csv_path.relative_to(REPO_ROOT)),
        "sha256": csv_sha,
        "original_rows": total_rows,
        "unique_claim_ids": len(seen_ids),
        "duplicate_claim_ids": dup_id_count,
        "duplicate_exact_rows": dup_full_row_count,
        "invalid_field_counts": dict(invalid_counts),
        "invalid_record_count": sum(invalid_counts.values()),
        "unmapped_drg_count": unmapped_drg,
        "unmapped_icd9_count": unmapped_icd,
        "missing_field_counts": dict(missing_counts),
        "missing_icd9_procedure_rate": round(missing_counts.get("IP_CLM_ICD9_PRCDR_CD", 0) / max(1, total_rows), 6),
        "negative_payment_count": negative_payment_count,
        "zero_payment_count": len(zero_payment_claims),
        "zero_payment_sample_ids": zero_payment_claims,
        "valid_claim_level_pool_size": total_rows - sum(invalid_counts.values()),
        "payment_summary_usd_full_puf": {
            "min": sorted_pmt[0],
            "p50_median": sorted_pmt[len(sorted_pmt) // 2],
            "p99": sorted_pmt[int(len(sorted_pmt) * 0.99)],
            "max": sorted_pmt[-1],
            "mean": round(sum(pmt_values) / len(pmt_values), 2),
        },
        "selected_benchmark_count": len(selected_records),
    }
    return audit, selected_records


def _assign_group_splits(records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Split records into development (~70%), validation (~15%), held_out_test (~15%) without feature-tuple leakage.

    Note: CMS stripped BENE_ID from the BSA Inpatient PUF, so grouping by beneficiary is
    impossible by publisher de-identification design. To still prevent exact discrete-profile
    leakage across splits (60 of the 1,000 claims share a 6-tuple feature vector with another
    unique IP_CLM_ID), records sharing identical ``feature_group_key`` values are kept atomic.
    """
    by_group: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for rec in records:
        by_group[rec["feature_group_key"]].append(rec)

    ordered_groups = sorted(by_group.items(), key=lambda kv: kv[0])
    splits: dict[str, list[dict[str, Any]]] = {
        "development": [],
        "validation": [],
        "held_out_test": [],
    }
    targets = {"development": 700, "validation": 150, "held_out_test": 150}

    # Deterministic greedy group allocation honoring exact atomicity of feature_group_key
    for gkey, grp in ordered_groups:
        # Pick the split furthest below its target fraction
        best_split = max(
            ("development", "validation", "held_out_test"),
            key=lambda s: (targets[s] - len(splits[s])) / targets[s],
        )
        for rec in grp:
            rec["evaluation_split"] = best_split
            splits[best_split].append(rec)

    return splits


def main() -> int:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    MANIFESTS_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_US.mkdir(parents=True, exist_ok=True)
    (PROCESSED_US / "splits").mkdir(parents=True, exist_ok=True)
    PROCESSED_IN.mkdir(parents=True, exist_ok=True)

    # 1. Extract & save authoritative CMS 2008 Inpatient Codebook lookup JSON
    codebook = parse_cms_2008_inpatient_codebook()
    cb_out = DOCS_DIR / "cms_2008_inpatient_codebook.json"
    cb_out.write_text(json.dumps(codebook, indent=2), encoding="utf-8")

    # 2. Audit full 588,415 Inpatient claims & build 1,000-claim uniform benchmark sample
    inp_csv = RAW_CMS / "inpatient_2008" / "extracted" / "2008_BSA_Inpatient_Claims_PUF.csv"
    inp_audit, records = _audit_inpatient_full_and_sample(inp_csv, codebook)

    # 3. Audit excluded aggregated CMS 2010 BSA files & SynPUF
    out_audit = _audit_excluded_aggregated_csv(
        RAW_CMS / "outpatient_2010" / "extracted" / "2010_BSA_Outpatient_PUF.csv", "PROC_CNT"
    )
    car_audit = _audit_excluded_aggregated_csv(
        RAW_CMS / "carrier_2010" / "extracted" / "2010_BSA_Carrier_PUF.csv", "CAR_LINE_CNT"
    )
    dme_audit = _audit_excluded_aggregated_csv(
        RAW_CMS / "dme_2010" / "extracted" / "2010_BSA_DME_PUF.csv", "LINE_ITEM_CNT"
    )

    synpuf_csv = (
        REPO_ROOT
        / "data"
        / "raw"
        / "permitted_public_datasets"
        / "cms_de_synpuf_sample1"
        / "DE1_0_2008_to_2010_Inpatient_Claims_Sample_1.csv"
    )
    synpuf_rows = 0
    if synpuf_csv.exists():
        with synpuf_csv.open("r", encoding="utf-8", newline="") as f:
            synpuf_rows = sum(1 for _ in f) - 1

    # Verify zero ID overlap against synthetic dataset manifest
    synth_ids: set[str] = {"C-7781"}
    synth_manifest_csv = REPO_ROOT / "data" / "manifests" / "claims.csv"
    if synth_manifest_csv.exists():
        with synth_manifest_csv.open("r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                synth_ids.add(row["claim_id"].strip())
    real_ids = {r["claim_id"] for r in records}
    assert len(real_ids) == TARGET_REAL_CLAIMS
    assert not (real_ids & synth_ids), "Overlap detected with synthetic claim IDs"

    # 4. Leakage-safe grouped splits
    splits = _assign_group_splits(records)

    # 5. Write processed JSONL dataset & split files
    master_jsonl = PROCESSED_US / "verified_real_claims_1000.jsonl"
    with master_jsonl.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec) + "\n")

    split_files: dict[str, dict[str, Any]] = {}
    for split_name, split_recs in splits.items():
        sp_path = PROCESSED_US / "splits" / f"{split_name}.jsonl"
        with sp_path.open("w", encoding="utf-8") as f:
            for rec in split_recs:
                f.write(json.dumps(rec) + "\n")
        split_files[split_name] = {
            "path": str(sp_path.relative_to(REPO_ROOT)),
            "claim_count": len(split_recs),
            "unique_feature_groups": len({r["feature_group_key"] for r in split_recs}),
            "missing_procedure_count": sum(
                1 for r in split_recs if not r["decoded_cms_reference"]["primary_procedure_present"]
            ),
            "sha256": _sha256_file(sp_path),
        }

    # 6. Write record provenance CSV linking every processed claim to raw file + row number
    prov_csv = MANIFESTS_DIR / "record_provenance_index.csv"
    with prov_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "claim_id",
                "dataset_partition",
                "evaluation_split",
                "provenance_classification",
                "source_file",
                "source_file_sha256",
                "source_row_number",
                "feature_group_key",
                "base_drg_code",
                "icd9_proc_2digit",
                "drg_quintile_avg_payment_usd",
            ]
        )
        for rec in records:
            w.writerow(
                [
                    rec["claim_id"],
                    rec["dataset_partition"],
                    rec["evaluation_split"],
                    rec["provenance_classification"],
                    rec["source_provenance"]["source_file"],
                    rec["source_provenance"]["source_file_sha256"],
                    rec["source_provenance"]["source_row_number"],
                    rec["feature_group_key"],
                    rec["raw_cms_fields"]["IP_CLM_BASE_DRG_CD"],
                    rec["raw_cms_fields"]["IP_CLM_ICD9_PRCDR_CD"] or "",
                    rec["raw_cms_fields"]["IP_DRG_QUINT_PMT_AVG"],
                ]
            )

    # 7. Load download_log for raw archive checksums
    dl_log = json.loads((MANIFESTS_DIR / "download_log.json").read_text(encoding="utf-8"))

    # 8. Cleaning & deduplication JSON report
    sel_missing_proc = sum(1 for r in records if not r["decoded_cms_reference"]["primary_procedure_present"])
    sel_tuples = len({r["feature_group_key"] for r in records})
    sel_pmts = [r["raw_cms_fields"]["IP_DRG_QUINT_PMT_AVG"] for r in records]
    cleaning_report = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "primary_real_source": inp_audit,
        "selected_1000_sample_audit": {
            "count": len(records),
            "unique_claim_ids": len(real_ids),
            "duplicate_claim_ids": 0,
            "unique_feature_vectors": sel_tuples,
            "shared_feature_vector_records": len(records) - sel_tuples,
            "distinct_base_drgs": len({r["raw_cms_fields"]["IP_CLM_BASE_DRG_CD"] for r in records}),
            "missing_icd9_primary_procedure_count": sel_missing_proc,
            "missing_icd9_primary_procedure_pct": round(sel_missing_proc / len(records) * 100.0, 2),
            "zero_payment_count": sum(1 for x in sel_pmts if x == 0),
            "negative_payment_count": sum(1 for x in sel_pmts if x < 0),
            "payment_min_usd": min(sel_pmts),
            "payment_max_usd": max(sel_pmts),
            "payment_mean_usd": round(sum(sel_pmts) / len(sel_pmts), 2),
            "missing_values_fabricated": 0,
        },
        "excluded_non_claim_level_or_synthetic_sources": {
            "cms_2010_outpatient_procedures_puf": out_audit,
            "cms_2010_carrier_line_items_puf": car_audit,
            "cms_2010_dme_line_items_puf": dme_audit,
            "cms_de_synpuf_sample1_inpatient": {
                "rows": synpuf_rows,
                "classification": "SYNTHETIC",
                "reason": "Explicitly synthetic CMS DE-SynPUF; excluded per protocol.",
            },
            "irdai_health_sample_f15a_b_c": {
                "rows": 0,
                "classification": "UNAVAILABLE_HTTP_404",
                "reason": "Portal page loaded (HTTP 200), but all 6 ZIP archives (F15A_1..F15C_2) returned HTTP 404 Not Found.",
            },
        },
    }
    (MANIFESTS_DIR / "cleaning_report.json").write_text(json.dumps(cleaning_report, indent=2), encoding="utf-8")

    # 9. Provenance summary JSON
    provenance_summary = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "target_real_claims": TARGET_REAL_CLAIMS,
        "verified_real_claims_selected": len(records),
        "total_valid_claim_level_pool": inp_audit["valid_claim_level_pool_size"],
        "sources": [
            {
                "source_id": "IRDAI_HEALTH_F15C",
                "source_name": "IRDAI India Sample Health Claims Data (F15C_1 & F15C_2)",
                "portal_url": "https://irdaindia.org/sampledata.html",
                "download_urls_attempted": [f["url"] for f in dl_log["irdai"]["files"] if "F15C" in f["code"]],
                "original_rows": 0,
                "unique_claims": 0,
                "valid_real_claims": 0,
                "excluded": 0,
                "classification": "UNAVAILABLE_HTTP_404",
                "notes": "Portal lists 50,000 records/part, but both F15C_1.zip and F15C_2.zip (plus F15A/F15B) return HTTP 404 Not Found; irdai.gov.in returns HTTP 403 WAF.",
            },
            {
                "source_id": "IRDAI_HEALTH_F15A_F15B",
                "source_name": "IRDAI India Sample Health Policy (F15A) & Member (F15B) Tables",
                "portal_url": "https://irdaindia.org/sampledata.html",
                "original_rows": 0,
                "unique_claims": 0,
                "valid_real_claims": 0,
                "excluded": 0,
                "classification": "UNAVAILABLE_HTTP_404_NON_CLAIM",
                "notes": "Returned HTTP 404 Not Found; even if accessible, policy/member tables are non-claim-level.",
            },
            {
                "source_id": "CMS_2008_BSA_INPATIENT_PUF",
                "source_name": "CMS 2008 Basic Stand Alone (BSA) Inpatient Claims PUF",
                "url": "https://www.cms.gov/data-research/statistics-trends-and-reports/basic-stand-alone-medicare-claims-public-use-files/bsa-inpatient-claims-puf",
                "original_rows": inp_audit["original_rows"],
                "unique_claims": inp_audit["unique_claim_ids"],
                "valid_real_claims": inp_audit["valid_claim_level_pool_size"],
                "selected_benchmark_claims": len(records),
                "excluded": inp_audit["invalid_record_count"],
                "classification": "REAL_DEIDENTIFIED",
                "license": "Public Domain (U.S. Government / CMS Public Use Data) subject to CMS Disclaimer-User Agreement (no re-identification; cite CMS; altered derivatives cannot be labeled official CMS releases).",
                "notes": "Genuine claim-level records (1 row = 1 inpatient stay ending 2008) from 5% random FFS Medicare sample; first 1,000 claims drawn in CMS uniform IP_CLM_ID order.",
            },
            {
                "source_id": "CMS_2010_BSA_OUTPATIENT_PUF",
                "source_name": "CMS 2010 BSA Outpatient Procedures PUF",
                "url": "https://www.cms.gov/data-research/statistics-trends-and-reports/basic-stand-alone-medicare-claims-public-use-files/bsa-outpatient-procedures-puf",
                "original_rows": out_audit["rows"],
                "unique_claims": 0,
                "valid_real_claims": 0,
                "excluded": out_audit["rows"],
                "classification": "REAL_AGGREGATED",
                "notes": "Procedure-level rows aggregated by PROC_CNT (33,600,194 total procedures) with no CLAIM_ID; excluded per Section 5.",
            },
            {
                "source_id": "CMS_2010_BSA_CARRIER_PUF",
                "source_name": "CMS 2010 BSA Carrier Line Items PUF",
                "url": "https://www.cms.gov/data-research/statistics-trends-and-reports/basic-stand-alone-medicare-claims-public-use-files/bsa-carrier-line-items-puf",
                "original_rows": car_audit["rows"],
                "unique_claims": 0,
                "valid_real_claims": 0,
                "excluded": car_audit["rows"],
                "classification": "REAL_AGGREGATED",
                "notes": "Line-item tuple rows aggregated by CAR_LINE_CNT (70,052,393 total line items) with no CLAIM_ID; excluded per Section 5.",
            },
            {
                "source_id": "CMS_2010_BSA_DME_PUF",
                "source_name": "CMS 2010 BSA DME Line Items PUF",
                "url": "https://www.cms.gov/data-research/statistics-trends-and-reports/basic-stand-alone-medicare-claims-public-use-files/bsa-dme-line-items-puf",
                "original_rows": dme_audit["rows"],
                "unique_claims": 0,
                "valid_real_claims": 0,
                "excluded": dme_audit["rows"],
                "classification": "REAL_AGGREGATED",
                "notes": "DME line-item tuple rows aggregated by LINE_ITEM_CNT (5,231,592 total line items) with no CLAIM_ID; excluded per Section 5.",
            },
            {
                "source_id": "CMS_DE_SYNPUF_SAMPLE1",
                "source_name": "CMS 2008-2010 DE-SynPUF Sample 1 Inpatient Claims (Existing Seed Reference)",
                "url": "https://www.cms.gov/data-research/statistics-trends-and-reports/medicare-claims-synthetic-public-use-files",
                "original_rows": synpuf_rows,
                "unique_claims": synpuf_rows,
                "valid_real_claims": 0,
                "excluded": synpuf_rows,
                "classification": "SYNTHETIC",
                "notes": "Explicitly synthetic CMS DE-SynPUF; kept strictly excluded from real claims count.",
            },
            {
                "source_id": "KAGGLE_UNVERIFIED_CANDIDATES",
                "source_name": "Kaggle Health Insurance / India Claims & Provider Fraud Datasets",
                "original_rows": 0,
                "unique_claims": 0,
                "valid_real_claims": 0,
                "excluded": 0,
                "classification": "UNKNOWN_PROVENANCE",
                "notes": "Audited via web research; generic Indian Health Insurance Claims and Fraud datasets on Kaggle are Faker/synthetic or lack verifiable insurer provenance; rejected.",
            },
        ],
    }
    (MANIFESTS_DIR / "provenance_summary.json").write_text(
        json.dumps(provenance_summary, indent=2), encoding="utf-8"
    )

    # 10. Split manifest
    split_manifest = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source_partitions": {
            "us_cms_medicare": {
                "classification": "REAL_DEIDENTIFIED",
                "total_claims": len(records),
                "splits": split_files,
            },
            "indian_irdai": {
                "classification": "UNAVAILABLE_HTTP_404",
                "total_claims": 0,
                "splits": {},
            },
        },
        "leakage_controls": {
            "deduplicated_by_claim_id_before_split": True,
            "beneficiary_grouping_possible": False,
            "beneficiary_grouping_explanation": (
                "CMS removed BENE_ID prior to releasing 2008 BSA Inpatient Claims PUF so claims belonging to the "
                "same beneficiary cannot be linked (a mandatory HIPAA safeguard disclosed by CMS). Across the full "
                "588,415-claim / 352,267-beneficiary PUF, beneficiaries average ~1.67 inpatient stays in 2008."
            ),
            "feature_tuple_grouping_applied": True,
            "feature_tuple_overlap_across_splits": 0,
            "claim_id_overlap_across_splits": 0,
            "synthetic_claim_overlap": 0,
            "held_out_test_isolated": True,
        },
    }
    (MANIFESTS_DIR / "evaluation_split_manifest.json").write_text(
        json.dumps(split_manifest, indent=2), encoding="utf-8"
    )

    # 11. Ground-truth availability report JSON
    gt_report = {
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "total_verified_real_claims": len(records),
        "total_synthetic_claims_retained_separately": len(synth_ids),  # 250 benchmark + C-7781 = 251
        "field_availability_counts": {
            "drg_quintile_average_medicare_payment_usd": len(records),
            "base_drg_and_ms_drg_mapping": len(records),
            "icd9_primary_procedure_2digit_present": len(records) - sel_missing_proc,
            "icd9_primary_procedure_legitimately_missing": sel_missing_proc,
            "length_of_stay_bucket": len(records),
            "beneficiary_sex_and_age_bucket": len(records),
            "exact_claim_billed_amount": 0,
            "exact_allowed_amount": 0,
            "exact_individual_insurer_payment": 0,
            "patient_responsibility_deductible_or_copay": 0,
            "policy_terms_limits_or_exclusions": 0,
            "icd10_diagnosis_codes": 0,
            "supporting_documents_or_pdfs": 0,
            "final_adjudication_outcome_or_denials": 0,
            "fraud_ground_truth_labels": 0,
        },
        "executor_suitability_counts": {
            "document_extraction": {
                "evaluable_records": 0,
                "status": "NOT_EVALUABLE",
                "reason": "No PDFs, scanned hospital bills, prescriptions, or discharge summaries exist in CMS BSA.",
            },
            "policy_check": {
                "evaluable_records": 0,
                "status": "NOT_EVALUABLE",
                "reason": "No policy ID, coverage dates, sum insured, room-rent limits, co-pay %, or exclusions exist.",
            },
            "medical_code_check": {
                "evaluable_records": 0,
                "native_suraksha_icd10_evaluable": 0,
                "us_ms_drg_and_icd9_present": len(records),
                "icd9_procedure_present": len(records) - sel_missing_proc,
                "status": "NOT_EVALUABLE_NATIVE_ICD10_CROSSWALK_GAP",
                "reason": "CMS 2008 uses US MS-DRG groups (311 Base DRGs, 100% present) and 2-digit ICD-9-CM Vol 3 procedures (~48.8% present), whereas Suraksha validates ICD-10 and custom India PROC-* codes.",
            },
            "fraud_score": {
                "evaluable_records": 0,
                "status": "NOT_EVALUABLE",
                "reason": "No fraud labels, duplicate-bill packages, or itemized billing totals exist.",
            },
            "payout_calculator": {
                "evaluable_records": 0,
                "drg_quintile_benchmark_present": len(records),
                "status": "NOT_EVALUABLE",
                "reason": "Cannot evaluate Suraksha INR itemized payout rules without billed charges, allowed amounts, room rent, co-pay, or sum insured. Only USD Base-DRG quintile average Medicare payments exist.",
            },
        },
    }
    (MANIFESTS_DIR / "ground_truth_availability.json").write_text(
        json.dumps(gt_report, indent=2), encoding="utf-8"
    )

    # 12. Master real_dataset_manifest.json with SHA-256 of artifacts & processed datasets
    master_manifest = {
        "schema_version": "1.0",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "total_verified_real_claims": len(records),
        "source_partition_counts": {"us_cms_medicare": len(records), "indian_irdai": 0},
        "split_counts": {k: v["claim_count"] for k, v in split_files.items()},
        "processed_dataset": {
            "path": str(master_jsonl.relative_to(REPO_ROOT)),
            "sha256": _sha256_file(master_jsonl),
            "record_count": len(records),
        },
        "splits": split_files,
        "codebook": {
            "path": str(cb_out.relative_to(REPO_ROOT)),
            "sha256": _sha256_file(cb_out),
        },
        "record_provenance_index": {
            "path": str(prov_csv.relative_to(REPO_ROOT)),
            "sha256": _sha256_file(prov_csv),
            "rows": len(records),
        },
        "raw_cms_artifacts_sha256": {
            a["local_path"]: a["sha256"] for a in dl_log["cms"]["artifacts"] if a.get("ok")
        },
        "extracted_cms_csv_sha256": {
            e["local_path"]: e["sha256"] for e in dl_log["cms"]["extracted_files"]
        },
    }
    (MANIFESTS_DIR / "real_dataset_manifest.json").write_text(
        json.dumps(master_manifest, indent=2), encoding="utf-8"
    )

    print(
        json.dumps(
            {
                "verified_real_claims": len(records),
                "full_inpatient_puf_rows": inp_audit["original_rows"],
                "split_counts": {k: len(v) for k, v in splits.items()},
                "zero_feature_group_leakage": True,
                "missing_proc_in_1000": sel_missing_proc,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
