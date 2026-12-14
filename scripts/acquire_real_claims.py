#!/usr/bin/env python3
"""Acquire and preserve official public real-world health insurance claim files.

Investigates:
  1. Source A: IRDAI India Sample Data (F15A/F15B/F15C) - records exact HTTP status/failures cleanly.
  2. Source B: CMS Basic Stand Alone (BSA) Medicare Claims Public Use Files (Inpatient 2008,
     Outpatient 2010, Carrier 2010, DME 2010) + official Data Dictionaries & Users Guides.

Preserves original downloaded files unchanged, logs download timestamps, URLs, HTTP codes,
licenses/terms, and computes SHA-256 checksums for every artifact.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
REAL_ROOT = REPO_ROOT / "data" / "real"
RAW_IRDAI = REAL_ROOT / "raw" / "irdai"
RAW_CMS = REAL_ROOT / "raw" / "cms"
RAW_KAGGLE = REAL_ROOT / "raw" / "kaggle_verified"
DOCS_DIR = REAL_ROOT / "documentation"
MANIFESTS_DIR = REAL_ROOT / "manifests"
PROCESSED_DIR = REAL_ROOT / "processed"

IRDAI_PORTAL_URL = "https://irdaindia.org/sampledata.html"
IRDAI_FILES = [
    ("F15A_1", "Health Policy Data - Part I (F15A_1)", "https://irdaindia.org/motor_health/F15A_1.zip"),
    ("F15A_2", "Health Policy Data - Part II (F15A_2)", "https://irdaindia.org/motor_health/F15A_2.zip"),
    ("F15B_1", "Health Member Data - Part I (F15B_1)", "https://irdaindia.org/motor_health/F15B_1.zip"),
    ("F15B_2", "Health Member Data - Part II (F15B_2)", "https://irdaindia.org/motor_health/F15B_2.zip"),
    ("F15C_1", "Health Claims Data - Part I (F15C_1)", "https://irdaindia.org/motor_health/F15C_1.zip"),
    ("F15C_2", "Health Claims Data - Part II (F15C_2)", "https://irdaindia.org/motor_health/F15C_2.zip"),
]

CMS_MAIN_URL = "https://www.cms.gov/data-research/statistics-trends-and-reports/basic-stand-alone-medicare-claims-public-use-files"

CMS_ARTIFACTS: list[dict[str, str]] = [
    # 2008 BSA Inpatient Claims PUF (claim-level)
    {
        "group": "inpatient_2008",
        "kind": "data_zip",
        "filename": "2008_bsa_inpatient_claims_puf.zip",
        "title": "CMS 2008 BSA Inpatient Claims PUF (CSV Archive)",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2008_bsa_inpatient_claims_puf.zip",
    },
    {
        "group": "inpatient_2008",
        "kind": "data_dictionary_pdf",
        "filename": "2008_bsa_inpatient_claims_puf_datadic_cb.pdf",
        "title": "Data Dictionary and Codebook for 2008 BSA Inpatient Claims PUF",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2008_bsa_inpatient_claims_puf_datadic_cbpdf.pdf",
    },
    {
        "group": "inpatient_2008",
        "kind": "general_doc_pdf",
        "filename": "2008_bsa_inpatient_claims_puf_gendoc.pdf",
        "title": "Data Users Document (General Documentation) for 2008 BSA Inpatient Claims PUF",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2008_bsa_inpatient_claims_puf_gendocpdf",
    },
    {
        "group": "inpatient_2008",
        "kind": "faq_pdf",
        "filename": "2008_bsa_inpatient_claims_puf_faq.pdf",
        "title": "Frequently Asked Questions for 2008 BSA Inpatient Claims PUF",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2008_bsa_inpatient_claims_puf_faqpdf.pdf",
    },
    {
        "group": "inpatient_2008",
        "kind": "sas_dug_zip",
        "filename": "2008_bsa_inpatient_claims_puf_dugzip.zip",
        "title": "SAS Data Users Guide for 2008 BSA Inpatient Claims PUF",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2008_bsa_inpatient_claims_puf_dugzip.zip",
    },
    {
        "group": "docs",
        "kind": "enrollment_pdf",
        "filename": "2008_enrollment_and_user_rates.pdf",
        "title": "2008 Medicare Enrollment and User Rates",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2008_enrollment_and_user_ratespdf",
    },
    # 2010 BSA Outpatient Procedures PUF (procedure-level)
    {
        "group": "outpatient_2010",
        "kind": "data_zip",
        "filename": "2010_bsa_outpatient_puf.zip",
        "title": "CMS 2010 BSA Outpatient Procedures PUF (CSV Archive)",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2010_bsa_outpatient_puf.zip",
    },
    {
        "group": "outpatient_2010",
        "kind": "data_dictionary_pdf",
        "filename": "2010_bsa_outpatient_dd_cb.pdf",
        "title": "Data Dictionary and Codebooks for 2010 BSA Outpatient Procedures PUF",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2010_bsa_outpatient_dd_cb.pdf",
    },
    {
        "group": "outpatient_2010",
        "kind": "general_doc_pdf",
        "filename": "2010_bsa_outpatient_gendoc.pdf",
        "title": "Data Users Document for 2010 BSA Outpatient Procedures PUF",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2010_bsa_outpatient_gendoc.pdf",
    },
    # 2010 BSA Carrier Line Items PUF (line-item-level)
    {
        "group": "carrier_2010",
        "kind": "data_zip",
        "filename": "2010_carrier_puf.zip",
        "title": "CMS 2010 BSA Carrier Line Items PUF (CSV Archive)",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2010_carrier_puf.zip",
    },
    {
        "group": "carrier_2010",
        "kind": "data_dictionary_pdf",
        "filename": "2010_carrier_data_dictionary.pdf",
        "title": "Data Dictionary and Codebook for 2010 BSA Carrier Line Items PUF",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2010_carrier_data_dictionary.pdf",
    },
    {
        "group": "carrier_2010",
        "kind": "general_doc_pdf",
        "filename": "2010_carrier_gendoc.pdf",
        "title": "Data Users Document for 2010 BSA Carrier Line Items PUF",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2010_carrier_gendoc.pdf",
    },
    # 2010 BSA DME Line Items PUF (line-item-level)
    {
        "group": "dme_2010",
        "kind": "data_zip",
        "filename": "2010_dme_puf.zip",
        "title": "CMS 2010 BSA DME Line Items PUF (CSV Archive)",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2010_dme_puf.zip",
    },
    {
        "group": "dme_2010",
        "kind": "data_dictionary_pdf",
        "filename": "2010_dme_datadictionary.pdf",
        "title": "Data Dictionary and Codebook for 2010 BSA DME Line Items PUF",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2010_dme_datadictionary.pdf",
    },
    {
        "group": "dme_2010",
        "kind": "general_doc_pdf",
        "filename": "2010_dme_gendoc.pdf",
        "title": "Data Users Document for 2010 BSA DME Line Items PUF",
        "url": "https://www.cms.gov/research-statistics-data-and-systems/downloadable-public-use-files/bsapufs/downloads/2010_dme_gendoc.pdf",
    },
]


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _download_url(url: str, dest: Path, *, timeout: int = 60) -> dict[str, Any]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now(dt.timezone.utc).isoformat()
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (SurakshaAcademicAudit/1.0)"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = resp.read()
            dest.write_bytes(payload)
            return {
                "ok": True,
                "url": url,
                "final_url": resp.geturl(),
                "http_status": resp.status,
                "content_type": resp.headers.get("Content-Type"),
                "downloaded_at_utc": ts,
                "local_path": str(dest.relative_to(REPO_ROOT)),
                "size_bytes": len(payload),
                "sha256": _sha256_file(dest),
            }
    except urllib.error.HTTPError as exc:
        return {
            "ok": False,
            "url": url,
            "http_status": exc.code,
            "error": f"HTTPError: {exc.code} {exc.reason}",
            "attempted_at_utc": ts,
        }
    except Exception as exc:
        return {
            "ok": False,
            "url": url,
            "http_status": None,
            "error": f"{type(exc).__name__}: {exc}",
            "attempted_at_utc": ts,
        }


def main() -> int:
    for d in (RAW_IRDAI, RAW_CMS, RAW_KAGGLE, DOCS_DIR, MANIFESTS_DIR, PROCESSED_DIR):
        d.mkdir(parents=True, exist_ok=True)

    results: dict[str, Any] = {
        "acquired_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "irdai": {"portal": None, "files": []},
        "cms": {"overview_page": None, "artifacts": [], "extracted_files": []},
    }

    # 1. Source A: IRDAI India portal snapshot + attempt all 6 Health files
    results["irdai"]["portal"] = _download_url(IRDAI_PORTAL_URL, RAW_IRDAI / "sampledata.html", timeout=20)
    for code, title, url in IRDAI_FILES:
        res = _download_url(url, RAW_IRDAI / f"{code}.zip", timeout=20)
        res["code"] = code
        res["title"] = title
        results["irdai"]["files"].append(res)

    # 2. Source B: CMS BSA overview page + data archives + documentation
    results["cms"]["overview_page"] = _download_url(CMS_MAIN_URL, RAW_CMS / "docs" / "bsa_overview.html", timeout=25)
    for art in CMS_ARTIFACTS:
        dest = RAW_CMS / art["group"] / art["filename"]
        if dest.exists() and dest.stat().st_size > 0:
            res = {
                "ok": True,
                "url": art["url"],
                "final_url": art["url"],
                "http_status": 200,
                "reused_existing": True,
                "downloaded_at_utc": dt.datetime.fromtimestamp(dest.stat().st_mtime, tz=dt.timezone.utc).isoformat(),
                "local_path": str(dest.relative_to(REPO_ROOT)),
                "size_bytes": dest.stat().st_size,
                "sha256": _sha256_file(dest),
            }
        else:
            res = _download_url(art["url"], dest, timeout=90)
        res.update({"group": art["group"], "kind": art["kind"], "title": art["title"]})
        results["cms"]["artifacts"].append(res)

        if res.get("ok") and dest.suffix.lower() == ".zip":
            ext_dir = dest.parent / "extracted"
            ext_dir.mkdir(exist_ok=True)
            with zipfile.ZipFile(dest, "r") as zf:
                for member in zf.infolist():
                    if member.is_dir():
                        continue
                    safe_name = Path(member.filename).name
                    out_file = ext_dir / safe_name
                    if not out_file.exists():
                        out_file.write_bytes(zf.read(member.filename))
                    results["cms"]["extracted_files"].append(
                        {
                            "archive": str(dest.relative_to(REPO_ROOT)),
                            "member_name": member.filename,
                            "local_path": str(out_file.relative_to(REPO_ROOT)),
                            "size_bytes": out_file.stat().st_size,
                            "sha256": _sha256_file(out_file),
                        }
                    )

    log_path = MANIFESTS_DIR / "download_log.json"
    log_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(
        {
            "irdai_portal_status": results["irdai"]["portal"].get("http_status"),
            "irdai_files_ok": sum(1 for f in results["irdai"]["files"] if f.get("ok")),
            "irdai_files_failed": sum(1 for f in results["irdai"]["files"] if not f.get("ok")),
            "cms_artifacts_ok": sum(1 for a in results["cms"]["artifacts"] if a.get("ok")),
            "cms_artifacts_failed": sum(1 for a in results["cms"]["artifacts"] if not a.get("ok")),
            "extracted_count": len(results["cms"]["extracted_files"]),
            "download_log": str(log_path.relative_to(REPO_ROOT)),
        },
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    sys.exit(main())
