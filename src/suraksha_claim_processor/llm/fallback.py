"""Deterministic failure-category fallback policies and local Ollama memory safeguards."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import urllib.request
from dataclasses import dataclass
from enum import Enum
from typing import Any

from suraksha_claim_processor.llm.providers.errors import ProviderErrorCategory

# Conservative MacBook Air M5 safeguards aligned with Phase 3 runtime telemetry checks
MAC_PRELOAD_MIN_RAM_GB = 5.00
MAC_RUNTIME_MIN_RAM_GB = 1.25
MAC_MAX_SWAP_USED_GB = 10.00
MAC_MAX_OLLAMA_TOTAL_RSS_GB = 7.00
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


def evaluate_failure_policy(error_type: str | ProviderErrorCategory | None) -> FallbackDecision:
    """Map a normalized failure category to its deterministic health, quota, and failover policy."""
    cat = normalize_error_category(error_type)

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
    )


@dataclass(frozen=True)
class MacMemoryCheckResult:
    """Structured outcome from conservative local Ollama host memory verification."""

    ok: bool
    is_preload: bool
    breaches: tuple[str, ...] = ()
    telemetry: dict[str, Any] | None = None


def evaluate_local_ollama_memory(adapter: Any) -> MacMemoryCheckResult:
    """Check macOS memory safeguards before permitting Ollama model load or inference."""
    if platform.system() != "Darwin":
        return MacMemoryCheckResult(ok=True, is_preload=False, breaches=(), telemetry={"platform": platform.system()})

    config = getattr(adapter, "config", None)
    base_url = getattr(config, "base_url", "http://localhost:11434")
    target_model = getattr(config, "model", "qwen3:8b")

    breaches: list[str] = []
    model_loaded = False
    try:
        with urllib.request.urlopen(f"{str(base_url).rstrip('/')}/api/ps", timeout=2.0) as resp:
            ps_data = json.loads(resp.read().decode("utf-8"))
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
    ollama_rss_gb = 0.0
    disk_free_gb: float | None = None

    try:
        import psutil

        ram_available_gb = round(psutil.virtual_memory().available / (1024**3), 3)
        for proc in psutil.process_iter(attrs=["name", "cmdline", "memory_info"]):
            name = str(proc.info.get("name") or "").lower()
            cmd = " ".join(proc.info.get("cmdline") or []).lower()
            if "ollama" in name or "ollama" in cmd:
                mem = proc.info.get("memory_info")
                if mem is not None:
                    ollama_rss_gb += float(mem.rss) / (1024**3)
        ollama_rss_gb = round(ollama_rss_gb, 3)
    except Exception as exc:
        breaches.append(f"telemetry_failure: psutil unavailable ({type(exc).__name__})")

    try:
        swap_out = subprocess.check_output(["/usr/sbin/sysctl", "vm.swapusage"], text=True, timeout=2.0)
        for part in swap_out.split():
            if part.startswith("used"):
                continue
        import re

        m_used = re.search(r"used\s*=\s*([0-9.]+)([MG])", swap_out)
        if m_used:
            val = float(m_used.group(1))
            swap_used_gb = round(val if m_used.group(2) == "G" else val / 1024.0, 3)
        else:
            breaches.append("telemetry_failure: could not parse vm.swapusage")
    except Exception as exc:
        breaches.append(f"telemetry_failure: sysctl vm.swapusage failed ({type(exc).__name__})")

    try:
        mp_out = subprocess.check_output(["/usr/bin/memory_pressure"], text=True, timeout=2.0)
        import re

        m_free = re.search(r"System-wide memory free percentage:\s*(\d+)%", mp_out)
        if m_free:
            sys_free_pct = int(m_free.group(1))
    except Exception as exc:
        breaches.append(f"telemetry_failure: memory_pressure failed ({type(exc).__name__})")

    try:
        vp_out = subprocess.check_output(["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"], text=True, timeout=2.0)
        vm_pressure = int(vp_out.strip())
    except Exception as exc:
        breaches.append(f"telemetry_failure: kern.memorystatus_vm_pressure_level failed ({type(exc).__name__})")

    try:
        disk_free_gb = round(shutil.disk_usage("/").free / (1024**3), 2)
    except Exception as exc:
        breaches.append(f"telemetry_failure: disk_usage failed ({type(exc).__name__})")

    min_ram = MAC_PRELOAD_MIN_RAM_GB if is_preload else MAC_RUNTIME_MIN_RAM_GB
    if ram_available_gb is not None and ram_available_gb < min_ram:
        breaches.append(f"ram_available_gb={ram_available_gb:.3f} < {min_ram:.2f} GB")
    if swap_used_gb is not None and swap_used_gb > MAC_MAX_SWAP_USED_GB:
        breaches.append(f"swap_used_gb={swap_used_gb:.3f} > {MAC_MAX_SWAP_USED_GB:.2f} GB")
    if ollama_rss_gb > MAC_MAX_OLLAMA_TOTAL_RSS_GB:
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
            "ollama_total_rss_gb": ollama_rss_gb,
            "sys_memory_free_pct": sys_free_pct,
            "vm_pressure_level": vm_pressure,
            "disk_free_gb": disk_free_gb,
            "model_loaded": model_loaded,
        },
    )
