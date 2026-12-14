# API Cost & Token Usage Report (`Section 11`)

Machine-readable file: [api_cost_report.json](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/data/synthetic/expanded/reports/api_cost_report.json).

| Metric | Value | Notes |
|---|---:|---|
| New Synthetic Claims Generated | `2,250` | `9` deterministic batches (`BATCH-01`–`BATCH-09`) |
| Groq API Calls Made | `0` | Existing `6` Keychain Groq accounts left completely untouched |
| Gemini API Calls Made | `0` | Zero external cloud generation calls needed |
| Prompt Tokens Consumed | `0` | `100%` local deterministic Python generation |
| Completion Tokens Consumed | `0` | Zero hallucinated financials or schema failures |
| Actual Cloud API Cost (`USD`) | **`$0.00`** | Strictly offline & reproducible by seed (`20261214`) |
| Avoided LLM Synthesis Cost (`USD`, est.) | `~$10.12` | Calculated vs naive LLM generation (`2,250 × ~$0.0045/claim`) |

## Rationale

Following Section 11 cost-optimization rules:
1. Structured claim objects, policy combinations, `Decimal` ground-truth payout calculations, itemized bills, ReportLab PDF rendering, and Pillow/PyMuPDF scan degradations are 100% deterministic in local Python ([build_expanded_dataset.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/build_expanded_dataset.py)).
2. Planner and bounded replanning evaluations ([evaluate_expanded_dataset.py](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/scripts/evaluate_expanded_dataset.py)) use an offline deterministic `StructuredJsonClient` stub (`_ControlledTestLLMClient`) to simulate invalid schema responses, 30s timeouts, HTTP 503 unavailability, selective replanning, and the `max_replans=2` halt at zero token cost and zero rate-limit exposure.
