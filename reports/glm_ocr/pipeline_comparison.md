# End-to-End Pipeline Comparison: Tesseract + Qwen3:8B vs GLM-OCR + Qwen3:8B

- **Evaluated Pipeline Splits:** `['case_study', 'validation']` (`pilot=True`)
- **Sequential Model Unload Enabled for GLM-OCR:** `True` (`unload_models_between_stages=True`)

| Metric | Tesseract + Qwen3:8B | GLM-OCR + Qwen3:8B |
|---|---:|---:|
| Claims evaluated | 11 | 11 |
| Recommended outcome accuracy | 1.0 | 1.0 |
| Payout exact-match accuracy | 1.0 | 1.0 |
| Payout MAE (INR) | 0.0 | 0.0 |
| Qwen document field accuracy | 1.0 | 1.0 |
| All `PENDING_HUMAN_DECISION` | True | True |
| Autonomous rejections | 0 | 0 |
| Mean OCR ms per claim | 1248.75 | 45174.81 |
| Mean total wall s per claim | 98.73 | 165.22 |
| Peak Python RSS (MB) | 32.31 | 23.62 |

## Per-Claim Comparison

| Claim | Scenario | Tess Outcome / Payout (s) | GLM-OCR Outcome / Payout (s) |
|---|---|---|---|
| `C-7781` | `room_rent_limit_exceeded` | RECOMMEND_APPROVAL_WITH_DEDUCTIONS / INR 63000.0 (83.23s, match=True) | RECOMMEND_APPROVAL_WITH_DEDUCTIONS / INR 63000.0 (158.79s, match=True) |
| `CLM-0176` | `missing_or_unreadable_amounts` | RECOMMEND_ESCALATION / INR 0.0 (141.23s, match=True) | RECOMMEND_ESCALATION / INR 0.0 (314.05s, match=True) |
| `CLM-0179` | `unrecognized_medical_codes` | RECOMMEND_ESCALATION / INR 0.0 (89.66s, match=True) | RECOMMEND_ESCALATION / INR 0.0 (144.64s, match=True) |
| `CLM-0180` | `complete_valid` | RECOMMEND_APPROVAL / INR 72900.0 (92.35s, match=True) | RECOMMEND_APPROVAL / INR 72900.0 (195.7s, match=True) |
| `CLM-0182` | `duplicate_bill` | RECOMMEND_ESCALATION / INR 0.0 (109.41s, match=True) | RECOMMEND_ESCALATION / INR 0.0 (146.47s, match=True) |
| `CLM-0186` | `room_rent_limit_exceeded` | RECOMMEND_APPROVAL_WITH_DEDUCTIONS / INR 63092.31 (93.21s, match=True) | RECOMMEND_APPROVAL_WITH_DEDUCTIONS / INR 63092.31 (162.87s, match=True) |
| `CLM-0187` | `policy_expired` | RECOMMEND_REJECTION / INR 0.0 (89.17s, match=True) | RECOMMEND_REJECTION / INR 0.0 (143.49s, match=True) |
| `CLM-0194` | `invalid_policy_number` | RECOMMEND_REJECTION / INR 0.0 (96.31s, match=True) | RECOMMEND_REJECTION / INR 0.0 (105.84s, match=True) |
| `CLM-0198` | `incorrect_bill_totals` | RECOMMEND_ESCALATION / INR 0.0 (103.04s, match=True) | RECOMMEND_ESCALATION / INR 0.0 (140.85s, match=True) |
| `CLM-0200` | `missing_claim_form` | RECOMMEND_REQUEST_DOCUMENTS / INR 0.0 (65.96s, match=True) | RECOMMEND_REQUEST_DOCUMENTS / INR 0.0 (126.67s, match=True) |
| `CLM-0205` | `suspicious_claim_patterns` | RECOMMEND_ESCALATION / INR 0.0 (122.5s, match=True) | RECOMMEND_ESCALATION / INR 0.0 (178.04s, match=True) |

## 16 GB Unified Memory Resource Probe
- Total system RAM: `16.0 GB` | Idle available: `8.16 GB`
- `glm-ocr:latest` alone: available `3.96 GB` (`used=75.3%`)
- `glm-ocr` unload (`keep_alive=0`): `0.0s`
- `qwen3:8b` alone: available `1.78 GB` (`used=88.8%`)
- Both co-resident: available `1.04 GB` (`used=93.5%`), `ollama ps`:

```text
NAME              ID              SIZE      PROCESSOR    CONTEXT    RUNNER      UNTIL               
qwen3:8b          500a1f067a9f    5.9 GB    100% GPU     6144       llamacpp    14 minutes from now    
glm-ocr:latest    89d735dd9c07    2.1 GB    100% GPU     8192       llamacpp    4 minutes from now
```

