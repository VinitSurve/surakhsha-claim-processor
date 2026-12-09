# OCR Benchmark: Tesseract vs GLM-OCR (`glm-ocr:latest`)

- **Evaluated OCR Splits:** `['case_study', 'test', 'validation']` (189 scanned PDFs per backend)
- **Model audited:** `glm-ocr:latest` (`dpi=150`, `num_ctx=8192`, `preprocess_scan=True`)

## Ground-Truth & Measurement Limitations
- Synthetic ground truth (`reference_text`) puts some label-value pairs across two lines (`Label:\nValue`), whereas GLM-OCR sometimes keeps `Label: Value` on one line (`compute_cer_wer` normalizes whitespace so line breaks do not penalize CER/WER, while skipped header banners or em-dashes still count honestly toward CER/WER).
- For `obscured_amounts_scan` (`has_intentionally_unreadable_fields=True`), `reference_text` still contains the underlying un-obscured template numbers; therefore CER/WER is measured strictly on legible scans and obscured scans are evaluated separately for safe missing/null detection without hallucination.
- `glm-ocr:latest` via Ollama `/api/chat` returns `logprobs: False` and no per-word confidence scores (`ocr_confidence=None`).

## Side-by-Side OCR Metrics (Identical Scanned PDFs)

| Metric | Tesseract | GLM-OCR (`glm-ocr:latest`) |
|---|---:|---:|
| Scanned documents evaluated | 189 | 189 |
| Scanned pages evaluated | 189 | 189 |
| Failure rate | 0.0 | 0.0 |
| Scan doc classification accuracy | 1.0 | 1.0 |
| Mean CER (readable scans) | 0.2646 | 0.2242 |
| Median CER (readable scans) | 0.2427 | 0.2008 |
| Mean WER (readable scans) | 0.3346 | 0.2955 |
| Median WER (readable scans) | 0.3163 | 0.2645 |
| Key-token recall (readable scans) | 0.9706 | 0.9037 |
| Financial field extraction accuracy | 0.9816 | 1.0 |
| All monitored fields accuracy | 0.9907 | 0.9294 |
| Missing-field rate (readable scans) | 0.0074 | 0.0706 |
| Obscured-field safe null rate | 1.0 | 1.0 |
| Mean runtime per page (ms) | 445.51 | 19614.61 |
| p95 runtime per page (ms) | 603.6 | 25649.35 |
| Total OCR time (s) | 84.2 | 3707.16 |
| Peak Python RSS (MB) | 575.81 | 338.17 |

## Per-Scan-Profile Breakdown

| Backend | Scan Profile | Docs | Mean CER | Mean WER | Key Token Recall | Field Acc | Mean ms/doc |
|---|---|---:|---:|---:|---:|---:|---:|
| `tesseract` | `clean_scan` | 40 | 0.2474 | 0.3165 | 0.975 | 0.9919 | 446.34 |
| `tesseract` | `faint_text_scan` | 35 | 0.2755 | 0.3423 | 0.969 | 0.9948 | 408.37 |
| `tesseract` | `low_res_scan` | 41 | 0.2463 | 0.3162 | 0.9797 | 0.9915 | 417.18 |
| `tesseract` | `noisy_blurred_scan` | 44 | 0.2752 | 0.3463 | 0.9545 | 0.9852 | 509.51 |
| `tesseract` | `skewed_scan` | 27 | 0.2868 | 0.3605 | 0.9784 | 0.9924 | 427.43 |
| `glm_ocr` | `clean_scan` | 40 | 0.2254 | 0.3059 | 0.8812 | 0.9113 | 20461.96 |
| `glm_ocr` | `faint_text_scan` | 35 | 0.2667 | 0.3535 | 0.8429 | 0.8639 | 18597.64 |
| `glm_ocr` | `low_res_scan` | 41 | 0.2005 | 0.2567 | 0.939 | 0.9576 | 19495.07 |
| `glm_ocr` | `noisy_blurred_scan` | 44 | 0.2135 | 0.2812 | 0.9034 | 0.941 | 19896.48 |
| `glm_ocr` | `skewed_scan` | 27 | 0.2209 | 0.2868 | 0.963 | 0.9847 | 19169.4 |
