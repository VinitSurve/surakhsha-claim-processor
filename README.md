# Suraksha Health Insurance — Cashless Claim Processing Agent

Planner–Executor agentic system and reproducible 1,250-document synthetic dataset for Indian cashless health insurance claim adjudication with mandatory human-in-the-loop officer authorization.

## Project Structure

- `src/suraksha_claim_processor/`
  - `models.py`: `ExecutorName`, `PlanTask`, and DAG-validated `ExecutionPlan`.
  - `planner.py`: Deterministic baseline `Planner` generating the 5-task execution DAG.
  - `ingestion.py`: Local no-paid-API PDF/OCR pipeline (`PyMuPDF` digital text + `pdfplumber` table extraction + `pytesseract` / Tesseract 5.5.4 OCR with deskewing, autocontrast, word-level confidence tracking, classification, INR/date normalization, and cross-document consistency checking).
  - `document_executor.py`: `DocumentExtractionExecutor` supporting both real PDF directories and legacy simulated dictionary inputs.
  - `financials.py`: Deterministic IRDAI-aligned INR payout engine and Synthea-seeded Indian clinical/ICD-10 catalog.
  - `human_review.py`: Human-in-the-loop states (`PENDING_HUMAN_DECISION`), distinct `IssueCategory` flags, `RecommendedAction`, `HumanDecision` records, authorized-officer enforcement, and append-only `HumanDecisionAuditLog`.
  - `executors.py`: `PolicyCheckExecutor`, `MedicalCodeCheckExecutor`, `FraudScoreExecutor`, and `PayoutCalculatorExecutor`.
  - `runner.py`: `ClaimPipelineRunner` executing the `Planner` DAG topologically end-to-end and persisting authorized human officer decisions.
- `scripts/`
  - `build_dataset.py`: Generates 250 scenario-balanced claim packages (1,250 PDFs across train/validation/test) + preserved case study `C-7781` + annotations and manifests using decoupled ground-truth math.
  - `acquire_cord_sample.py`: Downloads 50 CC-BY-4.0 CORD v2 receipt samples for supplementary OCR benchmarking.
  - `validate_dataset.py`: Validates file integrity, PDF headers, JSON schemas, split leakage, scenario coverage, source attribution, and independent mathematical financial reconciliation.
  - `evaluate_pipeline.py`: Benchmarks OCR CER/WER, document classification, field extraction, missing-doc detection, consistency checks, policy validation, provisional payout accuracy, fraud-risk behavior, and escalation recommendations.
  - `generate_dataset_report.py`: Builds `data/README.md` from verified manifests.
  - `process_claim.py`: CLI to inspect automated extraction, provisional payout, and human-review evidence for a single claim package.
- `data/`
  - `sources/SOURCES_AND_LICENSES.md`: Complete dataset provenance and license compliance register.
  - `schemas/`: Draft 2020-12 JSON schemas (`claim.schema.json`, `document.schema.json`).
  - `case_studies/C-7781/`: Preserved case-study specification (`C-7781`, ₹63,000.00 expected payout) and documents.
  - `manifests/`: `claims.csv`, `documents.csv`, `dataset_summary.json`, `validation_report.json`, `evaluation_report.json`.

## Human Approval Workflow

The automated system **never independently approves or rejects an insurance claim**.

### 1. Automated Assessment Stage (`PENDING_HUMAN_DECISION`)
When `ClaimPipelineRunner.process_claim_directory(...)` runs the 5-task Planner–Executor DAG:
- `workflow_status` and `final_outcome` are always **`PENDING_HUMAN_DECISION`** (`final_decision = None`, `approved_payout = None`).
- Even when policy validation fails, policy coverage is expired, policy details are missing, medical codes fail validation, bill discrepancies exist, or fraud risk is flagged as `high`, the pipeline **never** emits `REJECTED` or `APPROVED` automatically and **never** marks fraud as established (`confirmed_fraud: False`).
- The automated system surfaces distinct diagnostic categories (`IssueCategory`):
  - `policy_validation_failed`
  - `missing_policy_information`
  - `policy_expired`
  - `medical_validation_failed`
  - `fraud_risk_flagged`
  - `bill_discrepancy`
  - `human_decision_pending`
  - `missing_documents`
- Alongside these flags, it provides a **provisional payout** (`provisional_payout`), itemized **deduction explanations** (`deduction_explanations`), **validation failures** (`validation_failures`), a non-binding **`recommended_action`** (`RECOMMEND_APPROVAL`, `RECOMMEND_APPROVAL_WITH_DEDUCTIONS`, `RECOMMEND_ESCALATION`, `RECOMMEND_REJECTION`, `RECOMMEND_REQUEST_DOCUMENTS`), and **`supporting_evidence`**.

### 2. Authorized Human Claims Officer Decision (`HumanDecision`)
Only an officer registered in `HumanDecisionAuditLog.authorized_officers` (default roster: `OFFICER-101`, `OFFICER-102`, `OFFICER-SENIOR-01`, `CLAIMS-HEAD-01`; customizable per deployment) can issue one of the four authoritative decisions (`HumanDecisionType`):
- `APPROVED` — Approve claim
- `REJECTED` — Reject claim (only an authorized human officer can issue a final rejection)
- `APPROVED_WITH_DEDUCTIONS` — Approve payout with deductions
- `ADDITIONAL_DOCUMENTS_REQUESTED` — Request additional supporting documents

Unauthorized actors (including automated system identifiers such as `AUTO`, `SYSTEM`, `BOT`, `LLM`, `AI`) raise `PermissionError`.

### 3. Append-Only Audit Trail (`HumanDecisionAuditLog`)
Every `HumanDecision` records:
`claim_id`, `officer_id`, `decision`, `decision_reason`, `timestamp`, `previous_workflow_status`, `supporting_evidence`, and `approved_payout`.
Records are appended chronologically in memory and optionally to an append-only `.jsonl` file (`audit_log_path`). Previous decisions are never overwritten; subsequent adjudications (for example, requesting additional documents and later approving or rejecting) preserve the full decision chain.

```python
from suraksha_claim_processor.human_review import HumanDecisionType
from suraksha_claim_processor.runner import ClaimPipelineRunner

runner = ClaimPipelineRunner(
    authorized_officers={"OFFICER-101"},
    audit_log_path="data/manifests/human_decisions_audit.jsonl",
)
assessment = runner.process_claim_directory(
    "C-7781",
    "data/case_studies/C-7781/documents",
)
# assessment["workflow_status"] == "PENDING_HUMAN_DECISION"
# assessment["provisional_payout"] == 63000.0

final_state = runner.record_human_decision(
    assessment,
    officer_id="OFFICER-101",
    decision=HumanDecisionType.APPROVE_WITH_DEDUCTIONS,
    decision_reason="Verified room-rent proportionate deduction and 10% co-pay per policy.",
)
# final_state["final_decision"] == "APPROVED_WITH_DEDUCTIONS"
# final_state["approved_payout"] == 63000.0
```

## Setup & Reproducible Commands

Requires Python >= 3.13, `uv`, and local `tesseract` OCR (`eng` language data).

```bash
# 1. Install dependencies
uv sync

# 2. Generate primary dataset (250 claims / 1,250 PDFs) + C-7781
uv run python scripts/build_dataset.py

# 3. (Optional) Acquire 50 CC-BY-4.0 CORD v2 supplementary OCR samples
uv run python scripts/acquire_cord_sample.py

# 4. Validate dataset integrity, schemas, splits, and independent financial reconciliation
uv run python scripts/validate_dataset.py

# 5. Evaluate ingestion & Planner-Executor recommendations on validation & test splits
uv run python scripts/evaluate_pipeline.py --splits validation test

# 6. Regenerate human-readable dataset report
uv run python scripts/generate_dataset_report.py

# 7. Run unit and integration test suite
uv run python -m unittest discover -s tests -v

# 8. Inspect automated human-review assessment for a claim package
uv run python scripts/process_claim.py --claim-id C-7781
uv run python scripts/process_claim.py --claim-id CLM-0213
```
