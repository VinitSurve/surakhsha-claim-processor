"""Configurable local Ollama GLM-OCR adapter (`glm-ocr:latest`) for scanned PDFs and images.

This module uses GLM-OCR strictly for optical character recognition (text recognition),
preserving page-level provenance, original documents, and structured telemetry while leaving
Tesseract available as baseline and optional fallback.
"""

from __future__ import annotations

import base64
import copy
import datetime as dt
import io
import json
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image

from suraksha_claim_processor.llm_client import (
    OllamaCallError,
    TransportFn,
    _default_http_transport,
)
from suraksha_claim_processor.ocr_utils import preprocess_page_for_ocr

SUPPORTED_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}


@dataclass(frozen=True)
class GlmOcrConfig:
    """Runtime configuration for local Ollama `glm-ocr:latest` inference."""

    base_url: str = "http://localhost:11434"
    model: str = "glm-ocr:latest"
    prompt: str = (
        "Text Recognition: extract all columns, tables, forms, headers, and footers completely."
    )
    dpi: int = 150
    image_format: str = "png"
    preprocess_scan: bool = True
    num_ctx: int = 8192
    num_predict: int = 2048
    temperature: float = 0.0
    keep_alive: str | int = "5m"
    timeout_seconds: float = 90.0
    max_technical_retries: int = 1

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def unload_ollama_model(
    model: str,
    *,
    base_url: str = "http://localhost:11434",
    transport: TransportFn | None = None,
    timeout_seconds: float = 15.0,
) -> dict[str, Any]:
    """Ask Ollama to unload a model immediately (`keep_alive: 0`) to free unified memory."""
    url = f"{base_url.rstrip('/')}/api/chat"
    payload = {"model": model, "keep_alive": 0, "messages": []}
    fn = transport or _default_http_transport
    try:
        fn(url, payload, timeout_seconds)
        return {"ok": True, "model": model}
    except Exception as exc:
        return {"ok": False, "model": model, "error": str(exc)}


class GlmOcrAdapter:
    """Page-by-page vision OCR adapter for local Ollama `glm-ocr:latest`."""

    def __init__(
        self,
        config: GlmOcrConfig | None = None,
        *,
        log_path: str | Path | None = None,
        transport: TransportFn | None = None,
    ) -> None:
        self.config = config or GlmOcrConfig()
        self._log_path = Path(log_path) if log_path is not None else None
        self._transport = transport or _default_http_transport
        self._call_logs: list[dict[str, Any]] = []

    def check_availability(self) -> dict[str, Any]:
        """Check whether Ollama is reachable and `glm-ocr:latest` is installed."""
        url = f"{self.config.base_url.rstrip('/')}/api/tags"
        try:
            with urllib.request.urlopen(url, timeout=5.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            return {"reachable": False, "model_present": False, "error": str(exc)}

        models = data.get("models", [])
        names = [m.get("name") for m in models]
        matched = next((m for m in models if m.get("name") == self.config.model), None)
        return {
            "reachable": True,
            "model_present": matched is not None,
            "available_models": names,
            "model_details": matched,
        }

    def unload_model(self) -> dict[str, Any]:
        """Unload `glm-ocr:latest` from Ollama memory."""
        return unload_ollama_model(
            self.config.model,
            base_url=self.config.base_url,
            transport=self._transport,
        )

    def _append_log(self, entry: dict[str, Any]) -> None:
        self._call_logs.append(copy.deepcopy(entry))
        if self._log_path is not None:
            self._log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")

    def get_call_logs(self) -> list[dict[str, Any]]:
        return copy.deepcopy(self._call_logs)

    def _encode_pil_image(self, image: Image.Image) -> str:
        fmt = "PNG" if self.config.image_format.lower() == "png" else "JPEG"
        rgb = image.convert("RGB")
        buf = io.BytesIO()
        rgb.save(buf, format=fmt)
        return base64.b64encode(buf.getvalue()).decode("ascii")

    def extract_page_image(
        self,
        image: Image.Image,
        *,
        page_number: int = 1,
        filename: str = "page.png",
        deskew_angle_deg: float = 0.0,
        dpi: int | None = None,
    ) -> dict[str, Any]:
        """Run GLM-OCR on a single rendered page image with retries and provenance."""
        url = f"{self.config.base_url.rstrip('/')}/api/chat"
        b64 = self._encode_pil_image(image)
        eff_dpi = dpi if dpi is not None else self.config.dpi

        max_attempts = 1 + max(0, int(self.config.max_technical_retries))
        total_latency_ms = 0.0
        retries_used = 0
        attempts_used = 0
        last_err_type = "unknown_error"
        last_err_msg = "Unknown GLM-OCR failure"

        for attempt in range(1, max_attempts + 1):
            attempts_used = attempt
            is_retry = attempt > 1
            if is_retry:
                retries_used += 1

            payload: dict[str, Any] = {
                "model": self.config.model,
                "stream": False,
                "keep_alive": self.config.keep_alive,
                "options": {
                    "temperature": self.config.temperature,
                    "num_ctx": self.config.num_ctx,
                    "num_predict": self.config.num_predict,
                },
                "messages": [
                    {
                        "role": "user",
                        "content": self.config.prompt,
                        "images": [b64],
                    }
                ],
            }

            t0 = time.perf_counter()
            prompt_tokens: int | None = None
            eval_tokens: int | None = None
            done_reason: str | None = None
            err_type: str | None = None
            err_msg: str | None = None
            extracted_text = ""

            try:
                raw_resp = self._transport(url, payload, self.config.timeout_seconds)
                if not isinstance(raw_resp, dict):
                    raise OllamaCallError(
                        "malformed_response",
                        f"GLM-OCR response must be a JSON object, got {type(raw_resp).__name__}",
                    )
                prompt_tokens = raw_resp.get("prompt_eval_count")
                eval_tokens = raw_resp.get("eval_count")
                done_reason = raw_resp.get("done_reason")
                msg = raw_resp.get("message")
                if not isinstance(msg, dict) or not isinstance(msg.get("content"), str):
                    raise OllamaCallError(
                        "malformed_response",
                        "GLM-OCR response missing message.content string",
                    )
                extracted_text = msg["content"].strip()
                if not extracted_text:
                    raise OllamaCallError("empty_response", "GLM-OCR returned empty text")
            except OllamaCallError as exc:
                err_type = exc.error_type
                err_msg = exc.message
            except Exception as exc:
                err_type = "unexpected_error"
                err_msg = str(exc)

            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            total_latency_ms = round(total_latency_ms + elapsed_ms, 2)

            self._append_log(
                {
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "filename": filename,
                    "page_number": page_number,
                    "model": self.config.model,
                    "attempt": attempt,
                    "is_technical_retry": is_retry,
                    "latency_ms": elapsed_ms,
                    "prompt_eval_count": prompt_tokens,
                    "eval_count": eval_tokens,
                    "done_reason": done_reason,
                    "ok": err_type is None,
                    "error_type": err_type,
                    "error_message": err_msg,
                }
            )

            if err_type is None:
                return {
                    "ok": True,
                    "filename": filename,
                    "page_number": page_number,
                    "width": image.width,
                    "height": image.height,
                    "dpi": eff_dpi,
                    "deskew_angle_deg": deskew_angle_deg,
                    "latency_ms": total_latency_ms,
                    "prompt_eval_count": prompt_tokens,
                    "eval_count": eval_tokens,
                    "done_reason": done_reason,
                    "attempts": attempt,
                    "technical_retries": retries_used,
                    "text": extracted_text,
                    "ocr_confidence": None,
                    "confidence_available": False,
                    "error_type": None,
                    "error_message": None,
                }

            last_err_type = err_type
            last_err_msg = err_msg or "GLM-OCR failed"
            if last_err_type in ("ollama_unavailable", "model_unavailable"):
                break

        return {
            "ok": False,
            "filename": filename,
            "page_number": page_number,
            "width": image.width,
            "height": image.height,
            "dpi": eff_dpi,
            "deskew_angle_deg": deskew_angle_deg,
            "latency_ms": total_latency_ms,
            "prompt_eval_count": None,
            "eval_count": None,
            "done_reason": None,
            "attempts": attempts_used,
            "technical_retries": retries_used,
            "text": "",
            "ocr_confidence": None,
            "confidence_available": False,
            "error_type": last_err_type,
            "error_message": last_err_msg,
        }

    def extract_pdf(self, pdf_path: str | Path, *, unload_after: bool = False) -> dict[str, Any]:
        """Process a scanned PDF page by page without modifying the source document."""
        path = Path(pdf_path)
        if not path.exists():
            return {
                "ok": False,
                "filename": path.name,
                "path": str(path),
                "page_count": 0,
                "pages": [],
                "text": "",
                "lines": [],
                "ocr_confidence": None,
                "confidence_available": False,
                "error_type": "file_not_found",
                "error_message": f"File not found: {path}",
                "latency_ms": 0.0,
            }
        if path.suffix.lower() != ".pdf":
            return {
                "ok": False,
                "filename": path.name,
                "path": str(path),
                "page_count": 0,
                "pages": [],
                "text": "",
                "lines": [],
                "ocr_confidence": None,
                "confidence_available": False,
                "error_type": "unsupported_input",
                "error_message": f"Expected .pdf file, got '{path.suffix}'",
                "latency_ms": 0.0,
            }

        try:
            doc = pymupdf.open(path)
        except Exception as exc:
            return {
                "ok": False,
                "filename": path.name,
                "path": str(path),
                "page_count": 0,
                "pages": [],
                "text": "",
                "lines": [],
                "ocr_confidence": None,
                "confidence_available": False,
                "error_type": "invalid_pdf",
                "error_message": f"Failed to open PDF: {exc}",
                "latency_ms": 0.0,
            }

        pages: list[dict[str, Any]] = []
        try:
            if len(doc) == 0:
                return {
                    "ok": False,
                    "filename": path.name,
                    "path": str(path),
                    "page_count": 0,
                    "pages": [],
                    "text": "",
                    "lines": [],
                    "ocr_confidence": None,
                    "confidence_available": False,
                    "error_type": "empty_pdf",
                    "error_message": "PDF contains zero pages",
                    "latency_ms": 0.0,
                }
            for idx, page in enumerate(doc, 1):
                pix = page.get_pixmap(dpi=self.config.dpi, alpha=False)
                img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                angle = 0.0
                if self.config.preprocess_scan:
                    gray_or_clean, angle = preprocess_page_for_ocr(img)
                    proc_img = gray_or_clean.convert("RGB")
                else:
                    proc_img = img
                page_res = self.extract_page_image(
                    proc_img,
                    page_number=idx,
                    filename=path.name,
                    deskew_angle_deg=round(angle, 2),
                    dpi=self.config.dpi,
                )
                pages.append(page_res)
        finally:
            doc.close()

        if unload_after:
            self.unload_model()

        all_ok = bool(pages) and all(p["ok"] for p in pages)
        first_err = next((p for p in pages if not p["ok"]), None)
        lines: list[dict[str, Any]] = []
        for p in pages:
            for ln in p["text"].splitlines():
                if ln.strip():
                    lines.append(
                        {
                            "text": ln.strip(),
                            "confidence": None,
                            "page_number": p["page_number"],
                        }
                    )

        pt_sum = sum(p["prompt_eval_count"] for p in pages if isinstance(p.get("prompt_eval_count"), int))
        et_sum = sum(p["eval_count"] for p in pages if isinstance(p.get("eval_count"), int))
        lat_sum = round(sum(float(p["latency_ms"]) for p in pages), 2)

        return {
            "ok": all_ok,
            "filename": path.name,
            "path": str(path),
            "model": self.config.model,
            "page_count": len(pages),
            "pages": pages,
            "text": "\n".join(p["text"] for p in pages if p["text"]),
            "lines": lines,
            "ocr_confidence": None,
            "confidence_available": False,
            "deskew_angle_deg": pages[0]["deskew_angle_deg"] if pages else 0.0,
            "latency_ms": lat_sum,
            "prompt_eval_count": pt_sum if any(isinstance(p.get("prompt_eval_count"), int) for p in pages) else None,
            "eval_count": et_sum if any(isinstance(p.get("eval_count"), int) for p in pages) else None,
            "technical_retries": sum(int(p.get("technical_retries", 0)) for p in pages),
            "error_type": first_err["error_type"] if first_err else None,
            "error_message": first_err["error_message"] if first_err else None,
        }

    def extract_image_file(self, image_path: str | Path, *, unload_after: bool = False) -> dict[str, Any]:
        """Run GLM-OCR on a single standalone image file (PNG/JPEG/etc.)."""
        path = Path(image_path)
        if not path.exists():
            return {"ok": False, "filename": path.name, "error_type": "file_not_found", "error_message": f"File not found: {path}", "text": ""}
        if path.suffix.lower() not in SUPPORTED_IMAGE_SUFFIXES:
            return {"ok": False, "filename": path.name, "error_type": "unsupported_input", "error_message": f"Unsupported image suffix: {path.suffix}", "text": ""}
        try:
            with Image.open(path) as im:
                rgb = im.convert("RGB")
        except Exception as exc:
            return {"ok": False, "filename": path.name, "error_type": "invalid_image", "error_message": f"Failed to open image: {exc}", "text": ""}

        angle = 0.0
        if self.config.preprocess_scan:
            gray, angle = preprocess_page_for_ocr(rgb)
            proc = gray.convert("RGB")
        else:
            proc = rgb
        res = self.extract_page_image(proc, page_number=1, filename=path.name, deskew_angle_deg=round(angle, 2))
        if unload_after:
            self.unload_model()
        return res
