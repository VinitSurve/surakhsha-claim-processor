"""In-memory cross-claim history store for duplicate-claim detection and cumulative sum-insured tracking."""

from __future__ import annotations

import datetime as dt
from decimal import ROUND_HALF_EVEN, Decimal
import threading
from typing import Any


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)


def _parse_iso_date(raw: Any) -> dt.date | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return dt.date.fromisoformat(raw.strip())
    except ValueError:
        return None


class ClaimHistoryStore:
    """Thread-safe history ledger tracking patient claim windows and policy sum-insured utilization."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._initial_policy_utilized: dict[str, Decimal] = {}
        self._claims_by_id: dict[str, dict[str, Any]] = {}
        self._claims_by_patient: dict[str, dict[str, dict[str, Any]]] = {}
        self._claims_by_policy: dict[str, dict[str, Decimal]] = {}

    def seed_policy_utilization(self, policy_id: str, utilized_amount: float) -> None:
        """Record pre-existing year-to-date sum-insured utilization for a policy."""
        if isinstance(utilized_amount, bool) or float(utilized_amount) < 0:
            raise ValueError("utilized_amount must be a non-negative number")
        norm_pol = (policy_id or "").strip().upper()
        if not norm_pol:
            return
        with self._lock:
            self._initial_policy_utilized[norm_pol] = _q2(Decimal(str(utilized_amount)))

    def get_utilized_sum_insured(
        self,
        policy_id: str | None,
        *,
        exclude_claim_id: str | None = None,
    ) -> float:
        """Return total utilized sum insured (opening YTD balance + prior recorded claims)."""
        norm_pol = (policy_id or "").strip().upper()
        if not norm_pol:
            return 0.0
        with self._lock:
            total = self._initial_policy_utilized.get(norm_pol, Decimal("0.00"))
            for cid, delta in self._claims_by_policy.get(norm_pol, {}).items():
                if exclude_claim_id and cid == exclude_claim_id:
                    continue
                total += delta
            return float(_q2(total))

    def find_overlapping_claims(
        self,
        *,
        patient_id: str | None,
        admission_date: str | None,
        discharge_date: str | None,
        exclude_claim_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Find previously recorded claims for the same patient with overlapping stay dates."""
        norm_pat = (patient_id or "").strip().upper()
        adm_d = _parse_iso_date(admission_date)
        dis_d = _parse_iso_date(discharge_date) or adm_d
        if not norm_pat or adm_d is None or dis_d is None:
            return []
        matches: list[dict[str, Any]] = []
        with self._lock:
            for cid, rec in self._claims_by_patient.get(norm_pat, {}).items():
                if exclude_claim_id and cid == exclude_claim_id:
                    continue
                other_adm = rec.get("admission_date_obj")
                other_dis = rec.get("discharge_date_obj") or other_adm
                if other_adm is None or other_dis is None:
                    continue
                if not (dis_d < other_adm or adm_d > other_dis):
                    matches.append(
                        {
                            "claim_id": rec["claim_id"],
                            "patient_id": rec["patient_id"],
                            "policy_id": rec["policy_id"],
                            "admission_date": rec["admission_date"],
                            "discharge_date": rec["discharge_date"],
                            "utilized_amount": float(rec["utilized_delta"]),
                        }
                    )
        return matches

    def record_claim(
        self,
        *,
        claim_id: str,
        patient_id: str | None,
        policy_id: str | None,
        admission_date: str | None,
        discharge_date: str | None,
        provisional_payout: float = 0.0,
        approved_payout: float | None = None,
        workflow_status: str = "PENDING_HUMAN_DECISION",
    ) -> None:
        """Store or update a claim summary idempotently without double-counting utilization."""
        cid = (claim_id or "").strip()
        if not cid:
            return
        raw_paid = approved_payout if approved_payout is not None else provisional_payout
        paid_dec = _q2(max(Decimal("0.00"), Decimal(str(raw_paid or 0.0))))
        norm_pat = (patient_id or "").strip().upper()
        norm_pol = (policy_id or "").strip().upper()
        rec = {
            "claim_id": cid,
            "patient_id": norm_pat,
            "policy_id": norm_pol,
            "admission_date": admission_date,
            "discharge_date": discharge_date,
            "admission_date_obj": _parse_iso_date(admission_date),
            "discharge_date_obj": _parse_iso_date(discharge_date),
            "utilized_delta": paid_dec,
            "workflow_status": workflow_status,
        }
        with self._lock:
            old = self._claims_by_id.get(cid)
            if old is not None:
                if old["patient_id"] in self._claims_by_patient:
                    self._claims_by_patient[old["patient_id"]].pop(cid, None)
                if old["policy_id"] in self._claims_by_policy:
                    self._claims_by_policy[old["policy_id"]].pop(cid, None)
            self._claims_by_id[cid] = rec
            if norm_pat:
                self._claims_by_patient.setdefault(norm_pat, {})[cid] = rec
            if norm_pol:
                self._claims_by_policy.setdefault(norm_pol, {})[cid] = paid_dec

    def clear(self) -> None:
        with self._lock:
            self._initial_policy_utilized.clear()
            self._claims_by_id.clear()
            self._claims_by_patient.clear()
            self._claims_by_policy.clear()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "seeded_policies": {k: float(v) for k, v in sorted(self._initial_policy_utilized.items())},
                "recorded_claims_count": len(self._claims_by_id),
                "recorded_claim_ids": sorted(self._claims_by_id.keys()),
            }
