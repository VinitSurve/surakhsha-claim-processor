#!/usr/bin/env python3
"""Rich synthetic PDF packet and scan-degradation renderer for expanded dataset."""

from __future__ import annotations

import hashlib
import io
import random
from pathlib import Path
from typing import Any

import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

DATE_FORMATS = ("%d/%m/%Y", "%d-%b-%Y", "%Y-%m-%d", "%d.%m.%Y")
CURRENCY_STYLES = ("rs_dot", "inr_prefix", "rs_slash", "indian_lakh")
FONT_FAMILIES = (
    ("Helvetica", "Helvetica-Bold"),
    ("Times-Roman", "Times-Bold"),
    ("Courier", "Courier-Bold"),
)


def fmt_date(iso_date: str, style: str) -> str:
    import datetime as dt

    return dt.date.fromisoformat(iso_date).strftime(style)


def _format_indian_number(amount: float) -> str:
    neg = amount < 0
    val = abs(amount)
    whole, frac = f"{val:.2f}".split(".")
    if len(whole) <= 3:
        grouped = whole
    else:
        last3 = whole[-3:]
        rest = whole[:-3]
        parts: list[str] = []
        while len(rest) > 2:
            parts.append(rest[-2:])
            rest = rest[:-2]
        if rest:
            parts.append(rest)
        grouped = ",".join(reversed(parts)) + "," + last3
    return f"{'-' if neg else ''}{grouped}.{frac}"


def fmt_currency(amount: float, style: str) -> str:
    if style == "rs_dot":
        return f"Rs. {amount:,.2f}"
    if style == "inr_prefix":
        return f"INR {amount:,.2f}"
    if style == "rs_slash":
        return f"Rs {int(round(amount)):,}/-"
    return f"Rs. {_format_indian_number(amount)}"


def _wrap_text(text: str, max_chars: int) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for w in words:
        if cur_len + len(w) + (1 if cur else 0) > max_chars:
            lines.append(" ".join(cur))
            cur = [w]
            cur_len = len(w)
        else:
            cur.append(w)
            cur_len += len(w) + (1 if cur[:-1] else 0)
    if cur:
        lines.append(" ".join(cur))
    return lines


def _draw_synthetic_header_footer(
    c: canvas.Canvas,
    title: str,
    subtitle: str,
    footer_text: str,
    font_reg: str,
    font_bold: str,
    layout_idx: int,
) -> float:
    w, h = A4
    margin = 15 * mm
    palette = (
        ("#EAF0F6", "#0F2B46"),
        ("#E6F4F1", "#114B43"),
        ("#F3EEF8", "#2B1B4D"),
        ("#FFF4E6", "#6B3800"),
        ("#F1F5F9", "#1E293B"),
        ("#FDF2F4", "#5B1224"),
    )[layout_idx % 6]
    bg_hex, fg_hex = palette
    c.setFillColor(colors.HexColor(bg_hex))
    c.rect(0, h - 30 * mm, w, 30 * mm, fill=1, stroke=0)
    c.setFillColor(colors.HexColor(fg_hex))
    c.setFont(font_bold, 12.2)
    c.drawString(margin, h - 12 * mm, title[:66])
    c.setFont(font_reg, 8.6)
    c.drawString(margin, h - 18.5 * mm, subtitle[:92])
    c.setFillColor(colors.HexColor("#991B1B"))
    c.setFont(font_bold, 7.6)
    c.drawRightString(w - margin, h - 8.5 * mm, "SYNTHETIC - FICTIONAL EVALUATION DOCUMENT")
    c.setFillColor(colors.black)
    c.setStrokeColor(colors.HexColor(fg_hex))
    c.setLineWidth(1.0)
    c.line(margin, h - 30 * mm, w - margin, h - 30 * mm)

    c.setStrokeColor(colors.HexColor("#CCCCCC"))
    c.setLineWidth(0.5)
    c.line(margin, 14 * mm, w - margin, 14 * mm)
    c.setFont(font_reg, 7.5)
    c.setFillColor(colors.HexColor("#555555"))
    c.drawString(margin, 9.5 * mm, f"{footer_text} | SYNTHETIC DATA (NOT A REAL MEDICAL/INSURANCE RECORD)")
    c.setFillColor(colors.black)
    return h - 37 * mm


def _draw_kv_rows(
    c: canvas.Canvas,
    rows: list[tuple[str, str]],
    y_start: float,
    font_reg: str,
    font_bold: str,
    *,
    font_size: float = 9.2,
    two_col: bool = False,
) -> float:
    w, _ = A4
    margin = 15 * mm
    y = y_start
    line_step = 5.1 * mm
    if not two_col:
        for k, v in rows:
            if y < 24 * mm:
                c.showPage()
                y = A4[1] - 20 * mm
            c.setFont(font_bold, font_size)
            c.drawString(margin, y, f"{k}:")
            c.setFont(font_reg, font_size)
            wrapped = _wrap_text(str(v), 70)
            for idx, ln in enumerate(wrapped):
                c.drawString(margin + 54 * mm, y - idx * 4.2 * mm, ln)
            y -= max(line_step, len(wrapped) * 4.2 * mm + 1.4 * mm)
        return y

    col_w = (w - 2 * margin) / 2
    for i in range(0, len(rows), 2):
        if y < 24 * mm:
            c.showPage()
            y = A4[1] - 20 * mm
        pair = rows[i : i + 2]
        max_h = line_step
        for col_idx, (k, v) in enumerate(pair):
            x0 = margin + col_idx * col_w
            c.setFont(font_bold, font_size)
            c.drawString(x0, y, f"{k}:")
            c.setFont(font_reg, font_size)
            wrapped = _wrap_text(str(v), 28)
            for w_idx, ln in enumerate(wrapped[:2]):
                c.drawString(x0 + 30 * mm, y - w_idx * 4.1 * mm, ln)
            max_h = max(max_h, len(wrapped[:2]) * 4.1 * mm + 1.5 * mm)
        y -= max_h
    return y


def apply_scan_degradation(
    pil_img: Image.Image,
    scan_profile: str,
    rng: random.Random,
    obscure_box: tuple[float, float, float, float] | None = None,
) -> Image.Image:
    """Apply scanner, rotation, blur, faint contrast, or handwritten annotation artifacts."""
    img = pil_img.convert("RGB")
    w, h = img.size

    if scan_profile == "obscured_amounts_scan":
        draw = ImageDraw.Draw(img)
        if obscure_box is None:
            obscure_box = (w * 0.48, h * 0.48, w * 0.94, h * 0.86)
        x0, y0, x1, y1 = [int(v) for v in obscure_box]
        draw.rectangle([x0, y0, x1, y1], fill=(228, 228, 228))
        for _ in range(18):
            rx0 = rng.randint(x0, max(x0 + 5, x1 - 30))
            ry0 = rng.randint(y0, max(y0 + 5, y1 - 15))
            rx1 = min(x1, rx0 + rng.randint(25, 90))
            ry1 = min(y1, ry0 + rng.randint(6, 18))
            shade = rng.randint(35, 95)
            draw.rectangle([rx0, ry0, rx1, ry1], fill=(shade, shade, shade))
        return img.filter(ImageFilter.GaussianBlur(radius=1.1))

    if scan_profile == "handwritten_annotated_scan":
        draw = ImageDraw.Draw(img)
        # Simulated clerk/physician margin note + stamp without obscuring core OCR totals
        draw.rectangle([int(w * 0.66), int(h * 0.14), int(w * 0.92), int(h * 0.21)], outline=(24, 58, 128), width=2)
        draw.text((int(w * 0.675), int(h * 0.155)), "VERIFIED - BILLING DESK", fill=(24, 58, 128))
        draw.text((int(w * 0.675), int(h * 0.18)), f"Ref #{rng.randint(100, 999)} / OK", fill=(24, 58, 128))
        return img.rotate(rng.uniform(-1.0, 1.0), resample=Image.Resampling.BICUBIC, fillcolor=(250, 250, 248))

    if scan_profile == "rotated_scan":
        # Moderate tilt within deskew tolerance (2.8 - 4.2 deg)
        angle = rng.choice([-1, 1]) * rng.uniform(2.5, 4.0)
        return img.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=(249, 249, 246))

    if scan_profile == "skewed_scan":
        angle = rng.choice([-1, 1]) * rng.uniform(1.1, 2.3)
        return img.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=(250, 250, 248))

    if scan_profile == "low_res_scan":
        scale = rng.uniform(0.55, 0.66)
        small = img.resize((int(w * scale), int(h * scale)), Image.Resampling.BILINEAR)
        return small.resize((w, h), Image.Resampling.BICUBIC)

    if scan_profile == "noisy_blurred_scan":
        img = img.filter(ImageFilter.GaussianBlur(radius=0.5))
        arr = np.array(img, dtype=np.int16)
        np_rng = np.random.default_rng(rng.randint(1, 2**31 - 1))
        delta = np_rng.normal(0, 6.5, size=arr.shape).astype(np.int16)
        return Image.fromarray(np.clip(arr + delta, 0, 255).astype(np.uint8))

    if scan_profile == "faint_text_scan":
        img = ImageEnhance.Contrast(img).enhance(0.64)
        return ImageEnhance.Brightness(img).enhance(1.05)

    return img


def rasterize_to_scanned_pdf(
    digital_pdf_bytes: bytes,
    scan_profile: str,
    rng: random.Random,
    obscure_box_rel: tuple[float, float, float, float] | None = None,
) -> bytes:
    """Rasterize PDF pages at 165 DPI into an image-only scanned PDF."""
    src_doc = pymupdf.open(stream=digital_pdf_bytes, filetype="pdf")
    out_doc = pymupdf.open()
    for idx, page in enumerate(src_doc):
        pix = page.get_pixmap(dpi=165, alpha=False)
        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
        obscure_box = None
        if obscure_box_rel is not None and idx == len(src_doc) - 1:
            obscure_box = (
                obscure_box_rel[0] * pix.width,
                obscure_box_rel[1] * pix.height,
                obscure_box_rel[2] * pix.width,
                obscure_box_rel[3] * pix.height,
            )
        degraded = apply_scan_degradation(img, scan_profile, rng, obscure_box=obscure_box)
        buf = io.BytesIO()
        quality = 74 if scan_profile in ("noisy_blurred_scan", "low_res_scan") else 84
        degraded.save(buf, format="JPEG", quality=quality)
        new_page = out_doc.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(new_page.rect, stream=buf.getvalue())
    out_bytes = out_doc.tobytes(deflate=True)
    src_doc.close()
    out_doc.close()
    return out_bytes


def render_claim_form_pdf(
    spec: dict[str, Any],
    doc_fields: dict[str, Any],
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
    curr_style: str,
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    font_reg, font_bold = font_pair
    y = _draw_synthetic_header_footer(
        c,
        "SURAKSHA HEALTH INSURANCE CO. LTD.",
        "Cashless Hospitalization Claim Form (Part A & B) | Pre-Auth & TPA Submission",
        f"Claim Ref: {doc_fields['claim_id']} | Synthetic Policy: {doc_fields['policy_id']}",
        font_reg,
        font_bold,
        layout_idx,
    )
    rows = [
        ("Claim ID", doc_fields["claim_id"]),
        ("Policy Number", doc_fields["policy_id"]),
        ("Plan Name", spec["policy"]["plan_name"]),
        ("Patient ID", doc_fields["patient_id"]),
        ("Patient Name", f"{spec['patient']['full_name']} ({spec['patient']['age']}Y/{spec['patient']['gender']})"),
        ("Hospital Name", doc_fields["hospital_name"]),
        ("Hospital City", f"{spec['hospital']['city']}, {spec['hospital']['state']}"),
        ("Admission Type", spec.get("admission", {}).get("admission_type", "Cashless").upper()),
        ("Admission Date", fmt_date(doc_fields["admission_date"], date_style)),
        ("Discharge Date", fmt_date(doc_fields["discharge_date"], date_style)),
        ("Stay Duration", f"{doc_fields['stay_days']} Days ({spec['admission']['ward_type']})"),
        ("Diagnosis Code", ", ".join(doc_fields["diagnosis_codes"])),
        ("Diagnosis", "; ".join(doc_fields["diagnosis_descriptions"])),
        ("Procedure Code", ", ".join(doc_fields["procedure_codes"])),
        ("Procedure", "; ".join(doc_fields["procedure_descriptions"])),
        ("Room Charges", fmt_currency(doc_fields["room_rent_total"], curr_style)),
        ("Doctor & Nursing", fmt_currency(doc_fields["doctor_nursing"], curr_style)),
        ("Medicines", fmt_currency(doc_fields["medicines"], curr_style)),
        ("Consumables", fmt_currency(doc_fields["consumables"], curr_style)),
        ("Total Claimed Amount", fmt_currency(doc_fields["claimed_total"], curr_style)),
    ]
    y = _draw_kv_rows(c, rows, y, font_reg, font_bold, font_size=9.2, two_col=(layout_idx % 2 == 1))
    y -= 5 * mm
    c.setFont(font_reg, 8.5)
    c.drawString(15 * mm, y, "Declaration: Synthetic fictional hospitalization claim record for benchmark verification only.")
    c.drawString(15 * mm, y - 6 * mm, f"Authorized Signatory: {spec['admission']['attending_doctor']}")
    c.showPage()
    c.save()
    return buf.getvalue(), "\n".join(f"{k}: {v}" for k, v in rows)


def render_hospital_bill_pdf(
    spec: dict[str, Any],
    doc_fields: dict[str, Any],
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
    curr_style: str,
    bill_number: str,
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, _ = A4
    margin = 15 * mm
    font_reg, font_bold = font_pair

    y = _draw_synthetic_header_footer(
        c,
        doc_fields["hospital_name"].upper(),
        f"FINAL ITEMIZED HOSPITAL BILL | ROHINI: {spec['hospital']['rohini_id']} | {spec['hospital']['city']}",
        f"Bill No: {bill_number} | Claim ID: {doc_fields['claim_id']}",
        font_reg,
        font_bold,
        layout_idx,
    )
    meta_rows = [
        ("Bill No", bill_number),
        ("Claim ID", doc_fields["claim_id"]),
        ("Patient ID", doc_fields["patient_id"]),
        ("Patient", spec["patient"]["full_name"]),
        ("Policy No", doc_fields["policy_id"]),
        ("Adm. Date", fmt_date(doc_fields["admission_date"], date_style)),
        ("Dis. Date", fmt_date(doc_fields["discharge_date"], date_style)),
        ("Stay Days", f"{doc_fields['stay_days']} Days"),
        ("ICD-10 Code", ", ".join(doc_fields["diagnosis_codes"])),
        ("Proc Code", ", ".join(doc_fields["procedure_codes"])),
    ]
    y = _draw_kv_rows(c, meta_rows, y, font_reg, font_bold, font_size=8.9, two_col=True)
    y -= 3 * mm

    col_x = [margin, margin + 10 * mm, margin + 36 * mm, margin + 115 * mm, margin + 129 * mm, margin + 155 * mm]

    def _draw_table_header(yc: float) -> float:
        c.setFillColor(colors.HexColor("#E8EEF5"))
        c.rect(margin, yc - 2 * mm, w - 2 * margin, 6.5 * mm, fill=1, stroke=1)
        c.setFillColor(colors.black)
        c.setFont(font_bold, 8.4)
        for x, lbl in zip(col_x, ["Sr", "Code", "Particulars / Description", "Qty", "Rate", "Amount"]):
            c.drawString(x + 1 * mm, yc, lbl)
        return yc - 6.5 * mm

    y = _draw_table_header(y)
    table_lines: list[str] = []
    for idx, item in enumerate(doc_fields["line_items"], start=1):
        desc_lines = _wrap_text(item["description"], 42)
        row_h = max(5.6 * mm, len(desc_lines) * 4.0 * mm + 1.8 * mm)
        if y - row_h < 48 * mm:
            c.showPage()
            y = _draw_synthetic_header_footer(
                c,
                doc_fields["hospital_name"].upper(),
                f"ITEMIZED HOSPITAL BILL (CONTD.) | Bill No: {bill_number}",
                f"Bill No: {bill_number} | Claim ID: {doc_fields['claim_id']}",
                font_reg,
                font_bold,
                layout_idx,
            )
            y = _draw_table_header(y)
        c.setLineWidth(0.3)
        c.line(margin, y - row_h + 4.3 * mm, w - margin, y - row_h + 4.3 * mm)
        c.setFont(font_reg, 8.1)
        c.drawString(col_x[0] + 1 * mm, y, str(idx))
        c.drawString(col_x[1] + 1 * mm, y, item["code"])
        for l_i, dl in enumerate(desc_lines[:2]):
            c.drawString(col_x[2] + 1 * mm, y - l_i * 4.0 * mm, dl)
        c.drawString(col_x[3] + 2 * mm, y, str(item["quantity"]))
        c.drawString(col_x[4] + 1 * mm, y, f"{item['unit_rate']:,.2f}")
        c.drawString(col_x[5] + 1 * mm, y, f"{item['amount']:,.2f}")
        table_lines.append(f"{idx} {item['code']} {item['description']} {item['quantity']} {item['unit_rate']:.2f} {item['amount']:.2f}")
        y -= row_h

    min_summary_y = 68 * mm if doc_fields.get("icu_days") else 56 * mm
    if y < min_summary_y:
        c.showPage()
        y = _draw_synthetic_header_footer(
            c,
            doc_fields["hospital_name"].upper(),
            f"FINAL BILL SUMMARY | Bill No: {bill_number}",
            f"Bill No: {bill_number} | Claim ID: {doc_fields['claim_id']}",
            font_reg,
            font_bold,
            layout_idx,
        )

    y -= 4 * mm
    summary_rows = [
        ("Room Rent Per Day", fmt_currency(doc_fields["room_rent_per_day"], curr_style)),
        ("Room & Boarding Subtotal", fmt_currency(doc_fields["room_rent_total"], curr_style)),
        ("Doctor & Nursing Charges", fmt_currency(doc_fields["doctor_nursing"], curr_style)),
        ("Medicines & Pharmacy", fmt_currency(doc_fields["medicines"], curr_style)),
        ("Medical Consumables", fmt_currency(doc_fields["consumables"], curr_style)),
    ]
    if doc_fields.get("icu_days") and doc_fields.get("icu_charge_per_day"):
        summary_rows.extend([
            ("ICU Stay Days", f"{int(doc_fields['icu_days'])} Days"),
            ("ICU Charge Per Day", fmt_currency(doc_fields["icu_charge_per_day"], curr_style)),
        ])
    summary_rows.append(("GRAND TOTAL (INR)", fmt_currency(doc_fields["printed_bill_total"], curr_style)))
    c.setLineWidth(0.8)
    c.line(margin, y + 3 * mm, w - margin, y + 3 * mm)
    _draw_kv_rows(c, summary_rows, y - 2 * mm, font_reg, font_bold, font_size=9.3, two_col=False)
    c.showPage()
    c.save()
    ref_text = "\n".join([f"{k}: {v}" for k, v in meta_rows] + table_lines + [f"{k}: {v}" for k, v in summary_rows])
    return buf.getvalue(), ref_text


def render_discharge_summary_pdf(
    spec: dict[str, Any],
    doc_fields: dict[str, Any],
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    margin = 15 * mm
    font_reg, font_bold = font_pair
    y = _draw_synthetic_header_footer(
        c,
        doc_fields["hospital_name"].upper(),
        f"CLINICAL DISCHARGE SUMMARY | {spec['hospital']['city']}, {spec['hospital']['state']}",
        f"IPD Summary | Claim ID: {doc_fields['claim_id']} | Patient ID: {doc_fields['patient_id']}",
        font_reg,
        font_bold,
        layout_idx,
    )
    rows = [
        ("Claim Reference", doc_fields["claim_id"]),
        ("Patient ID", doc_fields["patient_id"]),
        ("Patient Name", f"{spec['patient']['full_name']} ({spec['patient']['age']}Y / {spec['patient']['gender']})"),
        ("Policy Number", doc_fields["policy_id"]),
        ("Date of Admission", fmt_date(doc_fields["admission_date"], date_style)),
        ("Date of Discharge", fmt_date(doc_fields["discharge_date"], date_style)),
        ("Length of Stay", f"{doc_fields['stay_days']} Days"),
        ("Treating Consultant", spec["admission"]["attending_doctor"]),
        ("Primary Diagnosis (ICD-10)", f"{', '.join(doc_fields['diagnosis_codes'])} - {', '.join(doc_fields['diagnosis_descriptions'])}"),
        ("Procedure Performed", f"{', '.join(doc_fields['procedure_codes'])} - {', '.join(doc_fields['procedure_descriptions'])}"),
    ]
    y = _draw_kv_rows(c, rows, y, font_reg, font_bold, font_size=9.2, two_col=False)
    y -= 3 * mm
    course = spec["clinical"].get("clinical_course_note") or (
        f"Patient {spec['patient']['full_name']} presented with acute findings consistent with "
        f"{', '.join(doc_fields['diagnosis_descriptions'])}. Admitted to {spec['admission']['ward_type']} "
        f"and managed with {', '.join(doc_fields['procedure_descriptions'])}. "
        f"Stabilized across {doc_fields['stay_days']} days of inpatient care."
    )
    sections = [
        ("Hospital Course & Clinical Summary", course),
        ("Medications on Discharge", "; ".join(spec["clinical"]["medications"])),
        ("Condition at Discharge & Follow-Up", "Hemodynamically stable, afebrile, tolerating oral diet. Review in OPD after 7 days."),
    ]
    for title, body in sections:
        c.setFont(font_bold, 9.8)
        c.drawString(margin, y, title)
        y -= 4.8 * mm
        c.setFont(font_reg, 9.0)
        for ln in _wrap_text(body, 88):
            c.drawString(margin, y, ln)
            y -= 4.4 * mm
        y -= 3.5 * mm
    c.showPage()
    c.save()
    return buf.getvalue(), "\n".join([f"{k}: {v}" for k, v in rows] + [f"{t}: {b}" for t, b in sections])


def render_rx_or_lab_pdf(
    spec: dict[str, Any],
    doc_fields: dict[str, Any],
    subtype: str,
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, _ = A4
    margin = 15 * mm
    font_reg, font_bold = font_pair
    header_title = (
        f"{doc_fields['hospital_name'].upper()} - PHARMACY & PRESCRIPTION"
        if subtype == "prescription"
        else f"{doc_fields['hospital_name'].upper()} - DIAGNOSTIC LABORATORY REPORT"
    )
    y = _draw_synthetic_header_footer(
        c,
        header_title,
        f"NABL / Clinical Support Record | Claim ID: {doc_fields['claim_id']}",
        f"Subtype: {subtype.upper()} | Patient ID: {doc_fields['patient_id']}",
        font_reg,
        font_bold,
        layout_idx,
    )
    rows = [
        ("Claim ID", doc_fields["claim_id"]),
        ("Patient ID", doc_fields["patient_id"]),
        ("Patient Name", spec["patient"]["full_name"]),
        ("Doctor / Consultant", spec["admission"]["attending_doctor"]),
        ("Report / Rx Date", fmt_date(doc_fields["admission_date"], date_style)),
        ("ICD-10 / Indication", f"{', '.join(doc_fields['diagnosis_codes'])} ({', '.join(doc_fields['diagnosis_descriptions'])})"),
    ]
    y = _draw_kv_rows(c, rows, y, font_reg, font_bold, font_size=9.2, two_col=False)
    y -= 4 * mm
    extra_lines: list[str] = []
    if subtype == "prescription":
        c.setFont(font_bold, 10.2)
        c.drawString(margin, y, "Rx - Prescribed Medications & Regimen:")
        y -= 6 * mm
        c.setFont(font_reg, 9.2)
        for idx, med in enumerate(spec["clinical"]["medications"], start=1):
            line = f"{idx}. {med} -- Inpatient/discharge dosing per physician advice"
            c.drawString(margin + 2 * mm, y, line)
            extra_lines.append(line)
            y -= 6 * mm
    else:
        c.setFont(font_bold, 10.2)
        c.drawString(margin, y, "Diagnostic Investigation Results:")
        y -= 6 * mm
        c.setFillColor(colors.HexColor("#EDF2F7"))
        c.rect(margin, y - 2 * mm, w - 2 * margin, 6.2 * mm, fill=1, stroke=1)
        c.setFillColor(colors.black)
        c.setFont(font_bold, 8.6)
        c.drawString(margin + 2 * mm, y, "Test Name")
        c.drawString(margin + 74 * mm, y, "Observed Value")
        c.drawString(margin + 126 * mm, y, "Reference Range")
        y -= 6.2 * mm
        c.setFont(font_reg, 8.5)
        for test in spec["clinical"]["lab_tests"]:
            c.rect(margin, y - 2 * mm, w - 2 * margin, 6.2 * mm, fill=0, stroke=1)
            c.drawString(margin + 2 * mm, y, test["test_name"][:36])
            c.drawString(margin + 74 * mm, y, test["observed_value"][:28])
            c.drawString(margin + 126 * mm, y, test["reference_range"][:28])
            extra_lines.append(f"{test['test_name']} {test['observed_value']} {test['reference_range']}")
            y -= 6.2 * mm
    c.showPage()
    c.save()
    return buf.getvalue(), "\n".join([f"{k}: {v}" for k, v in rows] + extra_lines)


def render_policy_schedule_pdf(
    spec: dict[str, Any],
    doc_fields: dict[str, Any],
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
    curr_style: str,
    *,
    blank_limits: bool = False,
) -> tuple[bytes, str]:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    font_reg, font_bold = font_pair
    y = _draw_synthetic_header_footer(
        c,
        "SURAKSHA HEALTH INSURANCE POLICY SCHEDULE",
        "Certificate of Health Insurance & Benefit Limits (Synthetic Evaluation Policy)",
        f"Policy ID: {doc_fields['policy_id']} | Claim Ref: {doc_fields['claim_id']}",
        font_reg,
        font_bold,
        layout_idx,
    )
    pol = spec["policy"]
    si_str = "NOT DISCLOSED / PENDING SCHEDULE" if blank_limits else fmt_currency(doc_fields["sum_insured"], curr_style)
    rl_str = "NOT DISCLOSED" if blank_limits else f"{fmt_currency(doc_fields['room_rent_limit'], curr_style)} per day"
    cp_str = "TBD" if blank_limits else f"{doc_fields['co_payment_pct']:.0f}%"
    rows = [
        ("Policy Number", doc_fields["policy_id"]),
        ("Policy Status", doc_fields["policy_status"].upper()),
        ("Plan Name", pol["plan_name"]),
        ("Claim Reference", doc_fields["claim_id"]),
        ("Insured Patient ID", doc_fields["patient_id"]),
        ("Insured Name", spec["patient"]["full_name"]),
        ("Policy Start Date", fmt_date(doc_fields["policy_start_date"], date_style)),
        ("Policy End Date", fmt_date(doc_fields["policy_end_date"], date_style)),
        ("Sum Insured", si_str),
        ("Room Rent Limit", rl_str),
        ("Co-Payment Percentage", cp_str),
        ("Consumables Coverage", "Covered" if doc_fields["consumables_covered"] else "Excluded (IRDAI Non-Medical Items)"),
        ("Annual Deductible", fmt_currency(pol.get("deductible", 0.0), curr_style)),
    ]
    if not blank_limits and doc_fields.get("icu_limit_per_day") is not None:
        rows.append(("ICU Room Limit", f"{fmt_currency(doc_fields['icu_limit_per_day'], curr_style)} per day"))
    if not blank_limits and doc_fields.get("disease_sublimit") is not None:
        rows.append(("Disease Sub-Limit", fmt_currency(doc_fields["disease_sublimit"], curr_style)))
    rows.append(("Policy Exclusions", "; ".join(doc_fields["exclusions"])))
    y = _draw_kv_rows(c, rows, y, font_reg, font_bold, font_size=9.2, two_col=False)
    c.showPage()
    c.save()
    return buf.getvalue(), "\n".join(f"{k}: {v}" for k, v in rows)


def render_supplemental_extra_pdf(
    spec: dict[str, Any],
    extra_type: str,
    layout_idx: int,
    font_pair: tuple[str, str],
    date_style: str,
    curr_style: str,
) -> tuple[bytes, int, str]:
    """Render Section 5 supplemental artifacts (preauth, admission, room/ICU, pharmacy, settlement) inside extras/."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    font_reg, font_bold = font_pair
    cid = spec["claim_id"]
    hosp = spec["hospital"]["hospital_name"]
    pol = spec["policy"]
    fin = spec["financial_reconciliation"]
    adm = spec["admission"]

    titles = {
        "preauth_request": (f"{hosp.upper()} - CASHLESS PRE-AUTHORISATION REQUEST", "TPA Pre-Auth Intake Form"),
        "admission_note": (f"{hosp.upper()} - INPATIENT REGISTRATION & ADMISSION SHEET", "MRD Admission Particulars"),
        "room_icu_charges": (f"{hosp.upper()} - ROOM & ICU TARIFF SCHEDULE", "Detailed Ward & Critical Care Breakdown"),
        "settlement_statement": ("SURAKSHA TPA DEDUCTION & SETTLEMENT WORKSHEET", "Provisional Human Review Financial Worksheet"),
    }
    t_main, t_sub = titles.get(extra_type, (f"{hosp.upper()} - SUPPLEMENTAL RECORD", extra_type.upper()))
    y = _draw_synthetic_header_footer(
        c, t_main, t_sub, f"Supplemental Extra | Claim ID: {cid}", font_reg, font_bold, layout_idx
    )
    rows: list[tuple[str, str]] = [
        ("Claim ID", cid),
        ("Patient ID", spec["patient"]["patient_id"]),
        ("Patient Name", spec["patient"]["full_name"]),
        ("Policy ID", pol["policy_id"]),
        ("Hospital", f"{hosp} ({spec['hospital']['city']})"),
        ("Admission Date", fmt_date(adm["admission_date"], date_style)),
        ("Discharge Date", fmt_date(adm["discharge_date"], date_style)),
    ]
    if extra_type == "preauth_request":
        rows.extend([
            ("Admission Mode", adm.get("admission_type", "cashless")),
            ("Estimated Bill Total", fmt_currency(spec["billing"]["printed_bill_total"], curr_style)),
            ("Provisional Diagnosis", ", ".join(spec["clinical"]["diagnosis_codes"])),
        ])
    elif extra_type == "room_icu_charges":
        rows.extend([
            ("Ward Category", adm["ward_type"]),
            ("Stay Days", str(adm["stay_days"])),
            ("Daily Room Tariff", fmt_currency(spec["billing"]["room_rent_per_day"], curr_style)),
            ("Policy Daily Limit", fmt_currency(pol["room_rent_limit"], curr_style)),
            ("Room & Boarding Total", fmt_currency(spec["billing"]["room_rent_total"], curr_style)),
        ])
        if pol.get("icu_limit_per_day") is not None:
            rows.extend([
                ("ICU Room Limit", f"{fmt_currency(pol['icu_limit_per_day'], curr_style)} per day"),
                ("ICU Stay Days", f"{int(spec['billing'].get('icu_days') or 1)} Days"),
                ("ICU Charge Per Day", fmt_currency(spec["billing"].get("icu_charge_per_day") or pol["icu_limit_per_day"], curr_style)),
            ])
    elif extra_type == "settlement_statement":
        rows.extend([
            ("Gross Claimed Amount", fmt_currency(fin["gross_claimed_amount"], curr_style)),
            ("Room Excess Deduction", fmt_currency(fin["room_rent_excess_deduction"], curr_style)),
            ("Proportionate Deduction", fmt_currency(fin["proportionate_deduction"], curr_style)),
            ("Excluded Consumables", fmt_currency(fin["excluded_consumables_deduction"], curr_style)),
            ("Co-Payment Deduction", fmt_currency(fin["co_payment_deduction"], curr_style)),
            ("Expected Eligible Amount", fmt_currency(fin["expected_eligible_amount"], curr_style)),
            ("Net Calculated Payout", fmt_currency(fin["net_calculated_payout"], curr_style)),
            ("Workflow Authority Status", "PENDING_HUMAN_DECISION"),
        ])
    else:
        rows.extend([
            ("Attending Consultant", adm["attending_doctor"]),
            ("Procedure Planned", ", ".join(spec["clinical"]["procedure_codes"])),
        ])

    _draw_kv_rows(c, rows, y, font_reg, font_bold, font_size=9.2, two_col=False)
    c.showPage()
    c.save()
    raw = buf.getvalue()
    sha = hashlib.sha256(raw).hexdigest()
    return raw, 1, sha
