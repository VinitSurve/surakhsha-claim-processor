"""Shared image preprocessing utilities for local OCR backends (Tesseract and GLM-OCR)."""

from __future__ import annotations

import numpy as np
from PIL import Image, ImageOps


def deskew_grayscale_image(gray_img: Image.Image) -> tuple[Image.Image, float]:
    """Estimate small scan skew in [-3.0, +3.0] degrees via horizontal projection variance."""
    w, h = gray_img.size
    small = gray_img.resize((max(1, w // 3), max(1, h // 3)), Image.Resampling.BILINEAR)
    arr = np.array(small, dtype=np.float32)
    fg = (arr < 190).astype(np.float32)
    if fg.sum() < 50:
        return gray_img, 0.0

    best_angle = 0.0
    best_score = -1.0
    for angle in np.arange(-3.0, 3.01, 0.5):
        rot = Image.fromarray((fg * 255).astype(np.uint8)).rotate(
            float(angle), resample=Image.Resampling.BILINEAR, fillcolor=0
        )
        r_arr = np.array(rot, dtype=np.float32)
        score = float(np.var(r_arr.sum(axis=1)))
        if score > best_score:
            best_score = score
            best_angle = float(angle)

    if abs(best_angle) < 0.4:
        return gray_img, 0.0
    fixed = gray_img.rotate(best_angle, resample=Image.Resampling.BICUBIC, fillcolor=252)
    return fixed, best_angle


def preprocess_page_for_ocr(rgb_image: Image.Image) -> tuple[Image.Image, float]:
    """Normalize contrast and deskew a rendered document page."""
    gray = ImageOps.autocontrast(rgb_image.convert("L"), cutoff=1)
    deskewed, angle = deskew_grayscale_image(gray)
    return deskewed, angle
