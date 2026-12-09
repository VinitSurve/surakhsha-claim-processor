"""Lightweight local web UI and JSON API demonstrator for Suraksha Health Insurance.

Uses Python standard library HTTP tooling only (zero paid services or external JS
frameworks). Enforces strict path traversal checks, upload limits, fail-closed
local-only privacy defaults, and human claims-officer decision authority.
"""

from __future__ import annotations

import base64
import copy
import html
import json
import os
import re
import tempfile
import threading
import uuid
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from suraksha_claim_processor.cost_analysis import (
    AssignmentWorkloadAssumption,
    compute_assignment_cost_comparison,
    summarize_measured_phase3_tokens,
)
from suraksha_claim_processor.human_review import (
    DEFAULT_AUTHORIZED_OFFICERS,
    HumanDecisionType,
)
from suraksha_claim_processor.ingestion import SUPPORTED_OCR_BACKENDS
from suraksha_claim_processor.llm.fallback import MAC_MAX_OLLAMA_TOTAL_RSS_GB
from suraksha_claim_processor.runner import ClaimPipelineRunner

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_CLAIM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,48}$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
_ALLOWED_UPLOAD_EXTS = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".txt"})
_MAX_UPLOAD_FILES = 10
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB total limit
_MAX_BODY_BYTES = 16 * 1024 * 1024  # 16 MB JSON body limit (covers base64 inflation)


class DemoInputError(ValueError):
    """Explicit validation failure surfaced cleanly without internal leakage."""


def validate_claim_id(claim_id: str) -> str:
    """Validate synthetic claim identifier strictly against traversal/injection characters."""
    if not isinstance(claim_id, str):
        raise DemoInputError("claim_id must be a string")
    cleaned = claim_id.strip()
    if not _CLAIM_ID_RE.match(cleaned) or ".." in cleaned:
        raise DemoInputError(
            "Invalid claim_id format; use alphanumeric, hyphen, or underscore characters only."
        )
    return cleaned


def sanitize_upload_filename(filename: str) -> str:
    """Validate upload filenames strictly, rejecting path separators, traversal, and disallowed types."""
    if not isinstance(filename, str) or "\x00" in filename:
        raise DemoInputError("Invalid upload filename")
    cleaned = filename.strip()
    if "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise DemoInputError(f"Unsafe path characters rejected in filename: {filename!r}")
    if not cleaned or cleaned in (".", ".."):
        raise DemoInputError(f"Unsafe filename rejected: {filename!r}")
    if not _SAFE_FILENAME_RE.match(cleaned):
        raise DemoInputError(f"Unsupported characters in filename: {cleaned!r}")
    ext = Path(cleaned).suffix.lower()
    if ext not in _ALLOWED_UPLOAD_EXTS:
        raise DemoInputError(
            f"Unsupported file extension {ext!r}; allowed: {sorted(_ALLOWED_UPLOAD_EXTS)}"
        )
    return cleaned


def resolve_synthetic_claim_paths(
    claim_id: str,
    *,
    repo_root: Path | None = None,
) -> tuple[Path, Path | None]:
    """Resolve synthetic claim documents directory and optional ground truth safely."""
    cid = validate_claim_id(claim_id)
    root = (repo_root or REPO_ROOT).resolve()

    if cid == "C-7781":
        docs = (root / "data" / "case_studies" / "C-7781" / "documents").resolve()
        gt = (root / "data" / "case_studies" / "C-7781" / "C-7781_ground_truth.json").resolve()
        if not docs.exists():
            raise FileNotFoundError(f"Claim directory not found for {cid}")
        return docs, gt if gt.exists() else None

    for split in ("train", "validation", "test"):
        docs = (root / "data" / "generated" / split / "claims" / cid).resolve()
        gt = (root / "data" / "annotations" / split / f"{cid}.json").resolve()
        split_root = (root / "data" / "generated" / split / "claims").resolve()
        if docs.is_relative_to(split_root) and docs.exists():
            return docs, gt if gt.exists() else None
    raise FileNotFoundError(f"Synthetic claim package not found for {cid}")


def build_claim_catalog(repo_root: Path | None = None) -> list[dict[str, Any]]:
    """Return representative synthetic claims from test/validation splits and C-7781."""
    root = (repo_root or REPO_ROOT).resolve()
    featured_ids = (
        "C-7781",
        "CLM-0217",
        "CLM-0218",
        "CLM-0227",
        "CLM-0222",
        "CLM-0238",
        "CLM-0213",
        "CLM-0242",
        "CLM-0232",
        "CLM-0239",
    )
    catalog: list[dict[str, Any]] = []
    for cid in featured_ids:
        try:
            docs_dir, gt_path = resolve_synthetic_claim_paths(cid, repo_root=root)
        except FileNotFoundError:
            continue
        entry: dict[str, Any] = {
            "claim_id": cid,
            "scenario": "unknown",
            "expected_outcome": None,
            "expected_payout": None,
            "document_count": len(list(docs_dir.iterdir())),
        }
        if gt_path and gt_path.exists():
            gt = json.loads(gt_path.read_text(encoding="utf-8"))
            entry["scenario"] = gt.get("scenario", "unknown")
            entry["expected_outcome"] = (gt.get("ground_truth_outcome") or {}).get("expected_outcome")
            entry["expected_payout"] = (gt.get("financial_reconciliation") or {}).get("expected_payout")
        catalog.append(entry)
    return catalog


class SurakshaDemoService:
    """Thread-safe service backing both CLI/API calls and local browser demo."""

    def __init__(
        self,
        *,
        repo_root: Path | None = None,
        audit_log_path: str | Path | None = None,
        authorized_officers: tuple[str, ...] | None = None,
    ) -> None:
        self._repo_root = (repo_root or REPO_ROOT).resolve()
        self._lock = threading.Lock()
        self._runner = ClaimPipelineRunner(
            authorized_officers=authorized_officers or sorted(DEFAULT_AUTHORIZED_OFFICERS),
            audit_log_path=audit_log_path,
        )
        self._assessments: dict[str, dict[str, Any]] = {}

    def get_catalog(self) -> list[dict[str, Any]]:
        return build_claim_catalog(self._repo_root)

    def get_health(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "mode": "deterministic_local_pipeline",
            "privacy_policy": "LOCAL_ONLY_SENSITIVE_DEFAULT",
            "cloud_transmission_enabled": False,
            "human_authority_enforced": True,
            "mac_max_ollama_rss_gb": MAC_MAX_OLLAMA_TOTAL_RSS_GB,
            "authorized_officers": sorted(self._runner.audit_log.authorized_officers),
        }

    def get_cost_summary(self, operating_days: int = 30) -> dict[str, Any]:
        days = int(operating_days)
        if days < 1 or days > 365:
            raise DemoInputError("operating_days must be between 1 and 365")
        assignment = compute_assignment_cost_comparison(
            workload=AssignmentWorkloadAssumption(operating_days_per_month=days)
        )
        measured = summarize_measured_phase3_tokens(
            self._repo_root / "reports" / "phase3_semantic_evaluation"
        )
        return {
            "assignment_comparison": assignment,
            "measured_phase3_telemetry": measured,
        }

    def _enrich_assessment(
        self,
        claim_id: str,
        res: dict[str, Any],
        gt_path: Path | None,
    ) -> dict[str, Any]:
        plan_obj = self._runner.planner.create_plan(claim_id)
        enriched = copy.deepcopy(res)
        enriched["plan_dag"] = {
            "claim_id": plan_obj.claim_id,
            "tasks": [
                {
                    "task_id": t.task_id,
                    "executor": t.executor.value,
                    "depends_on": list(t.depends_on),
                    "expected_output": t.expected_output,
                    "success_check": t.success_check,
                    "failure_handling": t.failure_handling,
                }
                for t in plan_obj.tasks
            ],
        }
        enriched["privacy_summary"] = {
            "data_classification": "sensitive_health_claim",
            "local_only_enforced": True,
            "cloud_authorized": False,
            "privacy_reason": "default_local_only_sensitive_claim_policy",
        }
        enriched["authority_summary"] = {
            "workflow_status": enriched["workflow_status"],
            "final_decision": enriched["final_decision"],
            "authorized_officers": sorted(self._runner.audit_log.authorized_officers),
            "note": "Automated components may only recommend. Final approval or rejection requires an authorized human claims officer.",
        }
        if gt_path and gt_path.exists():
            gt = json.loads(gt_path.read_text(encoding="utf-8"))
            enriched["ground_truth_reference"] = {
                "scenario": gt.get("scenario"),
                "expected_outcome": (gt.get("ground_truth_outcome") or {}).get("expected_outcome"),
                "expected_payout": (gt.get("financial_reconciliation") or {}).get("expected_payout"),
                "expected_eligible_amount": (gt.get("financial_reconciliation") or {}).get(
                    "expected_eligible_amount"
                ),
                "expected_deductions": (gt.get("financial_reconciliation") or {}).get(
                    "expected_deductions"
                ),
            }
        else:
            enriched["ground_truth_reference"] = None
        enriched["audit_history"] = self._runner.audit_log.get_decisions(claim_id)
        with self._lock:
            self._assessments[claim_id] = copy.deepcopy(enriched)
        return enriched

    def process_catalog_claim(
        self,
        claim_id: str,
        *,
        ocr_backend: str = "tesseract",
    ) -> dict[str, Any]:
        if ocr_backend not in SUPPORTED_OCR_BACKENDS:
            raise DemoInputError(f"Unsupported ocr_backend {ocr_backend!r}")
        docs_dir, gt_path = resolve_synthetic_claim_paths(claim_id, repo_root=self._repo_root)
        res = self._runner.process_claim_directory(
            claim_id,
            docs_dir,
            ocr_backend=ocr_backend,
        )
        return self._enrich_assessment(claim_id, res, gt_path)

    def process_uploaded_claim(
        self,
        claim_id: str,
        files: list[dict[str, Any]],
        *,
        ocr_backend: str = "tesseract",
    ) -> dict[str, Any]:
        cid = validate_claim_id(claim_id)
        if ocr_backend not in SUPPORTED_OCR_BACKENDS:
            raise DemoInputError(f"Unsupported ocr_backend {ocr_backend!r}")
        if not isinstance(files, list) or not files:
            raise DemoInputError("At least one synthetic document file must be submitted")
        if len(files) > _MAX_UPLOAD_FILES:
            raise DemoInputError(f"Maximum {_MAX_UPLOAD_FILES} files allowed per submission")

        total_bytes = 0
        decoded_files: list[tuple[str, bytes]] = []
        seen_names: set[str] = set()
        for item in files:
            if not isinstance(item, dict):
                raise DemoInputError("Each file entry must be a JSON object")
            safe_name = sanitize_upload_filename(str(item.get("filename") or ""))
            if safe_name in seen_names:
                raise DemoInputError(f"Duplicate filename in upload payload: {safe_name}")
            seen_names.add(safe_name)
            b64 = item.get("content_base64")
            if not isinstance(b64, str) or not b64.strip():
                raise DemoInputError(f"File {safe_name!r} is missing base64 content")
            try:
                raw_bytes = base64.b64decode(b64, validate=True)
            except Exception as exc:
                raise DemoInputError(f"Invalid base64 encoding for {safe_name!r}") from exc
            if not raw_bytes:
                raise DemoInputError(f"Uploaded file {safe_name!r} is empty")
            total_bytes += len(raw_bytes)
            if total_bytes > _MAX_UPLOAD_BYTES:
                raise DemoInputError(f"Total uploaded size exceeds {_MAX_UPLOAD_BYTES} bytes limit")
            decoded_files.append((safe_name, raw_bytes))

        with tempfile.TemporaryDirectory(prefix=f"suraksha_upload_{uuid.uuid4().hex[:8]}_") as tmp_dir:
            sandbox = Path(tmp_dir).resolve()
            for safe_name, raw_bytes in decoded_files:
                dest = (sandbox / safe_name).resolve()
                if not dest.is_relative_to(sandbox):
                    raise DemoInputError("Path traversal blocked cleanly")
                dest.write_bytes(raw_bytes)
            res = self._runner.process_claim_directory(cid, sandbox, ocr_backend=ocr_backend)
        return self._enrich_assessment(cid, res, None)

    def record_officer_decision(
        self,
        claim_id: str,
        *,
        officer_id: str,
        decision: str,
        decision_reason: str,
        approved_payout: float | None = None,
    ) -> dict[str, Any]:
        cid = validate_claim_id(claim_id)
        with self._lock:
            current = copy.deepcopy(self._assessments.get(cid))
        if current is None:
            raise FileNotFoundError(f"No processed assessment found for claim {cid}")

        try:
            dec_enum = HumanDecisionType(str(decision).strip())
        except ValueError as exc:
            raise DemoInputError(
                f"Unsupported decision {decision!r}; expected {[d.value for d in HumanDecisionType]}"
            ) from exc

        updated = self._runner.record_human_decision(
            current,
            officer_id=officer_id,
            decision=dec_enum,
            decision_reason=decision_reason,
            approved_payout=approved_payout,
        )
        updated["plan_dag"] = current.get("plan_dag")
        updated["privacy_summary"] = current.get("privacy_summary")
        updated["authority_summary"] = {
            **copy.deepcopy(current.get("authority_summary") or {}),
            "workflow_status": updated["workflow_status"],
            "final_decision": updated["final_decision"],
        }
        updated["ground_truth_reference"] = current.get("ground_truth_reference")
        with self._lock:
            self._assessments[cid] = copy.deepcopy(updated)
        return updated


DEMO_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Suraksha Health Insurance — Planner–Executor Demo</title>
  <style>
    :root {
      --bg: #0f172a; --panel: #1e293b; --muted: #94a3b8; --text: #f1f5f9;
      --accent: #38bdf8; --ok: #22c55e; --warn: #f59e0b; --err: #ef4444;
      --border: #334155;
    }
    * { box-sizing: border-box; }
    body { margin: 0; font-family: system-ui, -apple-system, sans-serif; background: var(--bg); color: var(--text); line-height: 1.45; }
    header { padding: 16px 24px; border-bottom: 1px solid var(--border); background: #111827; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }
    h1 { font-size: 1.2rem; margin: 0; }
    .badge { padding: 4px 10px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; background: #0c4a6e; color: #bae6fd; border: 1px solid #0284c7; }
    .badge.warn { background: #78350f; color: #fde68a; border-color: #d97706; }
    .badge.ok { background: #14532d; color: #bbf7d0; border-color: #16a34a; }
    .badge.err { background: #7f1d1d; color: #fecaca; border-color: #dc2626; }
    main { max-width: 1280px; margin: 0 auto; padding: 20px; display: grid; gap: 16px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; }
    .card { background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }
    .card h2 { margin: 0 0 12px; font-size: 1rem; color: var(--accent); border-bottom: 1px solid var(--border); padding-bottom: 6px; }
    label { display: block; font-size: 0.85rem; color: var(--muted); margin: 8px 0 4px; }
    select, input, textarea, button { font: inherit; border-radius: 6px; border: 1px solid var(--border); padding: 8px 10px; background: #0f172a; color: var(--text); width: 100%; }
    button { background: #0284c7; border-color: #0369a1; font-weight: 600; cursor: pointer; margin-top: 10px; }
    button:hover { background: #0369a1; }
    button.secondary { background: #334155; border-color: #475569; }
    .row { display: flex; gap: 10px; flex-wrap: wrap; align-items: end; }
    .row > * { flex: 1; min-width: 160px; }
    pre { background: #0b1120; border: 1px solid var(--border); padding: 10px; border-radius: 6px; overflow-x: auto; font-size: 0.8rem; max-height: 240px; margin: 6px 0 0; }
    table { width: 100%; border-collapse: collapse; font-size: 0.86rem; }
    th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    .error-banner { background: #450a0a; border: 1px solid #dc2626; color: #fecaca; padding: 10px 14px; border-radius: 8px; display: none; }
    .kpi { font-size: 1.5rem; font-weight: 700; }
    .muted { color: var(--muted); font-size: 0.85rem; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Suraksha Health Insurance — Planner–Executor Claims Workbench</h1>
      <div class="muted">Synthetic Claims Only · Deterministic Payout Engine · Mandatory Human Claims-Officer Authority</div>
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;">
      <span class="badge ok">Privacy: Local-Only Default</span>
      <span class="badge warn">No Autonomous Rejections</span>
    </div>
  </header>
  <main>
    <div id="errorBanner" class="error-banner" role="alert"></div>

    <div class="grid">
      <div class="card">
        <h2>1. Run Built-In Synthetic Claim Package</h2>
        <label for="claimSelect">Synthetic Dataset Claim (with scenario & ground-truth reference)</label>
        <select id="claimSelect"></select>
        <button id="runCatalogBtn" type="button">Process Selected Claim</button>
      </div>

      <div class="card">
        <h2>2. Submit Custom Synthetic Claim Files</h2>
        <div class="row">
          <div>
            <label for="uploadClaimId">Synthetic Claim ID</label>
            <input id="uploadClaimId" value="SYNTH-DEMO-01" />
          </div>
          <div>
            <label for="uploadFiles">Claim PDFs / Images</label>
            <input id="uploadFiles" type="file" multiple accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff,.txt" />
          </div>
        </div>
        <button id="runUploadBtn" type="button" class="secondary">Upload & Run Ingestion + DAG</button>
      </div>
    </div>

    <div id="resultsSection" style="display:none; display:grid; gap:16px;">
      <div class="grid">
        <div class="card">
          <h2>Workflow Status & Human Authority</h2>
          <div id="statusBadges" style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px;"></div>
          <table><tbody id="summaryTable"></tbody></table>
        </div>
        <div class="card">
          <h2>Provisional Payout Breakdown (INR)</h2>
          <div class="kpi" id="provisionalPayoutKpi">INR 0.00</div>
          <div class="muted" id="gtRefLine"></div>
          <ul id="deductionList" style="padding-left:18px;margin:8px 0;"></ul>
          <table><tbody id="payoutMathTable"></tbody></table>
        </div>
      </div>

      <div class="grid">
        <div class="card">
          <h2>Planner DAG & Dependency Trace</h2>
          <table>
            <thead><tr><th>Task</th><th>Executor</th><th>Depends On</th><th>Status</th></tr></thead>
            <tbody id="dagTable"></tbody>
          </table>
        </div>
        <div class="card">
          <h2>Ingested Documents & Discrepancies</h2>
          <table>
            <thead><tr><th>Filename</th><th>Mode</th><th>Type</th><th>OCR Conf</th></tr></thead>
            <tbody id="docsTable"></tbody>
          </table>
          <div id="issuesBox" class="muted" style="margin-top:8px;"></div>
        </div>
      </div>

      <div class="grid">
        <div class="card">
          <h2>Policy, Medical & Fraud Risk Assessment</h2>
          <table><tbody id="executorsTable"></tbody></table>
        </div>
        <div class="card">
          <h2>Authorized Human Officer Adjudication</h2>
          <div class="muted">Final approval or rejection requires an allowlisted officer ID. Non-human actors (e.g. <code>AUTO-1</code>) are blocked with HTTP 403.</div>
          <div class="row">
            <div>
              <label for="officerIdInput">Officer ID</label>
              <input id="officerIdInput" value="OFFICER-101" />
            </div>
            <div>
              <label for="decisionSelect">Final Decision</label>
              <select id="decisionSelect">
                <option value="APPROVED">APPROVED</option>
                <option value="APPROVED_WITH_DEDUCTIONS">APPROVED_WITH_DEDUCTIONS</option>
                <option value="ADDITIONAL_DOCUMENTS_REQUESTED">ADDITIONAL_DOCUMENTS_REQUESTED</option>
                <option value="REJECTED">REJECTED</option>
              </select>
            </div>
          </div>
          <label for="decisionReasonInput">Officer Decision Reason</label>
          <input id="decisionReasonInput" value="Verified medical records, policy terms, and deterministic payout audit." />
          <button id="submitDecisionBtn" type="button">Record Human Officer Decision</button>
          <pre id="auditJson"></pre>
        </div>
      </div>
    </div>

    <div class="card">
      <h2>Assignment Cost Analysis (ReAct vs Planner–Executor) & Measured Local Ollama Telemetry</h2>
      <table>
        <thead><tr><th>Architecture</th><th>Cost / Claim (INR)</th><th>1,000 Claims / Day</th><th>30-Day Monthly</th><th>Autonomous Rate</th></tr></thead>
        <tbody id="costTable"></tbody>
      </table>
      <div id="costNote" class="muted" style="margin-top:8px;"></div>
    </div>
  </main>

  <script>
    let activeClaimId = null;

    function showError(msg) {
      const b = document.getElementById('errorBanner');
      if (!msg) { b.style.display = 'none'; b.textContent = ''; return; }
      b.style.display = 'block';
      b.textContent = msg;
    }

    function escapeHtml(v) {
      return String(v ?? '').replace(/[&<>"']/g, s => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[s]));
    }

    function fmtInr(v) {
      if (v === null || v === undefined || Number.isNaN(Number(v))) return 'N/A';
      return 'INR ' + Number(v).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});
    }

    async function apiJson(url, opts) {
      const resp = await fetch(url, opts);
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || ('HTTP ' + resp.status));
      return data;
    }

    function renderAssessment(data) {
      showError('');
      activeClaimId = data.claim_id;
      document.getElementById('resultsSection').style.display = 'grid';

      const finalDec = data.final_decision ? `<span class="badge ok">Final: ${escapeHtml(data.final_decision)}</span>` : `<span class="badge warn">Workflow: ${escapeHtml(data.workflow_status)}</span>`;
      document.getElementById('statusBadges').innerHTML =
        finalDec +
        `<span class="badge">${escapeHtml(data.recommended_action)}</span>` +
        `<span class="badge ok">Privacy: Local-Only</span>`;

      document.getElementById('summaryTable').innerHTML = [
        ['Claim ID', data.claim_id],
        ['Workflow Status', data.workflow_status],
        ['Final Human Decision', data.final_decision || 'None (Awaiting Human Officer)'],
        ['Recommended Action', data.recommended_action],
        ['Approved Payout', data.approved_payout !== null && data.approved_payout !== undefined ? fmtInr(data.approved_payout) : 'Pending Officer Sign-off'],
        ['Issue Categories', (data.issue_categories || []).join(', ') || 'None'],
        ['Escalation Reasons', (data.validation_failures || []).join(' | ') || 'None']
      ].map(([k, v]) => `<tr><th>${escapeHtml(k)}</th><td>${escapeHtml(v)}</td></tr>`).join('');

      document.getElementById('provisionalPayoutKpi').textContent = fmtInr(data.provisional_payout);
      const gt = data.ground_truth_reference;
      document.getElementById('gtRefLine').textContent = gt
        ? `Scenario: ${gt.scenario} | Benchmark Outcome: ${gt.expected_outcome} | Benchmark Payout: ${fmtInr(gt.expected_payout)}`
        : 'Custom uploaded synthetic package (no pre-annotated ground truth)';

      const deds = data.deduction_explanations || [];
      document.getElementById('deductionList').innerHTML = deds.length
        ? deds.map(x => `<li>${escapeHtml(x)}</li>`).join('')
        : '<li class="muted">No deductions itemized</li>';

      const payOut = (data.task_outputs || {})['TASK-005'] || {};
      document.getElementById('payoutMathTable').innerHTML = [
        ['Reconciled Billed Total', payOut.reconciled_line_items_total],
        ['Room Rent Excess Deduction', payOut.room_rent_excess_deduction],
        ['Doctor/Nursing Proportionate Ded.', payOut.proportionate_deduction],
        ['Excluded Consumables', payOut.excluded_consumables_deduction],
        ['Eligible Amount', payOut.expected_eligible_amount],
        ['Co-Payment Deduction', payOut.co_payment_deduction],
        ['Provisional Payable (Pending Human)', data.provisional_payout]
      ].filter(([,v]) => v !== undefined).map(([k, v]) => `<tr><th>${escapeHtml(k)}</th><td>${fmtInr(v)}</td></tr>`).join('');

      const traceById = Object.fromEntries((data.trace || []).map(t => [t.task_id, t]));
      document.getElementById('dagTable').innerHTML = ((data.plan_dag || {}).tasks || []).map(t => {
        const tr = traceById[t.task_id] || {};
        return `<tr><td>${escapeHtml(t.task_id)}</td><td>${escapeHtml(t.executor)}</td><td>${escapeHtml((t.depends_on || []).join(', ') || 'ROOT')}</td><td>${escapeHtml(tr.status || 'pending')}</td></tr>`;
      }).join('');

      const ing = ((data.task_outputs || {})['TASK-001'] || {}).ingestion || {};
      document.getElementById('docsTable').innerHTML = (ing.documents || []).map(d =>
        `<tr><td>${escapeHtml(d.filename)}</td><td>${escapeHtml(d.detected_mode)}</td><td>${escapeHtml(d.classified_type)}</td><td>${d.ocr_confidence !== null && d.ocr_confidence !== undefined ? escapeHtml(d.ocr_confidence) : 'n/a'}</td></tr>`
      ).join('');
      document.getElementById('issuesBox').innerHTML =
        `<b>Missing:</b> ${escapeHtml((data.missing_documents || []).join(', ') || 'None')} | ` +
        `<b>Duplicates:</b> ${escapeHtml((data.duplicate_documents || []).join(', ') || 'None')} | ` +
        `<b>Consistency Issues:</b> ${escapeHtml((data.consistency_issues || []).map(x => x.details || x.issue_type).join(' ; ') || 'None')}`;

      const pol = (data.task_outputs || {})['TASK-002'] || {};
      const med = (data.task_outputs || {})['TASK-003'] || {};
      const frd = (data.task_outputs || {})['TASK-004'] || {};
      document.getElementById('executorsTable').innerHTML = [
        ['Policy Valid / Status', `${pol.valid} (${pol.policy_status || 'n/a'})`],
        ['Policy Reasons', (pol.reasons || []).join('; ') || 'Valid'],
        ['Medical Valid', `${med.valid} (${(med.reasons || []).join('; ') || 'Valid codes'})`],
        ['Fraud Risk Level & Score', `${frd.fraud_risk_level || 'low'} (${frd.risk_score ?? 0}) — confirmed_fraud=${frd.confirmed_fraud}`],
        ['Fraud Indicators', (frd.indicators || []).join(', ') || 'None']
      ].map(([k, v]) => `<tr><th>${escapeHtml(k)}</th><td>${escapeHtml(v)}</td></tr>`).join('');

      document.getElementById('auditJson').textContent = JSON.stringify(data.audit_history || [], null, 2);
    }

    async function init() {
      try {
        const cat = await apiJson('/api/claims/catalog');
        document.getElementById('claimSelect').innerHTML = cat.claims.map(c =>
          `<option value="${escapeHtml(c.claim_id)}">${escapeHtml(c.claim_id)} — ${escapeHtml(c.scenario)} (${escapeHtml(c.expected_outcome || 'n/a')}, ${fmtInr(c.expected_payout)})</option>`
        ).join('');

        const costData = await apiJson('/api/cost');
        const ac = costData.assignment_comparison;
        const r = ac.react_baseline; const p = ac.planner_executor;
        document.getElementById('costTable').innerHTML = `
          <tr><td>Original ReAct (14 large calls @ 3,500 in / 350 out)</td><td>${fmtInr(r.total_cost_per_claim_inr)}</td><td>${fmtInr(r.daily_cost_inr)}</td><td>${fmtInr(r.monthly_cost_inr)}</td><td>${(r.autonomous_completion_rate*100).toFixed(0)}%</td></tr>
          <tr><td>Planner–Executor (1.12 large + 6 small calls, 12% replan)</td><td>${fmtInr(p.total_cost_per_claim_inr)}</td><td>${fmtInr(p.daily_cost_inr)}</td><td>${fmtInr(p.monthly_cost_inr)}</td><td>${(p.autonomous_completion_rate*100).toFixed(0)}%</td></tr>
          <tr><th>Savings (${ac.savings.percentage_savings}% reduction)</th><th>${fmtInr(ac.savings.per_claim_savings_inr)}</th><th>${fmtInr(ac.savings.daily_savings_inr)}</th><th>${fmtInr(ac.savings.monthly_savings_inr)}</th><th>+${ac.savings.daily_autonomous_claims_gained} claims/day</th></tr>
        `;
        const tb = ((costData.measured_phase3_telemetry || {}).tracks || {}).track_b_full;
        document.getElementById('costNote').textContent =
          `Pricing basis: assignment assumptions (INR 250/1,000 large, INR 30/120 small per 1M tokens). ` +
          (tb ? `Measured Phase 3 Track B-full local Ollama usage across ${tb.completed_claims} claims: ${tb.total_prompt_tokens} prompt + ${tb.total_completion_tokens} completion tokens ($0 local API charge).` : '');
      } catch (err) {
        showError('Initialization error: ' + err.message);
      }
    }

    document.getElementById('runCatalogBtn').addEventListener('click', async () => {
      try {
        const cid = document.getElementById('claimSelect').value;
        const res = await apiJson('/api/claims/evaluate', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({claim_id: cid})
        });
        renderAssessment(res);
      } catch (err) { showError(err.message); }
    });

    document.getElementById('runUploadBtn').addEventListener('click', async () => {
      try {
        const cid = document.getElementById('uploadClaimId').value.trim();
        const fileList = document.getElementById('uploadFiles').files;
        if (!fileList || !fileList.length) throw new Error('Select at least one synthetic PDF/image file.');
        const files = [];
        for (const f of fileList) {
          const buf = await f.arrayBuffer();
          const bytes = new Uint8Array(buf);
          let bin = '';
          for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
          files.push({filename: f.name, content_base64: btoa(bin)});
        }
        const res = await apiJson('/api/claims/submit', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({claim_id: cid, files})
        });
        renderAssessment(res);
      } catch (err) { showError(err.message); }
    });

    document.getElementById('submitDecisionBtn').addEventListener('click', async () => {
      try {
        if (!activeClaimId) throw new Error('Process a claim before recording an officer decision.');
        const res = await apiJson('/api/claims/decision', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            claim_id: activeClaimId,
            officer_id: document.getElementById('officerIdInput').value.trim(),
            decision: document.getElementById('decisionSelect').value,
            decision_reason: document.getElementById('decisionReasonInput').value.trim()
          })
        });
        renderAssessment(res);
      } catch (err) { showError(err.message); }
    });

    init();
  </script>
</body>
</html>
"""


def make_demo_handler(service: SurakshaDemoService) -> type[BaseHTTPRequestHandler]:
    """Create a thread-safe stdlib HTTP request handler bound to ``service``."""

    class _DemoHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return  # Keep terminal output quiet and avoid logging request payloads

        def _send_json(self, status: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, body: str) -> None:
            raw = body.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self) -> dict[str, Any]:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError as exc:
                raise DemoInputError("Invalid Content-Length header") from exc
            if length <= 0 or length > _MAX_BODY_BYTES:
                raise DemoInputError(f"Request body must be 1..{_MAX_BODY_BYTES} bytes")
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                raise DemoInputError("Malformed JSON request body") from exc
            if not isinstance(parsed, dict):
                raise DemoInputError("JSON body must be an object")
            return parsed

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path == "/" or path == "/index.html":
                self._send_html(DEMO_HTML)
            elif path == "/api/health":
                self._send_json(HTTPStatus.OK, service.get_health())
            elif path == "/api/claims/catalog":
                self._send_json(HTTPStatus.OK, {"claims": service.get_catalog()})
            elif path == "/api/cost":
                self._send_json(HTTPStatus.OK, service.get_cost_summary())
            else:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint {html.escape(path)}"})

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            try:
                payload = self._read_json_body()
                if path == "/api/claims/evaluate":
                    out = service.process_catalog_claim(
                        str(payload.get("claim_id") or ""),
                        ocr_backend=str(payload.get("ocr_backend") or "tesseract"),
                    )
                    self._send_json(HTTPStatus.OK, out)
                elif path == "/api/claims/submit":
                    out = service.process_uploaded_claim(
                        str(payload.get("claim_id") or ""),
                        payload.get("files") or [],
                        ocr_backend=str(payload.get("ocr_backend") or "tesseract"),
                    )
                    self._send_json(HTTPStatus.OK, out)
                elif path == "/api/claims/decision":
                    raw_payout = payload.get("approved_payout")
                    approved = float(raw_payout) if raw_payout is not None else None
                    out = service.record_officer_decision(
                        str(payload.get("claim_id") or ""),
                        officer_id=str(payload.get("officer_id") or ""),
                        decision=str(payload.get("decision") or ""),
                        decision_reason=str(payload.get("decision_reason") or ""),
                        approved_payout=approved,
                    )
                    self._send_json(HTTPStatus.OK, out)
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint {path}"})
            except PermissionError as exc:
                self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc)})
            except FileNotFoundError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except (DemoInputError, ValueError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except Exception as exc:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"error": f"Internal processing error ({type(exc).__name__})"},
                )

    return _DemoHandler


@dataclass
class RunningDemoServer:
    """Running HTTP demonstrator handle supporting deterministic lifecycle cleanup."""

    httpd: ThreadingHTTPServer
    thread: threading.Thread
    port: int

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def stop(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=3.0)


def start_demo_server(
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    audit_log_path: str | Path | None = None,
    background: bool = False,
) -> RunningDemoServer | None:
    """Start the Suraksha local web demonstrator on ``127.0.0.1``."""
    service = SurakshaDemoService(audit_log_path=audit_log_path)
    httpd = ThreadingHTTPServer((host, port), make_demo_handler(service))
    actual_port = int(httpd.server_address[1])
    if background:
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        return RunningDemoServer(httpd=httpd, thread=t, port=actual_port)
    print(f"Suraksha Demo Workbench running at http://{host}:{actual_port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return None
