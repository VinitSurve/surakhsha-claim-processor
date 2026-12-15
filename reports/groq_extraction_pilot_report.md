# Groq Document Information-Extraction 15-Claim Validation Pilot Report

> [!IMPORTANT]
> **Experimental Controls Verified:** Groq-only inference (`fallback_providers = ()`), zero local models/training, `held_out_test` untouched, `groq-key-003` kept `disabled`, sequential `1`-worker execution respecting `groq:default`, and identical OCR inputs, prompt, and Draft 2020-12 `DOCUMENT_INTERPRETATION_SCHEMA` (`strict: true`) across models.

## 1. Execution Configuration & Credential Audit

- **Generated (UTC):** `2026-12-14T17:48:03.945289Z`
- **Split / Claims Evaluated:** `validation` (`15` stratified scanned & multi-page claims)
- **Keychain Service:** `suraksha.llm.groq` (`enabled`: `groq-key-001, groq-key-002, groq-key-004, groq-key-005, groq-key-006`; `disabled`: `groq-key-003`)
- **Shared Quota Domain:** `groq:default`
- **Privacy Gate Verified:** `sensitive_local_only_blocked = True` (`PrivacyRequestContext.synthetic_test_request` active only for synthetic calls)
- **Strict Schema Mode:** `response_format = json_schema (strict=True)` (`stripped_wire_keywords = ['maxItems']`, locally validated against full Draft 2020-12 `DOCUMENT_INTERPRETATION_SCHEMA`)
- **Machine-Readable Results:** [pilot_results.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/groq_extraction_eval/pilot_results.json)

## 2. Side-by-Side Comparison: Deterministic Baseline vs `gpt-oss-20b` vs `gpt-oss-120b`

| Metric | Deterministic Tesseract Baseline | `openai/gpt-oss-20b` (`strict=True`) | `openai/gpt-oss-120b` (`strict=True`) |
|---|---:|---:|---:|
| Claims Completed / Schema Valid | `15/15` | `12/15` (`80.0%`) | `15/15` (`100.0%`) |
| Document Classification Accuracy | `1.0000` | `0.7867` | `1.0000` |
| Missing Document Detection Exact | `1.0000` | `0.8000` | `1.0000` |
| Duplicate Document Accuracy | `1.0000` | `0.8000` | `1.0000` |
| Inconsistency Detection Accuracy | `0.8667` | `0.6667` | `0.5333` |
| **Overall 14-Field Accuracy (Unconditional, `10` readable claims)** | `0.9929` | **`0.8000`** | **`0.9929`** |
| Conditional 14-Field Accuracy (`valid_predictions` only) | `0.9929` | `1.0000` (`8/10`) | `0.9929` (`10/10`) |
| **14-Field Whole-Claim Exact Match** | `0.9000` | **`0.8000`** | **`0.9000`** |
| Missing/Null Slots on Readable Claims | `0` | `28` | `0` |
| Invalid Value Slots on Readable Claims | `1` | `0` | `1` |
| **Obscured/Missing-Bill Null Preservation (`11` slots)** | `2/11` (`0.1818`) | `8/11` (`0.7273`) | `9/11` (`0.8182`) |
| **Ungrounded Hallucination Claims / Events** | `0` / `0` | `1` / `1` | `0` / `0` |
| API Errors / Truncations / Retries / Cache Hits | `0 / 0 / 0 / —` | `3 / 0 / 0 / 1` | `0 / 0 / 0 / 0` |
| Mean / Median / p95 Latency (ms) | `—` | `2307.73 / 2167.71 / 3958.34` | `3423.0 / 3375.03 / 4217.3` |
| Tokens (Prompt / Completion / Total) | `0 / 0 / 0` | `37,249 / 17,232 / 54,481` | `46,973 / 19,846 / 66,819` |
| Estimated Developer List Cost (`USD`) | `$0.000000` | **`$0.012536`** | **`$0.029592`** |

## 3. Per-Field Accuracy Breakdown (`14` Schema Fields, Readable Subset)

| Field | Deterministic Baseline | `openai/gpt-oss-20b` | `openai/gpt-oss-120b` |
|---|---:|---:|---:|
| `claim_id` | `1.0` | `0.8` | `1.0` |
| `patient_id` | `1.0` | `0.8` | `1.0` |
| `policy_id` | `1.0` | `0.8` | `1.0` |
| `hospital_name` | `1.0` | `0.8` | `0.9` |
| `admission_date` | `1.0` | `0.8` | `1.0` |
| `discharge_date` | `1.0` | `0.8` | `1.0` |
| `stay_days` | `1.0` | `0.8` | `1.0` |
| `room_rent_per_day` | `1.0` | `0.8` | `1.0` |
| `doctor_nursing` | `1.0` | `0.8` | `1.0` |
| `medicines` | `1.0` | `0.8` | `1.0` |
| `consumables` | `1.0` | `0.8` | `1.0` |
| `printed_bill_total` | `1.0` | `0.8` | `1.0` |
| `diagnosis_codes` | `0.9` | `0.8` | `1.0` |
| `procedure_codes` | `1.0` | `0.8` | `1.0` |

## 4. Per-Claim Pilot Breakdown

| Claim ID | Scenario | Modes / Flags | Det Match (`fields`) | `20B` Match (`viol` / `ms` / `tok`) | `120B` Match (`viol` / `ms` / `tok`) |
|---|---|---|---|---|---|
| `CLM-1807` | `multi_diagnosis_multi_procedure` | `multipage` | `exact=False (inv=1, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2167.71ms / 4519t)` | `exact=True (inv=0, miss=0) (0 / 3518.74ms / 4735t)` |
| `CLM-1920` | `multi_diagnosis_multi_procedure` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 1663.07ms / 4362t)` | `exact=True (inv=0, miss=0) (0 / 3154.73ms / 4508t)` |
| `CLM-1937` | `complete_valid_long_stay` | `multipage` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2670.23ms / 4514t)` | `exact=True (inv=0, miss=0) (0 / 2808.87ms / 4349t)` |
| `CLM-1881` | `surgical_complication_stay` | `multipage, scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 1804.06ms / 4334t)` | `exact=True (inv=0, miss=0) (0 / 3025.78ms / 4307t)` |
| `CLM-2016` | `degraded_scan_ocr_challenge` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 1930.46ms / 4199t)` | `exact=True (inv=0, miss=0) (0 / 3375.03ms / 4341t)` |
| `CLM-2051` | `degraded_scan_ocr_challenge` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 2724.27ms / 4408t)` | `exact=True (inv=0, miss=0) (0 / 3182.53ms / 4357t)` |
| `CLM-0186` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=0, miss=14) (0 / 2179.75ms / Nonet)` | `exact=True (inv=0, miss=0) (0 / 4067.84ms / 4581t)` |
| `CLM-1821` | `room_rent_limit_exceeded` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 1893.7ms / 4259t)` | `exact=True (inv=0, miss=0) (0 / 3142.94ms / 4319t)` |
| `CLM-0177` | `excluded_consumables` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=False (inv=0, miss=14) (0 / 2101.97ms / Nonet)` | `exact=False (inv=1, miss=0) (0 / 2955.99ms / 4108t)` |
| `CLM-0190` | `co_payment_applicable` | `scanned` | `exact=True (inv=0, null_v=0)` | `exact=True (inv=0, miss=0) (0 / 1561.36ms / 4184t)` | `exact=True (inv=0, miss=0) (0 / 3110.86ms / 4416t)` |
| `CLM-0176` | `missing_or_unreadable_amounts` | `scanned, obscured` | `cls=5/5, miss=True, null_v=4` | `cls=5/5, miss=True, dup=True, inc=False (3 / 2777.04ms / 4906t)` | `cls=5/5, miss=True, dup=True, inc=False (1 / 4217.3ms / 4763t)` |
| `CLM-1992` | `missing_or_unreadable_amounts` | `scanned, obscured` | `cls=5/5, miss=True, null_v=1` | `cls=5/5, miss=True, dup=True, inc=False (1 / 3958.34ms / 6131t)` | `cls=5/5, miss=True, dup=True, inc=True (1 / 4006.88ms / 4730t)` |
| `CLM-0181` | `missing_hospital_bill` | `scanned, missing=hospital_bill` | `cls=4/4, miss=True, null_v=4` | `cls=4/4, miss=True, dup=True, inc=True (0 / 1468.03ms / 3441t)` | `cls=4/4, miss=True, dup=True, inc=True (0 / 3427.83ms / 3799t)` |
| `CLM-0182` | `duplicate_bill` | `scanned` | `cls=6/6, miss=True, null_v=0` | `cls=0/6, miss=False, dup=False, inc=False (0 / 2609.38ms / Nonet)` | `cls=6/6, miss=True, dup=True, inc=False (0 / 3541.8ms / 5072t)` |
| `CLM-0178` | `conflicting_dates` | `scanned` | `cls=5/5, miss=True, null_v=0` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3106.59ms / 5224t)` | `cls=5/5, miss=True, dup=True, inc=True (0 / 3807.94ms / 4434t)` |

## 5. Forensic Diagnostic Findings

- **Deterministic Baseline Miss (`CLM-1807`, `multi_diagnosis_multi_procedure`):** invalid `['diagnosis_codes']` (solved accurately by Groq models).
- **`openai/gpt-oss-20b` API/Schema Error (`CLM-0186`, `room_rent_limit_exceeded`):** `INVALID_REQUEST` — `json_validate_failed` (dropped required keys/bad filename under Groq `strict=True`).
- **`openai/gpt-oss-20b` API/Schema Error (`CLM-0177`, `excluded_consumables`):** `INVALID_REQUEST` — `json_validate_failed` (dropped required keys/bad filename under Groq `strict=True`).
- **`openai/gpt-oss-120b` Invalid Value (`CLM-0177`, `excluded_consumables`):** `['hospital_name']` -> `{'hospital_name': 'Aravalli City Care'}`.
- **`openai/gpt-oss-20b` Hallucination / Null-Preservation Finding (`CLM-0176`, `missing_or_unreadable_amounts`):** `ungrounded=['medicines']`, `obscured_filled=['doctor_nursing', 'medicines']`, `uncertainties=['Consumables amount unreadable', 'Grand total unreadable', 'Medicines total incomplete']`.
- **`openai/gpt-oss-120b` Hallucination / Null-Preservation Finding (`CLM-0176`, `missing_or_unreadable_amounts`):** `ungrounded=[]`, `obscured_filled=['doctor_nursing']`, `uncertainties=['Medicines subtotal unreadable', 'Medical consumables subtotal unreadable', 'Grand total unreadable']`.
- **`openai/gpt-oss-20b` Hallucination / Null-Preservation Finding (`CLM-1992`, `missing_or_unreadable_amounts`):** `ungrounded=[]`, `obscured_filled=['consumables']`, `uncertainties=['Grand Total line unreadable']`.
- **`openai/gpt-oss-120b` Hallucination / Null-Preservation Finding (`CLM-1992`, `missing_or_unreadable_amounts`):** `ungrounded=[]`, `obscured_filled=['consumables']`, `uncertainties=['Hospital bill GRAND TOTAL unreadable', 'ICD-10 code garbled in hospital bill']`.
- **`openai/gpt-oss-20b` API/Schema Error (`CLM-0182`, `duplicate_bill`):** `INVALID_REQUEST` — `json_validate_failed` (dropped required keys/bad filename under Groq `strict=True`).

## 6. Model Recommendation & Next Step

**Recommended Model:** **`openai/gpt-oss-120b`**

- **Reliability / Strict JSON Adherence:** `openai/gpt-oss-120b` succeeded on `15/15` (`100.0%`) claims with `0` API/schema errors, whereas `openai/gpt-oss-20b` failed `3` claims (`12/15 = 80.0%`).
- **Extraction Accuracy (End-to-End 14 Fields):** `120B` = `0.9929` (`exact_match = 0.9000`, conditional valid `0.9929`) vs `20B` = `0.8000` (`exact_match = 0.8000`, conditional valid `1.0000`).
- **Null Preservation & Zero-Hallucination Safety:** `120B` had `0` ungrounded hallucinations (`null_preservation = 0.8182`, `2` total violations) vs `20B` `1` ungrounded hallucinations (`null_preservation = 0.7273`, `4` total violations).
- **Latency & Cost Trade-Off:** `20B` is faster (`2307.7 ms` vs `3423.0 ms` mean latency) and lower list cost (`$0.012536` over `12` valid calls vs `$0.029592` over `15` valid calls, `+$0.000928` per valid claim).
- **Note on `inconsistencies[]` Sensitivity:** Both Groq models achieved `100%` recall on the planted `conflicting_dates` test (`CLM-0178`), while `gpt-oss-120b` also flagged minor Tesseract OCR character glitches (e.g., `$82.201A` vs `S82.201A` on `CLM-0190`/`CLM-1821`) and case variations inside `inconsistencies[]` even after accurately normalizing `extracted_fields`. Existing production `AgentOrchestrator` guards against this by gating downstream halts on deterministic consistency checks.
- **Expansion Guardrail:** Do not expand to all `299` scanned/multi-page `validation` claims or `held_out_test` until you approve moving beyond this `15`-claim pilot.
