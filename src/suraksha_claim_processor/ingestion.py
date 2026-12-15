"""Local PDF text extraction, Tesseract OCR, field normalization, and consistency checking.

Zero paid APIs or external cloud services are used:
  - PyMuPDF (pymupdf) inspects PDFs, extracts digital text, and rasterizes scanned pages.
  - pdfplumber extracts structured table cells from digital PDFs.
  - pytesseract + local Tesseract OCR extracts text and per-word confidence from scans.
"""

from __future__ import annotations

import datetime as dt
import re
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pdfplumber
import pymupdf
import pytesseract
from PIL import Image, ImageOps

from suraksha_claim_processor.ocr_utils import deskew_grayscale_image

SUPPORTED_OCR_BACKENDS = ("tesseract", "glm_ocr", "glm_ocr_with_tesseract_fallback")

REQUIRED_DOCUMENT_TYPES: tuple[str, ...] = (
    "claim_form",
    "hospital_bill",
    "discharge_summary",
    "prescription_or_lab",
    "policy_schedule",
)

DOC_TYPE_KEYWORDS: dict[str, tuple[tuple[str, int], ...]] = {
    "claim_form": (
        ("cashless hospitalization claim form", 6),
        ("claim form", 4),
        ("total claimed amount", 4),
        ("tpa desk", 3),
        ("declaration", 2),
        ("stay duration", 2),
    ),
    "hospital_bill": (
        ("final itemized hospital bill", 7),
        ("itemized hospital bill", 6),
        ("bill number", 4),
        ("bill no", 3),
        ("particulars / description", 4),
        ("room & boarding subtotal", 4),
        ("grand total", 4),
        ("sac-999311", 3),
    ),
    "discharge_summary": (
        ("clinical discharge summary", 7),
        ("discharge summary", 6),
        ("hospital course", 5),
        ("condition at discharge", 5),
        ("medications on discharge", 4),
        ("length of stay", 3),
    ),
    "prescription_or_lab": (
        ("pharmacy & prescription", 7),
        ("diagnostic laboratory report", 7),
        ("prescribed medications", 5),
        ("diagnostic investigation results", 5),
        ("reference range", 4),
        ("observed value", 4),
        ("nabl / clinical support", 4),
    ),
    "policy_schedule": (
        ("policy schedule", 7),
        ("certificate of health insurance", 6),
        ("sum insured", 5),
        ("room rent limit", 5),
        ("co-payment percentage", 5),
        ("consumables coverage", 4),
        ("policy exclusions", 4),
    ),
}

MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


_deskew_image = deskew_grayscale_image


def _run_tesseract_on_open_pdf(doc: pymupdf.Document) -> tuple[list[str], list[dict[str, Any]], float, float]:
    """Rasterize and OCR all pages of an open PyMuPDF document with Tesseract."""
    all_texts: list[str] = []
    all_lines: list[dict[str, Any]] = []
    page_confs: list[float] = []
    angles: list[float] = []

    for page in doc:
        pix = page.get_pixmap(dpi=220, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples).convert("L")
        img = ImageOps.autocontrast(img, cutoff=1)
        img, angle = _deskew_image(img)
        angles.append(angle)

        ocr_dict = pytesseract.image_to_data(
            img, output_type=pytesseract.Output.DICT, config="--psm 6"
        )
        txt, lines, mean_c = _reconstruct_lines_from_ocr(ocr_dict)
        all_texts.append(txt)
        all_lines.extend(lines)
        page_confs.append(mean_c)

    overall_conf = round(sum(page_confs) / len(page_confs), 4) if page_confs else 0.0
    first_angle = round(angles[0], 2) if angles else 0.0
    return all_texts, all_lines, overall_conf, first_angle


def _reconstruct_lines_from_ocr(ocr_data: dict[str, list[Any]]) -> tuple[str, list[dict[str, Any]], float]:
    """Reconstruct line-ordered text and confidence stats from Tesseract image_to_data."""
    line_groups: dict[tuple[int, int, int], list[tuple[int, str, float]]] = defaultdict(list)
    valid_confs: list[float] = []

    n = len(ocr_data.get("text", []))
    for i in range(n):
        word = str(ocr_data["text"][i]).strip()
        try:
            conf = float(ocr_data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if not word or conf < 0:
            continue
        valid_confs.append(conf / 100.0)
        key = (
            int(ocr_data["block_num"][i]),
            int(ocr_data["par_num"][i]),
            int(ocr_data["line_num"][i]),
        )
        x = int(ocr_data["left"][i])
        line_groups[key].append((x, word, conf / 100.0))

    lines: list[dict[str, Any]] = []
    for key in sorted(line_groups.keys()):
        items = sorted(line_groups[key], key=lambda t: t[0])
        line_text = " ".join(w for _, w, _ in items)
        line_conf = sum(c for _, _, c in items) / len(items)
        lines.append({"text": line_text, "confidence": round(line_conf, 4)})

    full_text = "\n".join(ln["text"] for ln in lines)
    mean_conf = round(sum(valid_confs) / len(valid_confs), 4) if valid_confs else 0.0
    return full_text, lines, mean_conf


def extract_pdf_content(
    pdf_path: str | Path,
    *,
    ocr_backend: str = "tesseract",
    glm_ocr_adapter: Any | None = None,
) -> dict[str, Any]:
    """Extract text, tables, mode ('digital_pdf' or 'scanned_pdf'), and OCR metadata."""
    if ocr_backend not in SUPPORTED_OCR_BACKENDS:
        raise ValueError(f"Unsupported ocr_backend '{ocr_backend}'; expected one of {SUPPORTED_OCR_BACKENDS}")

    path = Path(pdf_path)
    doc = pymupdf.open(path)
    page_texts: list[str] = []
    image_count = 0
    for page in doc:
        page_texts.append(page.get_text("text").strip())
        image_count += len(page.get_images())

    combined_digital = "\n".join(t for t in page_texts if t)
    alnum_count = sum(1 for ch in combined_digital if ch.isalnum())

    if alnum_count >= 80:
        tables: list[list[list[str | None]]] = []
        try:
            with pdfplumber.open(path) as plumber_pdf:
                for p in plumber_pdf.pages:
                    tables.extend(p.extract_tables() or [])
        except Exception:
            tables = []
        doc.close()
        return {
            "path": str(path),
            "filename": path.name,
            "extraction_method": "pymupdf_digital_pdfplumber",
            "ocr_backend": "digital_pdf",
            "detected_mode": "digital_pdf",
            "page_count": len(page_texts),
            "text": combined_digital,
            "lines": [{"text": ln, "confidence": 1.0} for ln in combined_digital.splitlines() if ln.strip()],
            "tables": tables,
            "ocr_confidence": 1.0,
            "ocr_confidence_available": True,
            "deskew_angle_deg": 0.0,
            "fallback_used": False,
            "ocr_pages": [],
            "ocr_latency_ms": 0.0,
            "ocr_error": None,
        }

    # Image-based / scanned PDF path: GLM-OCR or local Tesseract
    if ocr_backend in ("glm_ocr", "glm_ocr_with_tesseract_fallback"):
        if glm_ocr_adapter is None:
            from suraksha_claim_processor.glm_ocr_adapter import GlmOcrAdapter

            glm_ocr_adapter = GlmOcrAdapter()
        doc.close()
        glm_res = glm_ocr_adapter.extract_pdf(path, unload_after=False)
        if glm_res.get("ok"):
            return {
                "path": str(path),
                "filename": path.name,
                "extraction_method": "pymupdf_raster_glm_ocr",
                "ocr_backend": "glm_ocr",
                "detected_mode": "scanned_pdf",
                "page_count": glm_res["page_count"],
                "text": glm_res["text"],
                "lines": glm_res["lines"],
                "tables": [],
                "ocr_confidence": None,
                "ocr_confidence_available": False,
                "deskew_angle_deg": glm_res.get("deskew_angle_deg", 0.0),
                "fallback_used": False,
                "ocr_pages": glm_res.get("pages", []),
                "ocr_latency_ms": glm_res.get("latency_ms", 0.0),
                "ocr_prompt_tokens": glm_res.get("prompt_eval_count"),
                "ocr_eval_tokens": glm_res.get("eval_count"),
                "ocr_technical_retries": glm_res.get("technical_retries", 0),
                "ocr_error": None,
            }
        if ocr_backend == "glm_ocr":
            return {
                "path": str(path),
                "filename": path.name,
                "extraction_method": "pymupdf_raster_glm_ocr_failed",
                "ocr_backend": "glm_ocr",
                "detected_mode": "scanned_pdf",
                "page_count": glm_res.get("page_count", len(page_texts)),
                "text": glm_res.get("text", ""),
                "lines": glm_res.get("lines", []),
                "tables": [],
                "ocr_confidence": None,
                "ocr_confidence_available": False,
                "deskew_angle_deg": glm_res.get("deskew_angle_deg", 0.0),
                "fallback_used": False,
                "ocr_pages": glm_res.get("pages", []),
                "ocr_latency_ms": glm_res.get("latency_ms", 0.0),
                "ocr_prompt_tokens": glm_res.get("prompt_eval_count"),
                "ocr_eval_tokens": glm_res.get("eval_count"),
                "ocr_technical_retries": glm_res.get("technical_retries", 0),
                "ocr_error": f"{glm_res.get('error_type')}: {glm_res.get('error_message')}",
            }
        # Explicit fallback path to local Tesseract when configured
        doc = pymupdf.open(path)
        t_fb0 = time.perf_counter()
        all_texts, all_lines, overall_conf, first_angle = _run_tesseract_on_open_pdf(doc)
        doc.close()
        fb_ms = round((time.perf_counter() - t_fb0) * 1000.0, 2)
        return {
            "path": str(path),
            "filename": path.name,
            "extraction_method": "pymupdf_raster_tesseract_fallback",
            "ocr_backend": "tesseract_fallback",
            "detected_mode": "scanned_pdf",
            "page_count": len(page_texts),
            "text": "\n".join(all_texts),
            "lines": all_lines,
            "tables": [],
            "ocr_confidence": overall_conf,
            "ocr_confidence_available": True,
            "deskew_angle_deg": first_angle,
            "fallback_used": True,
            "ocr_pages": glm_res.get("pages", []),
            "ocr_latency_ms": round(float(glm_res.get("latency_ms", 0.0)) + fb_ms, 2),
            "ocr_error": f"{glm_res.get('error_type')}: {glm_res.get('error_message')}",
        }

    t_ts0 = time.perf_counter()
    all_texts, all_lines, overall_conf, first_angle = _run_tesseract_on_open_pdf(doc)
    doc.close()
    ts_ms = round((time.perf_counter() - t_ts0) * 1000.0, 2)
    return {
        "path": str(path),
        "filename": path.name,
        "extraction_method": "pymupdf_raster_tesseract_ocr",
        "ocr_backend": "tesseract",
        "detected_mode": "scanned_pdf",
        "page_count": len(page_texts),
        "text": "\n".join(all_texts),
        "lines": all_lines,
        "tables": [],
        "ocr_confidence": overall_conf,
        "ocr_confidence_available": True,
        "deskew_angle_deg": first_angle,
        "fallback_used": False,
        "ocr_pages": [],
        "ocr_latency_ms": ts_ms,
        "ocr_error": None,
    }


def classify_document(text: str, filename: str = "") -> dict[str, Any]:
    """Classify insurance document into one of the 5 Suraksha document types."""
    low = text.lower()
    scores: dict[str, int] = {dtp: 0 for dtp in REQUIRED_DOCUMENT_TYPES}

    for doc_type, pairs in DOC_TYPE_KEYWORDS.items():
        for kw, weight in pairs:
            if kw in low:
                scores[doc_type] += weight

    # Structural token hints
    if "rs." in low or "inr" in low or "subtotal" in low:
        if "grand total" in low or "particulars" in low or "sac-" in low:
            scores["hospital_bill"] += 3
        elif "sum insured" in low:
            scores["policy_schedule"] += 2
        elif "claimed amount" in low:
            scores["claim_form"] += 2

    best_type = max(scores, key=lambda k: scores[k])
    best_score = scores[best_type]
    total_score = sum(scores.values())

    if best_score == 0 and filename:
        fn = filename.lower()
        for dtp in REQUIRED_DOCUMENT_TYPES:
            if dtp in fn:
                return {
                    "document_type": dtp,
                    "confidence": 0.45,
                    "scores": scores,
                    "used_filename_fallback": True,
                }

    conf = round(best_score / max(1, total_score), 4) if best_score > 0 else 0.0
    return {
        "document_type": best_type,
        "confidence": conf,
        "scores": scores,
        "used_filename_fallback": False,
    }


def parse_date_str(raw: str) -> str | None:
    """Normalize DD/MM/YYYY, DD-MMM-YYYY, YYYY-MM-DD, or DD.MM.YYYY to YYYY-MM-DD."""
    s = raw.strip().replace("_", "").replace("—", "").strip()
    m_iso = re.search(r"\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b", s)
    if m_iso:
        y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        try:
            return dt.date(y, mo, d).isoformat()
        except ValueError:
            return None

    m_dmy = re.search(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](20\d{2})\b", s)
    if m_dmy:
        d, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        try:
            return dt.date(y, mo, d).isoformat()
        except ValueError:
            return None

    m_mon = re.search(r"\b(\d{1,2})[-\s]([A-Za-z]{3})[-\s](20\d{2})\b", s)
    if m_mon:
        d = int(m_mon.group(1))
        mo = MONTH_MAP.get(m_mon.group(2).lower())
        y = int(m_mon.group(3))
        if mo:
            try:
                return dt.date(y, mo, d).isoformat()
            except ValueError:
                return None
    return None


def parse_inr_amount(raw: str) -> float | None:
    """Parse INR currency amounts like 'Rs. 1,24,500.00', 'INR 45,200.00', 'Rs 45,200/-'."""
    if not raw:
        return None
    cleaned = raw.strip()
    # Normalize common Tesseract OCR punctuation glitches inside numeric amounts
    cleaned = re.sub(r"^(?:Rs|INR)[.;:]*\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"(?<=\d);(?=\d)", ",", cleaned)
    cleaned = re.sub(r"(?<=\d):(?=\d{2}(?:\D|$))", ".", cleaned)
    # Handle 3-digit OCR smudge after colon like '5,100:200' -> '5,100'
    cleaned = re.sub(r"(?<=\d):(\d{3})\b", ".00", cleaned)
    if re.fullmatch(r"[\d,.\sO/-]+", cleaned):
        cleaned = cleaned.replace("O", "0")
    m = re.search(r"([\d,]+(?:\.\d{1,2})?)\s*(?:/-)?", cleaned)
    if not m:
        return None
    num_str = m.group(1).replace(",", "")
    try:
        return round(float(num_str), 2)
    except ValueError:
        return None


def parse_percentage(raw: Any) -> float | None:
    """Parse a bounded policy percentage in [0.0, 100.0], including '100%' and OCR O/0 glitches."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return round(val, 2) if 0.0 <= val <= 100.0 else None
    if not isinstance(raw, str):
        return None

    text = raw.strip()
    if not text:
        return None

    # Normalize O/o -> 0 only inside numeric tokens ending in '%', avoiding words like 'No' or 'TBD'
    def _clean_pct_tok(match: re.Match[str]) -> str:
        num = match.group(1).replace("O", "0").replace("o", "0")
        return f"{num}%"

    normalized = re.sub(r"(-?(?:[0-9][0-9Oo]*(?:\.[0-9Oo]+)?|O+(?:\.O+)?))\s*%", _clean_pct_tok, text)
    m = re.search(r"(?<![A-Za-z0-9.])(-?\d+(?:\.\d+)?)\s*%", normalized)
    if not m:
        return None
    try:
        val = float(m.group(1))
    except ValueError:
        return None
    if not (0.0 <= val <= 100.0):
        return None
    return round(val, 2)


def _normalize_id_token(token: str, prefix: str) -> str:
    """Fix common OCR O/0 or l/1 ambiguities inside numeric ID suffixes."""
    t = token.strip().upper().rstrip(".,;:")
    if prefix and t.startswith(prefix):
        head = prefix
        tail = t[len(prefix) :]
        # Replace O->0, I/L->1 inside trailing digit segments
        tail = re.sub(r"(?<=[-\d])O(?=[-\d]|$)", "0", tail)
        return head + tail
    return t


def _line_value_after_label(text: str, label_patterns: list[str]) -> str | None:
    lines = [re.sub(r"\*{1,2}", "", ln) for ln in text.splitlines()]
    for pat in label_patterns:
        for idx, line in enumerate(lines):
            m = re.search(pat + r"\s*[:\-]?\s*(.*)$", line, re.I)
            if not m:
                continue
            val = m.group(1).strip()
            # PyMuPDF often puts single-column label on one line and value on the next line(s)
            if not val and idx + 1 < len(lines):
                parts = []
                max_cont = 180 if pat == r"Policy Exclusions" else 60
                for j in range(idx + 1, min(len(lines), idx + 5)):
                    nxt = lines[j].strip()
                    is_footer_or_kv = (
                        not nxt
                        or ("SYNTHETIC DATA" in nxt)
                        or (":" in nxt and not (pat == r"Policy Exclusions" and "exclusion" in nxt.lower()))
                    )
                    if is_footer_or_kv:
                        break
                    parts.append(nxt)
                    if len(" ".join(parts)) > max_cont:
                        break
                val = " ".join(parts).strip()
            elif val:
                stop_m = re.search(
                    r"\s+(?:Claim ID|Patient ID|Patient|Policy No|Policy Number|Adm\.? Date|Dis\.? Date|Stay Days|ICU Stay Days|ICU Charge Per Day|ICU Room Limit|Disease Sub-Limit|Annual Deductible|ICD-?10|Proc Code)\s*:",
                    val,
                    re.I,
                )
                if stop_m:
                    val = val[: stop_m.start()].strip()
                elif idx + 1 < len(lines):
                    nxt = lines[idx + 1].strip()
                    if nxt and ":" not in nxt and len(nxt.split()) <= 3 and not re.search(r"\b(Page|Declaration|Note)\b", nxt, re.I):
                        if pat == r"Hospital Name":
                            val = f"{val} {nxt}".strip()
            if val:
                return val
    return None


def extract_document_fields(extracted: dict[str, Any], doc_type: str) -> dict[str, Any]:
    """Extract normalized structured fields and per-field confidences from one document."""
    text = extracted["text"]
    raw_conf = extracted.get("ocr_confidence")
    base_conf = float(raw_conf) if isinstance(raw_conf, (int, float)) else None
    fields: dict[str, Any] = {}
    field_conf: dict[str, float | None] = {}

    def record(key: str, val: Any, boost: float = 0.0) -> None:
        if val is not None and val != "" and val != []:
            fields[key] = val
            field_conf[key] = round(min(1.0, max(0.0, base_conf + boost)), 4) if base_conf is not None else None

    # Identifiers
    m_clm = re.search(r"\b(CLM-\d{4}|C-\d{3,6})\b", text, re.I)
    if m_clm:
        record("claim_id", m_clm.group(1).upper())

    m_pat = re.search(r"\b(PAT-\d{4})\b", text, re.I)
    if m_pat:
        record("patient_id", m_pat.group(1).upper())

    m_pol = re.search(r"\b((?:SUR|INV)-[A-Z0-9-]{4,})\b", text, re.I)
    if m_pol:
        record("policy_id", m_pol.group(1).upper())

    m_bill = re.search(r"\b(BILL-(?:CLM-\d{4}|C-\d+)-(?:01|DUP))\b", text, re.I)
    if m_bill:
        record("bill_number", m_bill.group(1).upper())

    # Hospital name
    hosp_val = _line_value_after_label(text, [r"Hospital Name"])
    if not hosp_val:
        first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
        for suffix in (" - PHARMACY", " - DIAGNOSTIC", " FINAL ITEMIZED"):
            if suffix.lower() in first_line.lower():
                first_line = first_line[: first_line.lower().index(suffix.lower())].strip()
        if any(w in first_line.lower() for w in ("hospital", "medical", "institute", "nursing home", "care", "health")):
            hosp_val = first_line.title()
    if hosp_val:
        record("hospital_name", hosp_val)

    # Dates & Stay Days
    adm_raw = _line_value_after_label(text, [r"Admission Date", r"Date of Admission", r"Adm\.?\s*Date"])
    if adm_raw:
        adm_iso = parse_date_str(adm_raw)
        if adm_iso:
            record("admission_date", adm_iso)

    dis_raw = _line_value_after_label(text, [r"Discharge Date", r"Date of Discharge", r"Dis\.?\s*Date"])
    if dis_raw:
        dis_iso = parse_date_str(dis_raw)
        if dis_iso:
            record("discharge_date", dis_iso)

    stay_raw = _line_value_after_label(text, [r"Stay Duration", r"Stay Days", r"Length of Stay"])
    if stay_raw:
        m_days = re.search(r"\b(\d{1,2})\s*Days?\b", stay_raw, re.I)
        if m_days:
            record("stay_days", int(m_days.group(1)))

    # Diagnosis & Procedure Codes
    # Handle valid ICD-10 like A97.1, K35.80, S82.201A, and malformed test codes like Z99.91X
    icd_matches = re.findall(r"\b([A-Z]\d{2}\.\d{1,3}[A-Z]?)\b", text)
    if icd_matches:
        dedup_icd = list(dict.fromkeys(icd_matches))
        record("diagnosis_codes", dedup_icd)

    proc_matches = re.findall(r"\b(PROC-[A-Z]+-\d{3})\b", text.upper())
    if proc_matches:
        dedup_proc = list(dict.fromkeys(proc_matches))
        record("procedure_codes", dedup_proc)

    # Document-type specific extraction
    if doc_type == "claim_form":
        for key, pats in [
            ("room_rent_total", [r"Room Charges"]),
            ("doctor_nursing", [r"Doctor\s*[&]\s*Nursing"]),
            ("medicines", [r"Medicines"]),
            ("consumables", [r"Consumables"]),
            ("claimed_total", [r"Total Claimed Amount"]),
        ]:
            raw = _line_value_after_label(text, pats)
            amt = parse_inr_amount(raw or "")
            if amt is not None:
                record(key, amt)

    elif doc_type == "hospital_bill":
        for key, pats in [
            ("room_rent_per_day", [r"Room Rent Per Day"]),
            ("room_rent_total", [r"Room\s*[&]\s*Boarding Subtotal"]),
            ("doctor_nursing", [r"Doctor\s*[&]\s*Nursing Charges"]),
            ("medicines", [r"Medicines\s*[&]\s*Pharmacy"]),
            ("consumables", [r"Medical Consumables"]),
            ("printed_bill_total", [r"GRAND TOTAL(?:\s*\(INR\))?"]),
            ("icu_charge_per_day", [r"ICU\s*(?:Charge|Tariff)\s*Per\s*Day"]),
        ]:
            raw = _line_value_after_label(text, pats)
            amt = parse_inr_amount(raw or "")
            if amt is not None:
                record(key, amt)

        icu_days_raw = _line_value_after_label(text, [r"ICU\s*Stay\s*(?:Days|Duration)"])
        if icu_days_raw:
            m_icu_d = re.search(r"\b(\d{1,2})\s*Days?(?:\(s\))?\b|\b(\d{1,2})\s*Day\(s\)\b", icu_days_raw, re.I)
            if m_icu_d:
                record("icu_days", int(m_icu_d.group(1) or m_icu_d.group(2)))

        # Parse itemized bill line items from pdfplumber tables, single-line OCR, or multi-line PDF blocks
        parsed_items: list[dict[str, Any]] = []
        for tbl in extracted.get("tables") or []:
            for row in tbl:
                cell_text = " ".join(str(c).replace("\n", " ") for c in row if c)
                m_tbl = re.search(
                    r"((?:SAC|PROC|PHARM|CONS)-[A-Z0-9-]+)\s+(.+?)\s+(\d+)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\b",
                    cell_text,
                    re.I,
                )
                if m_tbl:
                    parsed_items.append(
                        {
                            "code": m_tbl.group(1).upper(),
                            "description": m_tbl.group(2).strip(),
                            "quantity": int(m_tbl.group(3)),
                            "unit_rate": float(m_tbl.group(4).replace(",", "")),
                            "amount": float(m_tbl.group(5).replace(",", "")),
                        }
                    )

        if not parsed_items:
            for ln in text.splitlines():
                clean_ln = re.sub(r"\s*\|\s*", " ", ln).strip()
                m_row = re.match(
                    r"^\s*(?:\S{1,4}\s+)?((?:SAC|PROC|PHARM|CONS)-[A-Z0-9-]+)\s+(.+?)\s+(\d+)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s*$",
                    clean_ln,
                    re.I,
                )
                if m_row:
                    code = _normalize_id_token(m_row.group(1), "")
                    code = re.sub(r"-O(\d)", r"-0\1", code)
                    parsed_items.append(
                        {
                            "code": code,
                            "description": m_row.group(2).strip(),
                            "quantity": int(m_row.group(3)),
                            "unit_rate": float(m_row.group(4).replace(",", "")),
                            "amount": float(m_row.group(5).replace(",", "")),
                        }
                    )

        if len(parsed_items) < 4:
            parsed_items_multiline: list[dict[str, Any]] = []
            raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            for i, ln in enumerate(raw_lines):
                if re.fullmatch(r"(?:SAC|PROC|PHARM|CONS)-[A-Z0-9-]+", ln, re.I):
                    desc_parts: list[str] = []
                    qty_val: int | None = None
                    rate_val: float | None = None
                    amt_val: float | None = None
                    for j in range(i + 1, min(len(raw_lines), i + 10)):
                        tok = raw_lines[j]
                        if re.fullmatch(r"(?:SAC|PROC|PHARM|CONS)-[A-Z0-9-]+", tok, re.I):
                            break
                        if qty_val is None and re.fullmatch(r"\d{1,3}", tok):
                            qty_val = int(tok)
                        elif qty_val is not None and rate_val is None and re.fullmatch(r"[\d,]+\.\d{2}", tok):
                            rate_val = float(tok.replace(",", ""))
                        elif qty_val is not None and rate_val is not None and re.fullmatch(r"[\d,]+\.\d{2}", tok):
                            amt_val = float(tok.replace(",", ""))
                            break
                        elif qty_val is None:
                            desc_parts.append(tok)
                    if qty_val is not None and rate_val is not None and amt_val is not None:
                        parsed_items_multiline.append(
                            {
                                "code": ln.upper(),
                                "description": " ".join(desc_parts),
                                "quantity": qty_val,
                                "unit_rate": rate_val,
                                "amount": amt_val,
                            }
                        )
            if len(parsed_items_multiline) > len(parsed_items):
                parsed_items = parsed_items_multiline

        # Also check repeated PROC codes strictly inside the itemized table body (starting at row 1 SAC-999311)
        m_start = re.search(r"SAC-999311", text, re.I)
        m_end = re.search(r"Room\s*Rent\s*Per", text, re.I)
        if m_start:
            start_pos = m_start.start()
            end_pos = m_end.start() if (m_end and m_end.start() > start_pos) else len(text)
            table_body = text[start_pos:end_pos]
            proc_codes_in_body = re.findall(r"\b(PROC-[A-Z]+-\d{3})\b", table_body.upper())
            dup_procs_body = [c for c, cnt in Counter(proc_codes_in_body).items() if cnt > 1]
        else:
            dup_procs_body = []

        if parsed_items:
            record("line_items_count", len(parsed_items))
            record("line_items_sum", round(sum(x["amount"] for x in parsed_items), 2))
            proc_codes_in_bill = [x["code"] for x in parsed_items if x["code"].startswith("PROC-")]
            dup_procs = sorted(set([c for c, cnt in Counter(proc_codes_in_bill).items() if cnt > 1] + dup_procs_body))
            if dup_procs:
                record("duplicate_procedure_codes", dup_procs)
            fields["line_items"] = parsed_items
        elif dup_procs_body:
            record("duplicate_procedure_codes", dup_procs_body)

    elif doc_type == "policy_schedule":
        pol_status = _line_value_after_label(text, [r"Policy Status"])
        if pol_status:
            record("policy_status", pol_status.strip().lower())
        p_start = _line_value_after_label(text, [r"Policy Start Date"])
        if p_start and parse_date_str(p_start):
            record("policy_start_date", parse_date_str(p_start))
        p_end = _line_value_after_label(text, [r"Policy End Date"])
        if p_end and parse_date_str(p_end):
            record("policy_end_date", parse_date_str(p_end))
        si_raw = _line_value_after_label(text, [r"Sum Insured"])
        if si_raw and parse_inr_amount(si_raw) is not None:
            record("sum_insured", parse_inr_amount(si_raw))
        rl_raw = _line_value_after_label(text, [r"Room Rent Limit"])
        if rl_raw and parse_inr_amount(rl_raw) is not None:
            record("room_rent_limit", parse_inr_amount(rl_raw))
        icu_rl_raw = _line_value_after_label(text, [r"ICU(?:\s*Room)?\s*Limit(?:\s*Per\s*Day)?"])
        if icu_rl_raw and parse_inr_amount(icu_rl_raw) is not None:
            record("icu_limit_per_day", parse_inr_amount(icu_rl_raw))
        sublimit_raw = _line_value_after_label(text, [r"Disease\s*Sub[-\s]?Limit", r"Condition\s*Sub[-\s]?Limit"])
        if sublimit_raw and parse_inr_amount(sublimit_raw) is not None:
            record("disease_sublimit", parse_inr_amount(sublimit_raw))
        cp_raw = _line_value_after_label(text, [r"Co-Payment Percentage"])
        if cp_raw:
            pct = parse_percentage(cp_raw)
            if pct is not None:
                record("co_payment_pct", pct)
        ded_raw = _line_value_after_label(text, [r"Annual Deductible", r"Policy Deductible"])
        if ded_raw and parse_inr_amount(ded_raw) is not None:
            record("deductible", parse_inr_amount(ded_raw))
        cons_cov = _line_value_after_label(text, [r"Consumables Coverage"])
        if cons_cov:
            record("consumables_covered", "excluded" not in cons_cov.lower())
        excl_raw = _line_value_after_label(text, [r"Policy Exclusions"])
        if excl_raw:
            record("exclusions", [e.strip() for e in excl_raw.split(";") if e.strip()])

    return {
        "document_type": doc_type,
        "fields": fields,
        "field_confidences": field_conf,
    }


def ingest_claim_package(
    claim_id: str,
    documents_dir: str | Path | None = None,
    file_paths: list[str | Path] | None = None,
    *,
    ocr_backend: str = "tesseract",
    glm_ocr_adapter: Any | None = None,
    unload_glm_after_ocr: bool = False,
) -> dict[str, Any]:
    """Run local extraction, classification, normalization, and consistency checks on PDFs."""
    if ocr_backend not in SUPPORTED_OCR_BACKENDS:
        raise ValueError(f"Unsupported ocr_backend '{ocr_backend}'; expected one of {SUPPORTED_OCR_BACKENDS}")

    if file_paths is not None:
        pdfs = sorted(Path(p) for p in file_paths)
    elif documents_dir is not None:
        pdfs = sorted(Path(documents_dir).glob("*.pdf"))
    else:
        raise ValueError("Either documents_dir or file_paths must be provided")

    active_glm_adapter = glm_ocr_adapter
    if ocr_backend in ("glm_ocr", "glm_ocr_with_tesseract_fallback") and active_glm_adapter is None:
        from suraksha_claim_processor.glm_ocr_adapter import GlmOcrAdapter

        active_glm_adapter = GlmOcrAdapter()

    per_document: list[dict[str, Any]] = []
    by_type: dict[str, list[dict[str, Any]]] = defaultdict(list)
    used_glm_for_scan = False

    for pdf in pdfs:
        raw_ext = extract_pdf_content(
            pdf,
            ocr_backend=ocr_backend,
            glm_ocr_adapter=active_glm_adapter,
        )
        if raw_ext.get("detected_mode") == "scanned_pdf" and ocr_backend in ("glm_ocr", "glm_ocr_with_tesseract_fallback"):
            used_glm_for_scan = True
        cls = classify_document(raw_ext["text"], filename=pdf.name)
        doc_type = cls["document_type"]
        parsed = extract_document_fields(raw_ext, doc_type)
        entry = {
            "filename": pdf.name,
            "path": str(pdf),
            "detected_mode": raw_ext["detected_mode"],
            "extraction_method": raw_ext["extraction_method"],
            "ocr_backend": raw_ext.get("ocr_backend", ocr_backend),
            "ocr_confidence": raw_ext["ocr_confidence"],
            "ocr_confidence_available": raw_ext.get("ocr_confidence_available", True),
            "fallback_used": raw_ext.get("fallback_used", False),
            "ocr_latency_ms": raw_ext.get("ocr_latency_ms", 0.0),
            "ocr_error": raw_ext.get("ocr_error"),
            "ocr_pages": raw_ext.get("ocr_pages", []),
            "deskew_angle_deg": raw_ext["deskew_angle_deg"],
            "classified_type": doc_type,
            "classification_confidence": cls["confidence"],
            "fields": parsed["fields"],
            "field_confidences": parsed["field_confidences"],
            "extracted_text": raw_ext["text"],
        }
        per_document.append(entry)
        by_type[doc_type].append(entry)

    if unload_glm_after_ocr and used_glm_for_scan and active_glm_adapter is not None:
        active_glm_adapter.unload_model()

    missing_documents = [dtp for dtp in REQUIRED_DOCUMENT_TYPES if not by_type.get(dtp)]
    duplicate_documents = [dtp for dtp, docs in by_type.items() if len(docs) > 1]

    consistency_issues: list[dict[str, Any]] = []

    if "hospital_bill" in duplicate_documents:
        consistency_issues.append(
            {
                "issue_type": "duplicate_bill",
                "documents_involved": [d["filename"] for d in by_type["hospital_bill"]],
                "details": "Multiple hospital bill documents detected in claim package",
            }
        )

    def _collect_distinct(field_name: str, skip_types: set[str] | None = None) -> dict[Any, list[str]]:
        vals: dict[Any, list[str]] = defaultdict(list)
        for doc in per_document:
            if skip_types and doc["classified_type"] in skip_types:
                continue
            if field_name in doc["fields"]:
                val = doc["fields"][field_name]
                key = tuple(val) if isinstance(val, list) else val
                vals[key].append(doc["classified_type"])
        return vals

    for fname, issue_type in [
        ("patient_id", "patient_id_mismatch"),
        ("policy_id", "policy_id_mismatch"),
        ("admission_date", "date_conflict"),
        ("discharge_date", "date_conflict"),
        ("stay_days", "stay_days_mismatch"),
    ]:
        distinct = _collect_distinct(fname)
        if len(distinct) > 1:
            consistency_issues.append(
                {
                    "issue_type": issue_type,
                    "field": fname,
                    "observed_values": {str(k): v for k, v in distinct.items()},
                    "details": f"Conflicting {fname} values across documents: {list(distinct.keys())}",
                }
            )

    # Hospital name normalization check (token overlap tolerant of OCR/wrap truncation)
    hosp_entries: list[tuple[str, set[str]]] = []
    for doc in per_document:
        if doc["classified_type"] in ("claim_form", "hospital_bill", "discharge_summary"):
            h = doc["fields"].get("hospital_name")
            if h:
                norm_h = re.sub(r"[^a-z0-9\s]", " ", h.lower())
                tokens = {t for t in norm_h.split() if len(t) > 2}
                if tokens:
                    hosp_entries.append((doc["classified_type"], tokens))
    if len(hosp_entries) >= 2:
        anchor_type, anchor_tokens = hosp_entries[0]
        mismatched = [
            (dtp, toks)
            for dtp, toks in hosp_entries[1:]
            if len(anchor_tokens & toks) / max(1, min(len(anchor_tokens), len(toks))) < 0.6
        ]
        if mismatched:
            consistency_issues.append(
                {
                    "issue_type": "hospital_name_mismatch",
                    "observed_values": {dtp: " ".join(sorted(toks)) for dtp, toks in hosp_entries},
                    "details": "Hospital names differ across claim documents",
                }
            )

    # Diagnosis code consistency across clinical docs
    diag_map: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for doc in per_document:
        if doc["classified_type"] in ("claim_form", "hospital_bill", "discharge_summary", "prescription_or_lab"):
            codes = doc["fields"].get("diagnosis_codes")
            if codes:
                diag_map[tuple(sorted(codes))].append(doc["classified_type"])
    if len(diag_map) > 1:
        consistency_issues.append(
            {
                "issue_type": "diagnosis_mismatch",
                "observed_values": {"/".join(k): v for k, v in diag_map.items()},
                "details": f"Diagnosis codes differ across documents: {list(diag_map.keys())}",
            }
        )

    # Bill arithmetic & unreadable-amount checks
    bill_docs = by_type.get("hospital_bill", [])
    primary_bill = bill_docs[0] if bill_docs else None
    unreadable_amounts = False
    if primary_bill:
        bf = primary_bill["fields"]
        printed_tot = bf.get("printed_bill_total")
        line_sum = bf.get("line_items_sum")
        subtotals_present = all(
            bf.get(k) is not None
            for k in ("room_rent_per_day", "doctor_nursing", "medicines", "consumables")
        )
        if not subtotals_present or printed_tot is None:
            unreadable_amounts = True
            consistency_issues.append(
                {
                    "issue_type": "unreadable_bill_amounts",
                    "documents_involved": [primary_bill["filename"]],
                    "details": "One or more monetary fields on hospital bill could not be read reliably",
                }
            )
        else:
            subtotals_sum = round(
                float(bf.get("room_rent_total") or (float(bf["room_rent_per_day"]) * float(bf.get("stay_days") or 1)))
                + float(bf["doctor_nursing"])
                + float(bf["medicines"])
                + float(bf["consumables"]),
                2,
            )
            mismatch_via_subtotals = abs(float(printed_tot) - subtotals_sum) > 1.0
            mismatch_via_lines = (
                line_sum is not None
                and bf.get("line_items_count", 0) >= 8
                and abs(float(printed_tot) - float(line_sum)) > 1.0
            )
            if mismatch_via_subtotals or mismatch_via_lines:
                consistency_issues.append(
                    {
                        "issue_type": "bill_total_mismatch",
                        "documents_involved": [primary_bill["filename"]],
                        "details": f"Printed grand total {printed_tot} does not match subtotals {subtotals_sum} / items {line_sum}",
                    }
                )
        if bf.get("duplicate_procedure_codes"):
            consistency_issues.append(
                {
                    "issue_type": "duplicate_procedure_line_item",
                    "documents_involved": [primary_bill["filename"]],
                    "details": f"Repeated procedure code(s) on bill: {bf['duplicate_procedure_codes']}",
                }
            )

    # Assemble merged structured claim data prioritizing authoritative documents
    claim_form_f = (by_type.get("claim_form") or [{}])[0].get("fields", {})
    bill_f = primary_bill.get("fields", {}) if primary_bill else {}
    ds_f = (by_type.get("discharge_summary") or [{}])[0].get("fields", {})
    pol_f = (by_type.get("policy_schedule") or [{}])[0].get("fields", {})

    merged_data: dict[str, Any] = {
        "claim_id": claim_id,
        "hospital_name": ds_f.get("hospital_name") or claim_form_f.get("hospital_name") or bill_f.get("hospital_name"),
        "patient_id": pol_f.get("patient_id") or claim_form_f.get("patient_id") or bill_f.get("patient_id"),
        "policy_id": pol_f.get("policy_id") or claim_form_f.get("policy_id") or bill_f.get("policy_id"),
        "admission_date": claim_form_f.get("admission_date") or ds_f.get("admission_date") or bill_f.get("admission_date"),
        "discharge_date": claim_form_f.get("discharge_date") or ds_f.get("discharge_date") or bill_f.get("discharge_date"),
        "stay_days": ds_f.get("stay_days") or claim_form_f.get("stay_days") or bill_f.get("stay_days"),
        "room_rent_per_day": bill_f.get("room_rent_per_day"),
        "doctor_nursing": bill_f.get("doctor_nursing") if bill_f.get("doctor_nursing") is not None else claim_form_f.get("doctor_nursing"),
        "medicines": bill_f.get("medicines") if bill_f.get("medicines") is not None else claim_form_f.get("medicines"),
        "consumables": bill_f.get("consumables") if bill_f.get("consumables") is not None else claim_form_f.get("consumables"),
        "printed_bill_total": bill_f.get("printed_bill_total") if bill_f.get("printed_bill_total") is not None else claim_form_f.get("claimed_total"),
        "line_items_sum": bill_f.get("line_items_sum"),
        "line_items_count": bill_f.get("line_items_count"),
        "icu_days": bill_f.get("icu_days"),
        "icu_charge_per_day": bill_f.get("icu_charge_per_day"),
        "diagnosis_codes": claim_form_f.get("diagnosis_codes") or ds_f.get("diagnosis_codes") or bill_f.get("diagnosis_codes") or [],
        "procedure_codes": ds_f.get("procedure_codes") or claim_form_f.get("procedure_codes") or bill_f.get("procedure_codes") or [],
        "policy_record": {
            "policy_id": pol_f.get("policy_id"),
            "policy_status": pol_f.get("policy_status"),
            "policy_start_date": pol_f.get("policy_start_date"),
            "policy_end_date": pol_f.get("policy_end_date"),
            "sum_insured": pol_f.get("sum_insured"),
            "room_rent_limit": pol_f.get("room_rent_limit"),
            "icu_limit_per_day": pol_f.get("icu_limit_per_day"),
            "disease_sublimit": pol_f.get("disease_sublimit"),
            "deductible": pol_f.get("deductible", 0.0),
            "co_payment_pct": pol_f.get("co_payment_pct"),
            "consumables_covered": pol_f.get("consumables_covered"),
            "exclusions": pol_f.get("exclusions", []),
        },
        "duplicate_procedure_codes": bill_f.get("duplicate_procedure_codes", []),
        "unreadable_amounts": unreadable_amounts,
    }

    all_have_conf = bool(per_document) and all(
        isinstance(d.get("ocr_confidence"), (int, float)) for d in per_document
    )
    mean_ocr_conf = (
        round(sum(float(d["ocr_confidence"]) for d in per_document) / len(per_document), 4)
        if all_have_conf
        else None
    )
    scanned_docs = [d for d in per_document if d.get("detected_mode") == "scanned_pdf"]
    ocr_telemetry = {
        "ocr_backend": ocr_backend,
        "scanned_documents": len(scanned_docs),
        "scanned_pages": sum(len(d.get("ocr_pages") or []) or 1 for d in scanned_docs),
        "total_ocr_latency_ms": round(sum(float(d.get("ocr_latency_ms") or 0.0) for d in per_document), 2),
        "ocr_errors": [d["ocr_error"] for d in per_document if d.get("ocr_error")],
        "fallbacks_used": sum(1 for d in per_document if d.get("fallback_used")),
    }

    return {
        "claim_id": claim_id,
        "document_count": len(per_document),
        "missing_documents": missing_documents,
        "duplicate_documents": duplicate_documents,
        "consistency_issues": consistency_issues,
        "mean_ocr_confidence": mean_ocr_conf,
        "ocr_confidence_available": all_have_conf,
        "ocr_backend": ocr_backend,
        "ocr_telemetry": ocr_telemetry,
        "documents": per_document,
        "merged_data": merged_data,
    }
