# Phase 1 — Repository & Environment Audit Report

## 1. Environment & Model Verification
- **Hardware / OS:** Apple M5 (10 CPU cores), 16 GB RAM (`17,179,869,184` bytes), macOS `27.2.1` (`26B131`).
- **Python Environment:** `uv` workspace with Python `>=3.13` (`pyproject.toml` + `uv.lock`; dependencies: `jsonschema>=4.26.0`, `pdfplumber>=0.11.11`, `pillow>=13.0.0`, `pymupdf>=2.2`, `pytesseract>=0.3.13`, `reportlab>=5.1.3`). No HTTP/LLM SDK is currently installed (`urllib.request` in Python stdlib is available with zero extra dependencies).
- **Ollama Runtime:** `ollama version 0.40.19`, reachable at `http://localhost:11434/api/tags`.
- **Target Model:** `qwen3:8b` (`8.2B` parameters, `Q4_K_M`, size `5,225,388,164` bytes, digest `500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`, context length `40,960`, capabilities: `completion`, `tools`, `thinking` with `default: true`).
- **Git Status:** Uncommitted local files only (`??` untracked working tree; nothing committed or pushed).

## 2. Existing Implementation Audit
- **What is implemented:**
  - `models.py`: `ExecutorName`, `PlanTask`, and DAG-validated `ExecutionPlan`.
  - `planner.py`: Deterministic rule-based `Planner.create_plan(claim_id)` producing a fixed 5-task DAG (`TASK-001`..`TASK-005`).
  - `ingestion.py` & `document_executor.py`: Local PDF digital text (`PyMuPDF` + `pdfplumber`) and scanned OCR (`pytesseract`/Tesseract 5.5.4) extraction, classification, field normalization, and cross-document consistency checking.
  - `financials.py`: Deterministic INR payout calculation (`calculate_payout`) and clinical catalog.
  - `human_review.py`: `PENDING_HUMAN_DECISION` state, 8 `IssueCategory` values, `RecommendedAction`, `HumanDecision`, officer allowlist, and append-only `HumanDecisionAuditLog`.
  - `executors.py` & `runner.py`: Deterministic executors (`PolicyCheckExecutor`, `MedicalCodeCheckExecutor`, `FraudScoreExecutor`, `PayoutCalculatorExecutor`) and topological `ClaimPipelineRunner`.
  - Existing tests: **32/32 tests passing** (`test_models.py`, `test_planner.py`, `test_pipeline_and_dataset.py`).
- **Dataset & Manifests:**
  - `data/manifests/dataset_summary.json`, `claims.csv`, `documents.csv`: **250 primary claims / 1,250 PDF documents** (`train`: 175/875, `validation`: 37/185, `test`: 38/190) + preserved case study `C-7781` (5 PDFs, ₹63,000.00 expected payout).
- **What is missing (to be implemented for Qwen3:8B evaluation):**
  - No Ollama HTTP client, structured JSON schema validation wrapper, retry/timeout handling, or token/latency telemetry logging (`model_call_log.jsonl`).
  - No LLM-backed `Planner`, `DocumentExtraction`, `PolicyCheck`, `MedicalCodeCheck`, or `FraudAssessment` agents (currently 100% deterministic rules/regexes).
  - No multi-step orchestration with **bounded replanning** loop and separate retry vs reasoning-replan accounting.
  - No comparative benchmark modes (`deterministic baseline` vs `Qwen Planner + deterministic executors` vs `Qwen Planner + Qwen language agents + deterministic payout`).
  - No reliability/safety test suite for prompt injection, hallucinated clauses, Ollama downtime, malformed JSON, empty responses, or timeouts.
