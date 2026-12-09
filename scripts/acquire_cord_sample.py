#!/usr/bin/env python3
"""Download a permitted 50-sample subset of CORD v2 (CC BY 4.0) for OCR benchmarking.

Source: https://github.com/clovaai/cord / https://huggingface.co/datasets/naver-clova-ix/cord-v2
License: Creative Commons Attribution 4.0 International (CC BY 4.0)

These retail receipt samples are strictly supplementary OCR evaluation inputs
and are kept completely separate from Suraksha health insurance ground truth.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CORD_DIR = REPO_ROOT / "data" / "raw" / "permitted_public_datasets" / "cord_v2_sample"


def fetch_cord_v2_subset(split: str = "test", count: int = 50) -> dict:
    CORD_DIR.mkdir(parents=True, exist_ok=True)
    img_dir = CORD_DIR / "images"
    ann_dir = CORD_DIR / "annotations"
    img_dir.mkdir(exist_ok=True)
    ann_dir.mkdir(exist_ok=True)

    api_url = (
        f"https://datasets-server.huggingface.co/rows"
        f"?dataset=naver-clova-ix/cord-v2&config=default&split={split}&offset=0&length={count}"
    )
    req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    rows = payload.get("rows", [])
    records = []
    for idx, entry in enumerate(rows):
        row = entry["row"]
        img_info = row["image"]
        img_url = img_info["src"]
        gt_raw = json.loads(row["ground_truth"])

        img_name = f"cord_{split}_{idx:04d}.jpg"
        ann_name = f"cord_{split}_{idx:04d}.json"

        img_req = urllib.request.Request(img_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(img_req, timeout=30) as r_img:
            (img_dir / img_name).write_bytes(r_img.read())

        (ann_dir / ann_name).write_text(
            json.dumps(gt_raw, indent=2), encoding="utf-8"
        )

        # Build plain reference transcript from valid_line words if present
        lines = []
        for vl in gt_raw.get("valid_line", []):
            words = [w.get("text", "") for w in vl.get("words", []) if w.get("text")]
            if words:
                lines.append(" ".join(words))
        records.append(
            {
                "sample_id": f"cord_{split}_{idx:04d}",
                "image_path": f"images/{img_name}",
                "annotation_path": f"annotations/{ann_name}",
                "width": img_info.get("width"),
                "height": img_info.get("height"),
                "line_count": len(lines),
                "reference_text": "\n".join(lines),
            }
        )

    manifest = {
        "dataset": "naver-clova-ix/cord-v2",
        "source_url": "https://github.com/clovaai/cord",
        "license": "CC-BY-4.0",
        "citation": "Park et al., CORD: A Consolidated Receipt Dataset for Post-OCR Parsing, NeurIPS Workshop 2019",
        "split": split,
        "sample_count": len(records),
        "note": "Supplementary OCR benchmark only; never merged into medical insurance ground truth.",
        "samples": records,
    }
    (CORD_DIR / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    (CORD_DIR / "ATTRIBUTION.md").write_text(
        "# CORD v2 Sample Attribution\n\n"
        "- **Source:** https://github.com/clovaai/cord (`naver-clova-ix/cord-v2`)\n"
        "- **License:** Creative Commons Attribution 4.0 International (CC BY 4.0)\n"
        "- **Citation:** Park, Seunghyun et al., *CORD: A Consolidated Receipt Dataset for Post-OCR Parsing*, Document Intelligence Workshop at NeurIPS, 2019.\n"
        "- **Scope:** 50 supplementary test receipt samples used strictly to benchmark raw Tesseract OCR performance on real photographed receipts. Kept completely separate from Suraksha health insurance annotations.\n",
        encoding="utf-8",
    )
    return {"sample_count": len(records), "dir": str(CORD_DIR)}


if __name__ == "__main__":
    res = fetch_cord_v2_subset(split="test", count=50)
    print(json.dumps(res, indent=2))
