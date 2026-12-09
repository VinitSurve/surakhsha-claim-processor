"""Deterministic failure-category fallback policies and local Ollama memory safeguards."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import urllib.request
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable

from suraksha_claim_processor.llm.providers.errors import (
    OutcomeCertainty,
    ProviderErrorCategory,
    classify_outcome_certainty,
)

# Conservative MacBook Air M5 baseline safeguards (restored 6.50 GB Ollama RSS ceiling)
MAC_PRELOAD_MIN_RAM_GB = 5.00
MAC_RUNTIME_MIN_RAM_GB = 1.25
MAC_MAX_SWAP_USED_GB = 10.00
MAC_MAX_OLLAMA_TOTAL_RSS_GB = 6.50
MAC_MIN_SYS_MEMORY_FREE_PCT = 15
MAC_CRITICAL_VM_PRESSURE_LEVEL = 4
MAC_MIN_DISK_FREE_GB = 10.00


class FallbackAction(str, Enum):
    """Deterministic action decided after a provider or credential failure."""

    ROTATE_KEY_OR_FAILOVER = "rotate_key_or_failover"
    SWITCH_DOMAIN_OR_FAILOVER = "switch_domain_or_failover"
    FAILOVER_PROVIDER = "failover_provider"
    STOP = "stop"


@dataclass(frozen=True)
class FallbackDecision:
    """Explicit state updates and next step derived from a normalized failure category."""

    action: FallbackAction
    category: ProviderErrorCategory
    quarantine_credential: bool
    cooldown_credential: bool
    cooldown_quota_domain: bool
    mark_route_invalid_model: bool
    should_retry_other_key: bool
    should_failover_provider: bool
    reason: str
    outcome_certainty: OutcomeCertainty = OutcomeCertainty.DEFINITIVE_FAILURE


_LEGACY_OLLAMA_CATEGORY_MAP: dict[str, ProviderErrorCategory] = {
    "ollama_unavailable": ProviderErrorCategory.TRANSIENT_SERVER_ERROR,
    "model_unavailable": ProviderErrorCategory.INVALID_MODEL,
    "http_error": ProviderErrorCategory.TRANSIENT_SERVER_ERROR,
    "malformed_transport_json": ProviderErrorCategory.TRANSIENT_SERVER_ERROR,
    "timeout": ProviderErrorCategory.NETWORK_TIMEOUT,
    "empty_response": ProviderErrorCategory.INVALID_JSON,
    "malformed_json": ProviderErrorCategory.INVALID_JSON,
    "schema_validation_failed": ProviderErrorCategory.SCHEMA_VALIDATION_ERROR,
    "unexpected_error": ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR,
}


def normalize_error_category(error_type: str | ProviderErrorCategory | None) -> ProviderErrorCategory:
    """Map both new normalized categories and legacy OllamaClient error strings deterministically."""
    if isinstance(error_type, ProviderErrorCategory):
        return error_type
    if not isinstance(error_type, str) or not error_type.strip():
        return ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR
    cleaned = error_type.strip()
    try:
        return ProviderErrorCategory(cleaned)
    except ValueError:
        pass
    try:
        return ProviderErrorCategory(cleaned.upper())
    except ValueError:
        pass
    return _LEGACY_OLLAMA_CATEGORY_MAP.get(cleaned.lower(), ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR)


def normalize_outcome_certainty(
    outcome_certainty: str | OutcomeCertainty | None,
    *,
    category: ProviderErrorCategory,
    message: str = "",
) -> OutcomeCertainty:
    """Resolve an explicit OutcomeCertainty or infer it safely from category and message."""
    if isinstance(outcome_certainty, OutcomeCertainty):
        return outcome_certainty
    if isinstance(outcome_certainty, str) and outcome_certainty.strip():
        cleaned = outcome_certainty.strip().upper()
        try:
            return OutcomeCertainty(cleaned)
        except ValueError:
            pass
    return classify_outcome_certainty(None, category=category, message=message)


def evaluate_failure_policy(
    error_type: str | ProviderErrorCategory | None,
    *,
    outcome_certainty: str | OutcomeCertainty | None = None,
    error_message: str = "",
    allow_ambiguous_failover: bool = False,
) -> FallbackDecision:
    """Map a normalized failure category and outcome certainty to deterministic failover policy.

    When a request fails with an AMBIGUOUS_OUTCOME (for instance a read/dispatch timeout
    where the remote API may have started or completed billing/execution), automatic key
    rotation and cross-provider failover are blocked unless ``allow_ambiguous_failover=True``.
    """
    cat = normalize_error_category(error_type)
    certainty = normalize_outcome_certainty(outcome_certainty, category=cat, message=error_message)

    if certainty == OutcomeCertainty.AMBIGUOUS_OUTCOME and not allow_ambiguous_failover:
        return FallbackDecision(
            action=FallbackAction.STOP,
            category=cat,
            quarantine_credential=False,
            cooldown_credential=False,
            cooldown_quota_domain=False,
            mark_route_invalid_model=False,
            should_retry_other_key=False,
            should_failover_provider=False,
            reason=f"ambiguous_{cat.value.lower()}_failover_blocked",
            outcome_certainty=certainty,
        )

    if cat == ProviderErrorCategory.AUTH_ERROR:
        return FallbackDecision(
            action=FallbackAction.ROTATE_KEY_OR_FAILOVER,
            category=cat,
            quarantine_credential=True,
            cooldown_credential=False,
            cooldown_quota_domain=False,
            mark_route_invalid_model=False,
            should_retry_other_key=True,
            should_failover_provider=True,
            reason="auth_error_quarantine_and_try_next",
            outcome_certainty=certainty,
        )

    if cat == ProviderErrorCategory.RATE_LIMIT:
        return FallbackDecision(
            action=FallbackAction.ROTATE_KEY_OR_FAILOVER,
            category=cat,
            quarantine_credential=False,
            cooldown_credential=True,
            cooldown_quota_domain=False,
            mark_route_invalid_model=False,
            should_retry_other_key=True,
            should_failover_provider=True,
            reason="rate_limit_cooldown_and_try_next",
            outcome_certainty=certainty,
        )

    if cat == ProviderErrorCategory.QUOTA_EXHAUSTED:
        return FallbackDecision(
            action=FallbackAction.SWITCH_DOMAIN_OR_FAILOVER,
            category=cat,
            quarantine_credential=False,
            cooldown_credential=False,
            cooldown_quota_domain=True,
            mark_route_invalid_model=False,
            should_retry_other_key=True,
            should_failover_provider=True,
            reason="quota_domain_exhausted_switch_domain_or_provider",
            outcome_certainty=certainty,
        )

    if cat == ProviderErrorCategory.TRANSIENT_SERVER_ERROR:
        return FallbackDecision(
            action=FallbackAction.FAILOVER_PROVIDER,
            category=cat,
            quarantine_credential=False,
            cooldown_credential=False,
            cooldown_quota_domain=False,
            mark_route_invalid_model=False,
            should_retry_other_key=False,
            should_failover_provider=True,
            reason="transient_server_error_provider_failover",
            outcome_certainty=certainty,
        )

    if cat == ProviderErrorCategory.NETWORK_TIMEOUT:
        return FallbackDecision(
            action=FallbackAction.FAILOVER_PROVIDER,
            category=cat,
            quarantine_credential=False,
            cooldown_credential=False,
            cooldown_quota_domain=False,
            mark_route_invalid_model=False,
            should_retry_other_key=False,
            should_failover_provider=True,
            reason="network_timeout_provider_failover",
            outcome_certainty=certainty,
        )

    if cat == ProviderErrorCategory.INVALID_MODEL:
        return FallbackDecision(
            action=FallbackAction.FAILOVER_PROVIDER,
            category=cat,
            quarantine_credential=False,
            cooldown_credential=False,
            cooldown_quota_domain=False,
            mark_route_invalid_model=True,
            should_retry_other_key=False,
            should_failover_provider=True,
            reason="invalid_model_route_disabled_failover",
            outcome_certainty=certainty,
        )

    if cat in (
        ProviderErrorCategory.INVALID_REQUEST,
        ProviderErrorCategory.INVALID_JSON,
        ProviderErrorCategory.SCHEMA_VALIDATION_ERROR,
    ):
        return FallbackDecision(
            action=FallbackAction.STOP,
            category=cat,
            quarantine_credential=False,
            cooldown_credential=False,
            cooldown_quota_domain=False,
            mark_route_invalid_model=False,
            should_retry_other_key=False,
            should_failover_provider=False,
            reason=f"terminal_{cat.value.lower()}_no_failover",
            outcome_certainty=certainty,
        )

    return FallbackDecision(
        action=FallbackAction.FAILOVER_PROVIDER,
        category=cat,
        quarantine_credential=False,
        cooldown_credential=False,
        cooldown_quota_domain=False,
        mark_route_invalid_model=False,
        should_retry_other_key=False,
        should_failover_provider=True,
        reason="conservative_unknown_error_provider_failover",
        outcome_certainty=certainty,
    )


@dataclass(frozen=True)
class MacMemoryCheckResult:
    """Structured outcome from conservative local Ollama host memory verification."""

    ok: bool
    is_preload: bool
    breaches: tuple[str, ...] = ()
    telemetry: dict[str, Any] | None = None


def _classify_ollama_rss(proc_rows: list[dict[str, Any]], *, model_loaded: bool) -> dict[str, Any]:
    """Sum deduplicated Ollama GUI, server daemon, and runner child RSS without double-counting PIDs."""
    by_pid = {int(r["pid"]): r for r in proc_rows if r.get("pid") is not None}
    gui_pids: set[int] = set()
    server_pids: set[int] = set()

    for pid, r in by_pid.items():
        name = str(r.get("name") or "")
        exe = str(r.get("exe") or "")
        cmd_list = [str(x) for x in (r.get("cmdline") or [])]
        exe_base = os.path.basename(exe).lower() if exe else name.lower()
        in_ollama_app = "/ollama.app/" in exe.lower() or exe_base in ("ollama", "llama-server", "ollama_llama_server")
        if not in_ollama_app:
            continue
        if exe_base == "ollama" and ("--fast-startup" in cmd_list or "/Contents/MacOS/Ollama" in exe):
            gui_pids.add(pid)
        elif exe_base == "ollama" and len(cmd_list) >= 2 and cmd_list[1] == "serve":
            server_pids.add(pid)

    runner_pids: set[int] = set()
    frontier = set(server_pids)
    seen_tree = set(server_pids) | set(gui_pids)
    while frontier:
        next_frontier: set[int] = set()
        for pid, r in by_pid.items():
            if pid in seen_tree:
                continue
            if int(r.get("ppid") or -1) in frontier:
                runner_pids.add(pid)
                seen_tree.add(pid)
                next_frontier.add(pid)
        frontier = next_frontier

    for pid, r in by_pid.items():
        if pid in seen_tree:
            continue
        exe = str(r.get("exe") or "")
        name = str(r.get("name") or "")
        cmd_list = [str(x) for x in (r.get("cmdline") or [])]
        exe_base = os.path.basename(exe).lower() if exe else name.lower()
        is_runner_bin = exe_base in ("llama-server", "ollama_llama_server")
        is_runner_subcmd = exe_base == "ollama" and len(cmd_list) >= 2 and cmd_list[1] in ("runner", "run")
        if is_runner_bin or is_runner_subcmd:
            runner_pids.add(pid)
            seen_tree.add(pid)

    def _sum_rss_gb(pids: set[int]) -> float:
        return round(sum(int(by_pid[p].get("rss_bytes") or 0) for p in pids) / (1024**3), 4)

    parent_rss_gb = _sum_rss_gb(server_pids)
    gui_rss_gb = _sum_rss_gb(gui_pids)
    runner_found = len(runner_pids) > 0
    if model_loaded and not runner_found:
        return {
            "ollama_gui_rss_gb": gui_rss_gb,
            "ollama_parent_rss_gb": parent_rss_gb,
            "ollama_runner_rss_gb": None,
            "runner_rss_identified": False,
            "ollama_total_rss_gb": None,
        }
    runner_rss_gb = _sum_rss_gb(runner_pids)
    return {
        "ollama_gui_rss_gb": gui_rss_gb,
        "ollama_parent_rss_gb": parent_rss_gb,
        "ollama_runner_rss_gb": runner_rss_gb,
        "runner_rss_identified": True,
        "ollama_total_rss_gb": round(parent_rss_gb + gui_rss_gb + runner_rss_gb, 4),
    }


def _default_ps_fetcher(base_url: str) -> dict[str, Any]:
    with urllib.request.urlopen(f"{base_url.rstrip('/')}/api/ps", timeout=2.0) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Unexpected /api/ps payload type: {type(payload).__name__}")
    return payload


def evaluate_local_ollama_memory(
    adapter: Any,
    *,
    platform_system: str | None = None,
    ps_fetcher: Callable[[str], dict[str, Any]] | None = None,
    psutil_module: Any = None,
    cmd_runner: Callable[..., str] | None = None,
    disk_usage_fn: Callable[[str], Any] | None = None,
) -> MacMemoryCheckResult:
    """Check macOS memory safeguards before permitting Ollama model load or inference."""
    sys_name = platform_system if platform_system is not None else platform.system()
    if sys_name != "Darwin":
        return MacMemoryCheckResult(ok=True, is_preload=False, breaches=(), telemetry={"platform": sys_name})

    config = getattr(adapter, "config", None)
    base_url = str(getattr(config, "base_url", "http://localhost:11434"))
    target_model = str(getattr(config, "model", "qwen3:8b"))

    breaches: list[str] = []
    model_loaded = False
    fetch_ps = ps_fetcher or _default_ps_fetcher
    try:
        ps_data = fetch_ps(base_url)
        loaded_names = [str(m.get("name") or "") for m in (ps_data.get("models") or [])]
        model_loaded = any(name == target_model or name.startswith(target_model) for name in loaded_names)
    except Exception as exc:
        return MacMemoryCheckResult(
            ok=False,
            is_preload=True,
            breaches=(f"telemetry_failure: ollama /api/ps check failed ({type(exc).__name__})",),
        )

    is_preload = not model_loaded

    ram_available_gb: float | None = None
    swap_used_gb: float | None = None
    sys_free_pct: int | None = None
    vm_pressure: int | None = None
    ollama_rss_gb: float | None = None
    ollama_gui_rss_gb: float | None = None
    ollama_parent_rss_gb: float | None = None
    ollama_runner_rss_gb: float | None = None
    runner_rss_identified = False
    disk_free_gb: float | None = None

    try:
        ps_mod = psutil_module
        if ps_mod is None:
            import psutil as ps_mod

        ram_available_gb = round(float(ps_mod.virtual_memory().available) / (1024**3), 3)
        proc_rows: list[dict[str, Any]] = []
        for proc in ps_mod.process_iter(attrs=["pid", "ppid", "name", "exe", "cmdline", "memory_info"]):
            info = proc.info if hasattr(proc, "info") else proc
            mi = info.get("memory_info")
            proc_rows.append(
                {
                    "pid": info.get("pid"),
                    "ppid": info.get("ppid"),
                    "name": info.get("name"),
                    "exe": info.get("exe"),
                    "cmdline": info.get("cmdline") or [],
                    "rss_bytes": int(mi.rss) if mi is not None else int(info.get("rss_bytes") or 0),
                }
            )
        rss_info = _classify_ollama_rss(proc_rows, model_loaded=model_loaded)
        ollama_gui_rss_gb = rss_info["ollama_gui_rss_gb"]
        ollama_parent_rss_gb = rss_info["ollama_parent_rss_gb"]
        ollama_runner_rss_gb = rss_info["ollama_runner_rss_gb"]
        runner_rss_identified = bool(rss_info["runner_rss_identified"])
        ollama_rss_gb = rss_info["ollama_total_rss_gb"]
        if model_loaded and not runner_rss_identified:
            breaches.append("telemetry_failure: ollama runner RSS unidentified while model loaded")
    except Exception as exc:
        breaches.append(f"telemetry_failure: psutil unavailable ({type(exc).__name__})")

    run_cmd = cmd_runner or (lambda args, **kw: subprocess.check_output(args, text=True, **kw))

    try:
        swap_out = run_cmd(["/usr/sbin/sysctl", "vm.swapusage"], timeout=2.0)
        m_used = re.search(r"used\s*=\s*([0-9.]+)([MG])", str(swap_out))
        if m_used:
            val = float(m_used.group(1))
            swap_used_gb = round(val if m_used.group(2) == "G" else val / 1024.0, 3)
        else:
            breaches.append("telemetry_failure: could not parse vm.swapusage")
    except Exception as exc:
        breaches.append(f"telemetry_failure: sysctl vm.swapusage failed ({type(exc).__name__})")

    try:
        mp_out = run_cmd(["/usr/bin/memory_pressure"], timeout=2.0)
        m_free = re.search(r"System-wide memory free percentage:\s*(\d+)%", str(mp_out))
        if m_free:
            sys_free_pct = int(m_free.group(1))
        else:
            breaches.append("telemetry_failure: memory_pressure free percentage line missing")
    except Exception as exc:
        breaches.append(f"telemetry_failure: memory_pressure failed ({type(exc).__name__})")

    try:
        vp_out = run_cmd(["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"], timeout=2.0)
        vm_pressure = int(str(vp_out).strip())
    except Exception as exc:
        breaches.append(f"telemetry_failure: kern.memorystatus_vm_pressure_level failed ({type(exc).__name__})")

    try:
        du_fn = disk_usage_fn or shutil.disk_usage
        disk_free_gb = round(float(du_fn("/").free) / (1024**3), 2)
    except Exception as exc:
        breaches.append(f"telemetry_failure: disk_usage failed ({type(exc).__name__})")

    if ram_available_gb is None:
        breaches.append("telemetry_failure: ram_available_gb unavailable")
    if swap_used_gb is None:
        breaches.append("telemetry_failure: swap_used_gb unavailable")
    if ollama_rss_gb is None and not (model_loaded and not runner_rss_identified):
        breaches.append("telemetry_failure: ollama_total_rss_gb unavailable")
    if sys_free_pct is None and not any("memory_pressure" in b for b in breaches):
        breaches.append("telemetry_failure: sys_memory_free_pct unavailable")
    if vm_pressure is None:
        breaches.append("telemetry_failure: vm_pressure_level unavailable")
    if disk_free_gb is None:
        breaches.append("telemetry_failure: disk_free_gb unavailable")

    min_ram = MAC_PRELOAD_MIN_RAM_GB if is_preload else MAC_RUNTIME_MIN_RAM_GB
    if ram_available_gb is not None and ram_available_gb < min_ram:
        breaches.append(f"ram_available_gb={ram_available_gb:.3f} < {min_ram:.2f} GB")
    if swap_used_gb is not None and swap_used_gb > MAC_MAX_SWAP_USED_GB:
        breaches.append(f"swap_used_gb={swap_used_gb:.3f} > {MAC_MAX_SWAP_USED_GB:.2f} GB")
    if ollama_rss_gb is not None and ollama_rss_gb > MAC_MAX_OLLAMA_TOTAL_RSS_GB:
        breaches.append(f"ollama_total_rss_gb={ollama_rss_gb:.3f} > {MAC_MAX_OLLAMA_TOTAL_RSS_GB:.2f} GB")
    if sys_free_pct is not None and sys_free_pct < MAC_MIN_SYS_MEMORY_FREE_PCT:
        breaches.append(f"sys_memory_free_pct={sys_free_pct}% < {MAC_MIN_SYS_MEMORY_FREE_PCT}%")
    if vm_pressure is not None and vm_pressure >= MAC_CRITICAL_VM_PRESSURE_LEVEL:
        breaches.append(f"vm_pressure_level={vm_pressure} >= {MAC_CRITICAL_VM_PRESSURE_LEVEL}")
    if disk_free_gb is not None and disk_free_gb < MAC_MIN_DISK_FREE_GB:
        breaches.append(f"disk_free_gb={disk_free_gb:.2f} < {MAC_MIN_DISK_FREE_GB:.2f} GB")

    return MacMemoryCheckResult(
        ok=len(breaches) == 0,
        is_preload=is_preload,
        breaches=tuple(breaches),
        telemetry={
            "ram_available_gb": ram_available_gb,
            "swap_used_gb": swap_used_gb,
            "ollama_gui_rss_gb": ollama_gui_rss_gb,
            "ollama_parent_rss_gb": ollama_parent_rss_gb,
            "ollama_runner_rss_gb": ollama_runner_rss_gb,
            "runner_rss_identified": runner_rss_identified,
            "ollama_total_rss_gb": ollama_rss_gb,
            "sys_memory_free_pct": sys_free_pct,
            "vm_pressure_level": vm_pressure,
            "disk_free_gb": disk_free_gb,
            "model_loaded": model_loaded,
        },
    )
