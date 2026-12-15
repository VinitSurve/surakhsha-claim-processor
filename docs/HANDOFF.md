# Engineering & Presentation Handoff — Suraksha Claim Processor

**GitHub Repository:** `https://github.com/VinitSurve/surakhsha-claim-processor` (`main`)  
**Canonical Metrics Source:** [PROJECT_METRICS_SOURCE_OF_TRUTH.md](file:///Users/vinit/Vinit/ITM/Agent%20AI%20Foundations/Major%20Project/suraksha-claim-processor/reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md)

---

## 1. Quick Start & Safe Execution Commands

> [!IMPORTANT]
> Always invoke `uv run --all-extras` (or `--no-sync`) so `[dashboard]`, `[cloud]`, and `[ml]` packages remain active in `.venv`.

```bash
# 1. Streamlit interactive workbench (Overview + C-7781 Deterministic / Groq / Hybrid / Ollama)
uv run --all-extras streamlit run scripts/streamlit_app.py

# 2. Built-in loopback HTTP demonstrator (http://127.0.0.1:8765)
uv run --all-extras python scripts/demo_ui.py --host 127.0.0.1 --port 8765

# 3. CLI end-to-end deterministic run on C-7781 (INR 1,03,000 -> INR 63,000.00 provisional)
uv run --all-extras python scripts/process_claim.py --claim-id C-7781

# 4. Package CLI subcommands (process | cost | scenarios | serve)
uv run --all-extras suraksha-claim-processor scenarios

# 5. Dataset & reference integrity validators (all 4)
uv run --all-extras python scripts/validate_dataset.py
uv run --all-extras python scripts/validate_expanded_dataset.py
uv run --all-extras python scripts/validate_real_dataset.py
uv run --all-extras python scripts/validate_real_indian_audit.py
```

---

## 2. Current Verified Project State

| Area | Verified Current Status |
|---|---|
| **Expanded Benchmark (`2,500` claims)** | `2,500` unique claims (`250` preserved + `2,250` new), `15,985` synthetic PDFs, `41` scenarios, splits `1,750/375/375` (`0` leaks); post-fix deterministic pipeline: `99.68%` policy, `99.68%` medical, `0.8682` Fraud Macro-F1, `0.9669` Fraud Binary F1, `96.24%` payout exact (`₹3,110.10` MAE), `94.72%` E2E (`97.60%` on `existing_250`), `9/9` replanning + `6/6` negative DAG tests pass |
| **Separate Groq `299`-Claim Validation Benchmark** | `299` `validation` claims (`held_out_test=0` untouched): `openai/gpt-oss-120b` `100%` schema valid, `99.27%` readable 14-field accuracy (`89.83%` exact vs `95.76%` det.), `91.53%` (`54/59`) null preservation (vs `20.34%` det.), `0` ungrounded hallucinations, `$0.579246` est. cost (`summary_metrics.json`) |
| **Interactive Streamlit Stage-1 Integration** | `groq_service.py` + `AgentOrchestrator` + `streamlit_app.py` execute live Groq (`openai/gpt-oss-120b` / `openai/gpt-oss-20b`) or `hybrid` Stage-1 extraction via macOS Keychain (`suraksha.llm.groq`), keeping `TASK-002..005` deterministic; blanket offline extraction replacement remains disabled |
| **OCR (`189` pages) & Phase 3 (`56` cases)** | Tesseract `445.51 ms/pg` (`0.9706` key recall) vs GLM-OCR `19,614.61 ms/pg` (`0.2242` CER); Phase 3 Track A `38/56`, Track B `38/56`, B-full `36/56`, Counterfactual C `54/56` (`100%` payout, same-oracle replay disclosed) |
| **Auxiliary Non-Indian / Reference Datasets** | `1,000` de-identified US CMS 2008 records (`700/150/150`, `0` PDFs) + `17` Indian regulatory/FHIR/Ombudsman files (`449` Ombudsman narratives, `0` public cashless PDF packets) |
| **Credentials & Security** | Zero secrets committed; Keypool strictly excluded (`0` imports/refs); cloud calls use native macOS Keychain (`suraksha.llm.gemini`, `suraksha.llm.groq`) under fail-closed `CloudPrivacyPolicy` (`sensitive_local_only()` default) |
| **Deliverables & Tests** | Updated `README.md`, `docs/*`, `reports/PROJECT_METRICS_SOURCE_OF_TRUTH.md`, `reports/viva-preparation/` PDFs/PPTX/charts, and `23` offline test modules + `4` validators |

---

## 3. Do-Not-Cross Guardrails

1. **Never overwrite primary artifacts or `held_out_test`:** Keep `data/synthetic/expanded/ground_truth/` (`held_out_test` `375` claims) strictly out of prompt tuning/training.
2. **Never commit raw API keys, aliases, Keychain exports, raw `299` cache/shards (`reports/groq_extraction_eval/cache/`, `validation_299_results.json`), or local Phase 3 checkpoints.**
3. **Never claim Keypool integration, autonomy (`final_decision != None`), model fine-tuning (`[ml]` = baselines only), or real-world clinical validation.**
