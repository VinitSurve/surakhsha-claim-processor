"""Document Extraction Executor supporting real PDF/OCR ingestion and simulated inputs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from suraksha_claim_processor.ingestion import ingest_claim_package


class DocumentExtractionExecutor:
    """Document extraction executor for Suraksha cashless claims.

    Supports both:
      1. Real document-package ingestion from PDF files via PyMuPDF,
         pdfplumber, and local Tesseract OCR (`documents_dir` / `file_paths`).
      2. Pre-extracted dictionary validation (`extracted_fields`) for
         backward-compatible deterministic unit testing.
    """

    REQUIRED_FIELDS = {
        "hospital_name",
        "stay_days",
        "room_rent_per_day",
        "doctor_nursing",
        "medicines",
        "consumables",
        "diagnosis_codes",
        "procedure_codes",
    }

    MONETARY_FIELDS = {
        "room_rent_per_day",
        "doctor_nursing",
        "medicines",
        "consumables",
    }

    def execute(
        self,
        claim_id: str,
        extracted_fields: dict[str, Any] | None = None,
        *,
        documents_dir: str | Path | None = None,
        file_paths: list[str | Path] | None = None,
        ocr_backend: str = "tesseract",
        glm_ocr_adapter: Any | None = None,
        unload_glm_after_ocr: bool = False,
        ingestion_report: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Extract and validate structured claim data from PDFs or pre-extracted fields."""
        if not isinstance(claim_id, str) or not claim_id.strip():
            return {
                "status": "failed",
                "executor": "document_extraction",
                "error": "Claim ID cannot be empty",
            }

        if ingestion_report is not None:
            missing_docs = ingestion_report["missing_documents"]
            if missing_docs:
                return {
                    "status": "failed",
                    "executor": "document_extraction",
                    "claim_id": claim_id,
                    "failure_reason": "missing_documents",
                    "error": f"Mandatory claim documents missing: {', '.join(missing_docs)}",
                    "missing_documents": missing_docs,
                    "data": ingestion_report["merged_data"],
                    "ingestion": ingestion_report,
                }
            extracted_fields = ingestion_report["merged_data"]
        elif documents_dir is not None or file_paths is not None:
            ingestion_report = ingest_claim_package(
                claim_id=claim_id,
                documents_dir=documents_dir,
                file_paths=file_paths,
                ocr_backend=ocr_backend,
                glm_ocr_adapter=glm_ocr_adapter,
                unload_glm_after_ocr=unload_glm_after_ocr,
            )
            missing_docs = ingestion_report["missing_documents"]
            if missing_docs:
                return {
                    "status": "failed",
                    "executor": "document_extraction",
                    "claim_id": claim_id,
                    "failure_reason": "missing_documents",
                    "error": f"Mandatory claim documents missing: {', '.join(missing_docs)}",
                    "missing_documents": missing_docs,
                    "data": ingestion_report["merged_data"],
                    "ingestion": ingestion_report,
                }
            extracted_fields = ingestion_report["merged_data"]

        if not isinstance(extracted_fields, dict):
            return {
                "status": "failed",
                "executor": "document_extraction",
                "error": "Extracted fields must be a dictionary",
            }

        missing_fields = {
            f
            for f in self.REQUIRED_FIELDS
            if f not in extracted_fields or extracted_fields[f] is None
        }
        if missing_fields:
            res: dict[str, Any] = {
                "status": "failed",
                "executor": "document_extraction",
                "claim_id": claim_id,
                "failure_reason": "unreadable_or_missing_fields",
                "error": "Required claim fields are missing",
                "missing_fields": sorted(missing_fields),
            }
            if ingestion_report is not None:
                res["data"] = dict(extracted_fields)
                res["ingestion"] = ingestion_report
            return res

        stay_days = extracted_fields["stay_days"]
        if (
            isinstance(stay_days, bool)
            or not isinstance(stay_days, int)
            or stay_days <= 0
        ):
            return {
                "status": "failed",
                "executor": "document_extraction",
                "claim_id": claim_id,
                "failure_reason": "invalid_field_value",
                "error": "Stay days must be a positive integer",
                **({"ingestion": ingestion_report} if ingestion_report else {}),
            }

        for field in self.MONETARY_FIELDS:
            value = extracted_fields[field]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or value < 0
            ):
                return {
                    "status": "failed",
                    "executor": "document_extraction",
                    "claim_id": claim_id,
                    "failure_reason": "invalid_field_value",
                    "error": f"Invalid monetary value: {field}",
                    **({"ingestion": ingestion_report} if ingestion_report else {}),
                }

        for field in ("diagnosis_codes", "procedure_codes"):
            value = extracted_fields[field]
            if (
                not isinstance(value, list)
                or not all(isinstance(code, str) and code.strip() for code in value)
            ):
                return {
                    "status": "failed",
                    "executor": "document_extraction",
                    "claim_id": claim_id,
                    "failure_reason": "invalid_field_value",
                    "error": f"{field} must be a list of non-empty strings",
                    **({"ingestion": ingestion_report} if ingestion_report else {}),
                }

        hospital_name = extracted_fields["hospital_name"]
        if not isinstance(hospital_name, str) or not hospital_name.strip():
            return {
                "status": "failed",
                "executor": "document_extraction",
                "claim_id": claim_id,
                "failure_reason": "invalid_field_value",
                "error": "Hospital name cannot be empty",
                **({"ingestion": ingestion_report} if ingestion_report else {}),
            }

        result: dict[str, Any] = {
            "status": "success",
            "executor": "document_extraction",
            "claim_id": claim_id,
            "data": dict(extracted_fields),
        }
        if ingestion_report is not None:
            result["ingestion"] = ingestion_report
        return result
