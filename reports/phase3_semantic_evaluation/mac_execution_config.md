# Phase 3 Local MacBook Air M5 Execution Configuration

## Target Hardware & Model Runtime
- **Host:** MacBook Air (Apple M5, 16 GB unified memory, macOS arm64)
- **Backend:** Local Ollama (`http://localhost:11434`) serving `qwen3:8b` (`Q4_K_M`, 1 inference slot `-np 1`)
- **Controlled `OllamaConfig` (unchanged across Tracks B, B-full, C):**
  - `model`: `qwen3:8b`
  - `temperature`: `0.0`
  - `top_p`: `0.9`
  - `num_ctx`: `6144`
  - `num_predict`: `1024`
  - `think`: `false`
  - `timeout_seconds`: `45.0`
  - `max_technical_retries`: `1`
  - `keep_alive`: `"15m"`
  - `unload_models_between_stages`: `True` (GLM-OCR remains unloaded during Qwen runs)

## Two-Baseline Memory Safeguards (`scripts/run_phase3_semantic_eval.py`)
Memory telemetry separates GUI, `ollama serve` daemon, and the model runner PIDs without double-counting, failing closed if OS or `/api/ps` telemetry is unavailable (`telemetry_errors` or `None` readings abort cleanly).

- **Baseline A (Pre-load gate):** Requires `ram_available_gb >= 5.00 GB` before loading `qwen3:8b`.
- **Baseline B (Post-load reference):** Recorded after warming `qwen3:8b` with `num_ctx=6144` so runtime swap growth is measured relative to the loaded state.
- **Hard Stop Limits (checked pre-claim, post-claim, and post-load):**
  - Available RAM `< 1.25 GB`
  - Total swap used `> 10.00 GB`
  - Ollama deduplicated total RSS `> 7.00 GB` (`MAC_MAX_OLLAMA_TOTAL_RSS_GB = 7.00`)
  - System-wide memory free `< 15%`
  - macOS VM pressure level `>= 4`
  - Runtime swap growth `> 2.00 GB` above Baseline B
  - Disk free space `< 10.00 GB`
  - Sustained warning pressure: `vm_pressure_level == 2` AND `ram_available_gb < 1.50 GB` for `2` consecutive claim checks
- **Cleanup & Bounded Batches (`--max-cases`):** `unload_ollama_model` runs inside a `try ... finally:` guard on completion, safety stop, batch limit, or runtime exception. Track `B-full` completed all `56/56` claims using bounded `--max-cases 2` and final `--max-cases 1` batches with clean Ollama unloads between runs to prevent monotonic `llama-server` KV/Metal RSS accumulation across claims.

## Sequential Track B-full Scheduling Decision
Ollama loads `qwen3:8b` with one parallel slot (`-np 1`), whereas `AgentOrchestrator.process_claim` and the structured runner previously submitted `PolicyCheck`, `MedicalCodeCheck`, and `FraudAssessment` concurrently (`ThreadPoolExecutor(max_workers=3)`), causing HTTP request queueing against single-slot `llama-server` under a `45.0s` per-call timeout.

To measure semantic performance without altering production source modules under `src/`:
- **Track B (`qwen_planner_deterministic_executors`):** Unchanged (`max_workers=3` over deterministic downstream executors).
- **Track B-full (`qwen_full_agent_pipeline`):** Restricted in `scripts/run_phase3_semantic_eval.py` to `max_workers=1` (`_sequential_b_full_executor_scope()` for the 16 PDF-backed claims via `AgentOrchestrator.process_claim`, and `agent_workers=1` for the 40 structured claims).
- **Experimental parity preserved:** Prompts, JSON schemas, `OllamaConfig`, `timeout_seconds=45.0`, `max_technical_retries=1`, validation gates, and payout calculations are completely unchanged. Each B-full output records `fallback_audit.parallel_agent_scheduling` for transparency.

## Execution & Checkpoint Policy
- Single LLM track per invocation; concurrent `--tracks` combinations and execution without `--execute-llm` are blocked by CLI guards.
- Per-claim JSONL checkpoints (`track_<slug>_checkpoint.jsonl`) and hardware logs (`track_<slug>_hardware_log.jsonl`) flush and `fsync` after every claim; resume skips existing `case_id` records (`C-7781` preserved without duplication).
- Raw `.jsonl` logs, per-case dumps, checkpoints, and bulky assets remain local (`.gitignore`); only lightweight summaries and configuration docs are tracked in Git.
