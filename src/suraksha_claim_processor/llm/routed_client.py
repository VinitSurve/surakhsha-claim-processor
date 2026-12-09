"""Health-, quota-, and privacy-aware RoutedLLMClient implementing StructuredJsonClient."""

from __future__ import annotations

import contextvars
import copy
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from suraksha_claim_processor.llm.credentials.errors import CredentialReservationError
from suraksha_claim_processor.llm.credentials.health import FailureCategory, KeyHealthTracker
from suraksha_claim_processor.llm.credentials.manager import APIKeyManager
from suraksha_claim_processor.llm.credentials.quotas import QuotaDomainTracker
from suraksha_claim_processor.llm.credentials.reservation import CredentialReservationManager
from suraksha_claim_processor.llm.fallback import (
    FallbackAction,
    FallbackDecision,
    MacMemoryCheckResult,
    evaluate_failure_policy,
    evaluate_local_ollama_memory,
    normalize_error_category,
    normalize_outcome_certainty,
)
from suraksha_claim_processor.llm.privacy import (
    PrivacyRequestContext,
    evaluate_cloud_privacy,
)
from suraksha_claim_processor.llm.protocol import StructuredJsonClient
from suraksha_claim_processor.llm.providers.errors import (
    OutcomeCertainty,
    ProviderErrorCategory,
    sanitize_error_message,
)
from suraksha_claim_processor.llm.registry import ProviderRegistry
from suraksha_claim_processor.llm.routing import RouterConfig
from suraksha_claim_processor.llm.routing_telemetry import RoutingTelemetryRecorder

CLOUD_PROVIDERS: frozenset[str] = frozenset({"gemini", "groq"})


def _normalize_memory_result(raw: MacMemoryCheckResult | bool) -> MacMemoryCheckResult:
    if isinstance(raw, MacMemoryCheckResult):
        return raw
    if isinstance(raw, bool):
        return MacMemoryCheckResult(
            ok=raw,
            is_preload=True,
            breaches=() if raw else ("ollama_memory_safeguard_rejected",),
        )
    raise ValueError(f"Unsupported memory check result type: {type(raw).__name__}")


class RoutedLLMClient:
    """Provider-neutral client routing Gemini, Groq, and local Ollama cleanly under StructuredJsonClient."""

    def __init__(
        self,
        *,
        registry: ProviderRegistry,
        config: RouterConfig,
        key_manager: APIKeyManager | None = None,
        health_tracker: KeyHealthTracker | None = None,
        quota_tracker: QuotaDomainTracker | None = None,
        reservation_manager: CredentialReservationManager | None = None,
        default_privacy_context: PrivacyRequestContext | None = None,
        ollama_memory_guard: Callable[[Any], MacMemoryCheckResult | bool] | None = None,
        audit_log_path: str | Path | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.registry = registry
        self.config = config
        self.key_manager = key_manager
        self.health_tracker = health_tracker or KeyHealthTracker(clock=clock)
        self.quota_tracker = quota_tracker or QuotaDomainTracker(clock=clock)
        self.reservation_manager = reservation_manager or (
            CredentialReservationManager(
                self.key_manager,
                self.health_tracker,
                self.quota_tracker,
                clock=clock,
            )
            if self.key_manager is not None
            else None
        )
        self.default_privacy_context = (
            default_privacy_context or PrivacyRequestContext.sensitive_local_only()
        )
        self._scoped_privacy_var: contextvars.ContextVar[PrivacyRequestContext | None] = contextvars.ContextVar(
            f"suraksha_privacy_ctx_{id(self)}",
            default=None,
        )
        self._ollama_memory_guard = ollama_memory_guard or evaluate_local_ollama_memory
        self._audit = RoutingTelemetryRecorder(audit_log_path=audit_log_path)
        self._lock = threading.Lock()
        self._routed_call_logs: list[dict[str, Any]] = []
        self._unavailable_model_routes: set[tuple[str, str | None]] = set()

    def _resolve_allowed_credential_ids(self, provider: str, refs: tuple[str, ...]) -> list[str] | None:
        if not refs:
            return None
        if self.key_manager is None:
            return list(refs)
        resolved: list[str] = []
        for ref in refs:
            try:
                resolved.append(self.key_manager.get_credential_metadata(ref).credential_id)
            except Exception:
                try:
                    resolved.append(self.key_manager.get_credential_metadata(provider=provider, alias=ref).credential_id)
                except Exception:
                    resolved.append(ref)
        return resolved

    def _provider_has_credentials(self, provider: str, allowed_ids: list[str] | None) -> bool:
        if self.key_manager is None:
            return False
        creds = self.key_manager.list_credentials(provider, include_disabled=True)
        if allowed_ids is not None:
            allowed_set = set(allowed_ids)
            creds = [c for c in creds if c.credential_id in allowed_set]
        return len(creds) > 0

    def _update_trackers_for_failure(
        self,
        *,
        adapter: StructuredJsonClient | None,
        credential_id: str | None,
        quota_domain: str | None,
        error_category: ProviderErrorCategory,
        reason: str,
        decision: FallbackDecision | None = None,
    ) -> None:
        decision = decision or evaluate_failure_policy(
            error_category,
            error_message=reason,
            allow_ambiguous_failover=self.config.allow_ambiguous_failover,
        )
        if credential_id is not None:
            already_tracked_health = (
                adapter is not None and getattr(adapter, "_health_tracker", None) is self.health_tracker
            )
            already_tracked_quota = (
                adapter is not None and getattr(adapter, "_quota_tracker", None) is self.quota_tracker
            )
            if not already_tracked_health:
                if decision.quarantine_credential:
                    self.health_tracker.record_failure(credential_id, FailureCategory.AUTH_ERROR, reason=reason)
                elif decision.cooldown_credential:
                    self.health_tracker.record_failure(credential_id, FailureCategory.RATE_LIMIT, reason=reason)
                elif error_category == ProviderErrorCategory.QUOTA_EXHAUSTED:
                    self.health_tracker.record_failure(credential_id, FailureCategory.QUOTA_EXHAUSTED, reason=reason)
                elif error_category == ProviderErrorCategory.TRANSIENT_SERVER_ERROR:
                    self.health_tracker.record_failure(
                        credential_id, FailureCategory.TRANSIENT_SERVER_ERROR, reason=reason
                    )
                elif error_category == ProviderErrorCategory.NETWORK_TIMEOUT:
                    self.health_tracker.record_failure(credential_id, FailureCategory.NETWORK_TIMEOUT, reason=reason)
            if decision.cooldown_quota_domain and quota_domain and not already_tracked_quota:
                self.quota_tracker.mark_exhausted(quota_domain, reason=reason)

    def _record_success_health(
        self,
        *,
        adapter: StructuredJsonClient | None,
        credential_id: str | None,
    ) -> None:
        if credential_id is None:
            return
        if adapter is not None and getattr(adapter, "_health_tracker", None) is self.health_tracker:
            return
        self.health_tracker.record_success(credential_id)

    def check_availability(self, *, probe_providers: bool = False) -> dict[str, Any]:
        """Inspect registered provider status cleanly without triggering Ollama model loads."""
        providers_info: dict[str, Any] = {}
        any_reachable = False
        any_model_present = False
        for name in self.config.ordered_providers():
            route = self.config.get_route(name)
            if not self.registry.is_registered(name):
                providers_info[name] = {"registered": False, "enabled": route.enabled, "reachable": False}
                continue
            reg = self.registry.get(name)
            entry: dict[str, Any] = {
                "registered": True,
                "enabled": bool(reg.enabled and route.enabled),
                "model": route.model or reg.default_model,
            }
            if probe_providers and entry["enabled"]:
                if name == "ollama" and reg.adapter is not None:
                    avail = reg.adapter.check_availability()
                    entry.update(avail)
                    mem = _normalize_memory_result(self._ollama_memory_guard(reg.adapter))
                    entry["memory_safe"] = mem.ok
                    entry["memory_breaches"] = list(mem.breaches)
                    if avail.get("reachable") and avail.get("model_present") and mem.ok:
                        any_reachable = True
                        any_model_present = True
                elif reg.adapter is not None:
                    avail = reg.adapter.check_availability()
                    entry.update(avail)
                    if avail.get("reachable"):
                        any_reachable = True
                        if avail.get("model_present", True):
                            any_model_present = True
            else:
                if entry["enabled"]:
                    any_reachable = True
                    any_model_present = True
            providers_info[name] = entry

        return {
            "reachable": any_reachable,
            "model_present": any_model_present,
            "primary_provider": self.config.primary_provider,
            "probed": probe_providers,
            "providers": providers_info,
        }

    def get_call_logs(self) -> list[dict[str, Any]]:
        """Return deep copies of adapter and routed call logs cleanly without secrets."""
        with self._lock:
            return copy.deepcopy(self._routed_call_logs)

    def get_routing_events(self) -> list[dict[str, Any]]:
        """Return non-sensitive routing/privacy audit events separate from model outputs."""
        return self._audit.get_events()

    @contextmanager
    def scoped_privacy_context(self, context: PrivacyRequestContext) -> Iterator[None]:
        """Bind an explicit request privacy context cleanly across downstream agent calls."""
        token = self._scoped_privacy_var.set(context)
        try:
            yield
        finally:
            self._scoped_privacy_var.reset(token)

    def _append_call_log(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self._routed_call_logs.append(copy.deepcopy(entry))

    def _finalize_success(
        self,
        *,
        request_id: str,
        req_start: float,
        claim_id: str,
        agent_name: str,
        provider: str,
        model_used: str | None,
        credential_id: str | None,
        quota_domain: str | None,
        attempt_number: int,
        provider_attempts: int,
        duration_ms: float,
        privacy: Any,
        resp: dict[str, Any],
    ) -> dict[str, Any]:
        self._audit.record(
            request_id=request_id,
            claim_id=claim_id,
            agent_name=agent_name,
            selected_provider=provider,
            model=model_used,
            credential_id=credential_id,
            attempt_number=attempt_number,
            error_category=None,
            fallback_reason=None,
            quota_domain=quota_domain,
            duration_ms=duration_ms,
            final_provider=provider,
            success=True,
            privacy_decision=privacy.allowed,
            privacy_authorized_by=privacy.authorized_by,
            privacy_reason=privacy.reason,
            privacy_data_classification=privacy.data_classification.value,
            local_only_enforced=privacy.local_only_enforced,
        )
        enriched = dict(resp.get("telemetry") or {})
        enriched.update(
            {
                "request_id": request_id,
                "provider": provider,
                "final_provider": provider,
                "credential_id": credential_id,
                "quota_domain": quota_domain,
                "attempts": attempt_number,
                "provider_attempts": provider_attempts,
                "total_latency_ms": round((time.perf_counter() - req_start) * 1000.0, 2),
                "privacy_decision": privacy.to_dict(),
            }
        )
        self._append_call_log(
            {
                "request_id": request_id,
                "claim_id": claim_id,
                "agent_name": agent_name,
                "provider": provider,
                "credential_id": credential_id,
                "model": enriched.get("model", model_used),
                "schema_valid": True,
                "error_type": None,
                "latency_ms": enriched["total_latency_ms"],
                "prompt_eval_count": enriched.get("prompt_eval_count"),
                "eval_count": enriched.get("eval_count"),
            }
        )
        return {"ok": True, "data": resp["data"], "telemetry": enriched}

    @staticmethod
    def _classify_reservation_exhaustion(message: str) -> ProviderErrorCategory:
        lower = message.lower()
        if "quota_blocked=" in lower and "quota_blocked=0" not in lower:
            return ProviderErrorCategory.QUOTA_EXHAUSTED
        if ("cooldown=" in lower and "cooldown=0" not in lower) or ("busy=" in lower and "busy=0" not in lower):
            return ProviderErrorCategory.RATE_LIMIT
        return ProviderErrorCategory.AUTH_ERROR

    @staticmethod
    def _resolve_response_certainty(
        *,
        resp: dict[str, Any] | None,
        err_cat: ProviderErrorCategory,
        err_msg: str,
    ) -> OutcomeCertainty:
        raw_telem = (resp or {}).get("telemetry") or {}
        raw_val = raw_telem.get("outcome_certainty") if isinstance(raw_telem, dict) else None
        return normalize_outcome_certainty(raw_val, category=err_cat, message=err_msg)

    def _record_local_ollama_attempt(
        self,
        *,
        request_id: str,
        claim_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        attempt_number: int,
        adapter: StructuredJsonClient,
        route_model: str | None,
        privacy_allowed: bool,
        privacy_by: str | None,
        privacy_reason: str,
        privacy_data_classification: str,
        local_only_enforced: bool,
    ) -> tuple[bool, dict[str, Any] | None, ProviderErrorCategory, str]:
        t0 = time.perf_counter()
        avail = adapter.check_availability()
        if not avail.get("reachable") or not avail.get("model_present", True):
            err_cat = (
                ProviderErrorCategory.INVALID_MODEL
                if avail.get("reachable") and not avail.get("model_present", True)
                else ProviderErrorCategory.TRANSIENT_SERVER_ERROR
            )
            reason = sanitize_error_message(
                avail.get("error") or ("ollama_model_missing" if err_cat == ProviderErrorCategory.INVALID_MODEL else "ollama_unreachable")
            )
            dur = (time.perf_counter() - t0) * 1000.0
            self._audit.record(
                request_id=request_id,
                claim_id=claim_id,
                agent_name=agent_name,
                selected_provider="ollama",
                model=route_model or getattr(getattr(adapter, "config", None), "model", None),
                credential_id=None,
                attempt_number=attempt_number,
                error_category=err_cat.value,
                fallback_reason="ollama_unavailable",
                quota_domain=None,
                duration_ms=dur,
                final_provider=None,
                success=False,
                privacy_decision=privacy_allowed,
                privacy_authorized_by=privacy_by,
                privacy_reason=privacy_reason,
                privacy_data_classification=privacy_data_classification,
                local_only_enforced=local_only_enforced,
                outcome_certainty=OutcomeCertainty.DEFINITIVE_FAILURE.value,
            )
            return False, None, err_cat, reason

        mem_res = _normalize_memory_result(self._ollama_memory_guard(adapter))
        if not mem_res.ok:
            reason = "ollama_memory_safeguard_rejected: " + "; ".join(mem_res.breaches)
            dur = (time.perf_counter() - t0) * 1000.0
            self._audit.record(
                request_id=request_id,
                claim_id=claim_id,
                agent_name=agent_name,
                selected_provider="ollama",
                model=route_model or getattr(getattr(adapter, "config", None), "model", None),
                credential_id=None,
                attempt_number=attempt_number,
                error_category=ProviderErrorCategory.TRANSIENT_SERVER_ERROR.value,
                fallback_reason="ollama_memory_safeguard_rejected",
                quota_domain=None,
                duration_ms=dur,
                final_provider=None,
                success=False,
                privacy_decision=privacy_allowed,
                privacy_authorized_by=privacy_by,
                privacy_reason=privacy_reason,
                privacy_data_classification=privacy_data_classification,
                local_only_enforced=local_only_enforced,
                outcome_certainty=OutcomeCertainty.DEFINITIVE_FAILURE.value,
            )
            return False, None, ProviderErrorCategory.TRANSIENT_SERVER_ERROR, reason

        resp = adapter.chat_json(
            claim_id=claim_id,
            agent_name=agent_name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema=schema,
        )
        dur = (time.perf_counter() - t0) * 1000.0
        model_used = route_model or getattr(getattr(adapter, "config", None), "model", None)
        if resp.get("ok"):
            self._audit.record(
                request_id=request_id,
                claim_id=claim_id,
                agent_name=agent_name,
                selected_provider="ollama",
                model=model_used,
                credential_id=None,
                attempt_number=attempt_number,
                error_category=None,
                fallback_reason=None,
                quota_domain=None,
                duration_ms=dur,
                final_provider="ollama",
                success=True,
                privacy_decision=privacy_allowed,
                privacy_authorized_by=privacy_by,
                privacy_reason=privacy_reason,
                privacy_data_classification=privacy_data_classification,
                local_only_enforced=local_only_enforced,
            )
            return True, resp, ProviderErrorCategory.UNKNOWN_PROVIDER_ERROR, ""

        err_cat = normalize_error_category(resp.get("error_type"))
        err_msg = sanitize_error_message(str(resp.get("error_message") or "Ollama inference failed"))
        certainty = self._resolve_response_certainty(resp=resp, err_cat=err_cat, err_msg=err_msg)
        decision = evaluate_failure_policy(
            err_cat,
            outcome_certainty=certainty,
            error_message=err_msg,
            allow_ambiguous_failover=self.config.allow_ambiguous_failover,
        )
        self._audit.record(
            request_id=request_id,
            claim_id=claim_id,
            agent_name=agent_name,
            selected_provider="ollama",
            model=model_used,
            credential_id=None,
            attempt_number=attempt_number,
            error_category=err_cat.value,
            fallback_reason=decision.reason,
            quota_domain=None,
            duration_ms=dur,
            final_provider=None,
            success=False,
            privacy_decision=privacy_allowed,
            privacy_authorized_by=privacy_by,
            privacy_reason=privacy_reason,
            privacy_data_classification=privacy_data_classification,
            local_only_enforced=local_only_enforced,
            outcome_certainty=certainty.value,
        )
        return False, resp, err_cat, err_msg

    def chat_json(
        self,
        *,
        claim_id: str,
        agent_name: str,
        system_prompt: str,
        user_prompt: str,
        schema: dict[str, Any],
        privacy_context: PrivacyRequestContext | None = None,
    ) -> dict[str, Any]:
        """Route a structured JSON request cleanly respecting privacy, health, quotas, and bounds."""
        request_id = f"req-{uuid.uuid4().hex[:12]}"
        req_start = time.perf_counter()
        scoped_ctx = self._scoped_privacy_var.get()
        eff_privacy_ctx = (
            privacy_context
            if privacy_context is not None
            else (scoped_ctx if scoped_ctx is not None else self.default_privacy_context)
        )
        privacy = evaluate_cloud_privacy(self.config.privacy_policy, eff_privacy_ctx)

        ordered = self.config.ordered_providers()
        candidate_providers = [
            p for p in ordered if privacy.allowed or p not in CLOUD_PROVIDERS
        ]
        if not candidate_providers:
            total_ms = round((time.perf_counter() - req_start) * 1000.0, 2)
            self._audit.record(
                request_id=request_id,
                claim_id=claim_id,
                agent_name=agent_name,
                selected_provider=None,
                model=None,
                credential_id=None,
                attempt_number=0,
                error_category="CLOUD_PRIVACY_BLOCKED",
                fallback_reason=privacy.reason,
                quota_domain=None,
                duration_ms=total_ms,
                final_provider=None,
                success=False,
                privacy_decision=privacy.allowed,
                privacy_authorized_by=privacy.authorized_by,
                privacy_reason=privacy.reason,
                privacy_data_classification=privacy.data_classification.value,
                local_only_enforced=privacy.local_only_enforced,
            )
            err_msg = (
                f"Cloud routing blocked by privacy policy ({privacy.reason}) and no local Ollama fallback is configured."
            )
            telem = {
                "request_id": request_id,
                "provider": None,
                "final_provider": None,
                "claim_id": claim_id,
                "agent_name": agent_name,
                "attempts": 0,
                "provider_attempts": 0,
                "total_latency_ms": total_ms,
                "privacy_decision": privacy.to_dict(),
                "error_category": "CLOUD_PRIVACY_BLOCKED",
                "error_type": "CLOUD_PRIVACY_BLOCKED",
                "prompt_tokens": None,
                "completion_tokens": None,
                "total_tokens": None,
                "prompt_eval_count": None,
                "eval_count": None,
            }
            self._append_call_log(
                {
                    "request_id": request_id,
                    "claim_id": claim_id,
                    "agent_name": agent_name,
                    "provider": None,
                    "schema_valid": False,
                    "error_type": "CLOUD_PRIVACY_BLOCKED",
                    "error_message": err_msg,
                    "latency_ms": total_ms,
                    "prompt_eval_count": None,
                    "eval_count": None,
                }
            )
            return {
                "ok": False,
                "error_type": "CLOUD_PRIVACY_BLOCKED",
                "error_message": err_msg,
                "telemetry": telem,
            }

        provider_attempts = 0
        total_attempts = 0
        last_error_type = "PROVIDER_UNAVAILABLE"
        last_error_msg = "No eligible providers succeeded."
        provider_error_type: str | None = None
        provider_error_msg: str | None = None
        reservation_error_type: str | None = None
        reservation_error_msg: str | None = None
        last_provider: str | None = None
        last_outcome_certainty: str | None = None
        last_resp_telemetry: dict[str, Any] = {}

        for provider in candidate_providers:
            if provider_attempts >= self.config.max_provider_attempts:
                break
            if total_attempts >= self.config.max_total_attempts:
                break

            route = self.config.get_route(provider)
            if not route.enabled or not self.registry.is_registered(provider):
                continue
            reg = self.registry.get(provider)
            if not reg.enabled:
                continue

            model_target = route.model or reg.default_model or getattr(getattr(reg.adapter, "config", None), "model", None)
            with self._lock:
                route_bad_model = (provider, model_target) in self._unavailable_model_routes
            if route_bad_model:
                continue

            provider_attempts += 1

            # ------------------------------------------------------------------
            # Local Ollama execution path
            # ------------------------------------------------------------------
            if provider == "ollama":
                adapter = reg.adapter
                if adapter is None:
                    continue
                total_attempts += 1
                t_loc = time.perf_counter()
                ok, resp, err_cat, err_msg = self._record_local_ollama_attempt(
                    request_id=request_id,
                    claim_id=claim_id,
                    agent_name=agent_name,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    schema=schema,
                    attempt_number=total_attempts,
                    adapter=adapter,
                    route_model=model_target,
                    privacy_allowed=privacy.allowed,
                    privacy_by=privacy.authorized_by,
                    privacy_reason=privacy.reason,
                    privacy_data_classification=privacy.data_classification.value,
                    local_only_enforced=privacy.local_only_enforced,
                )
                if ok and resp is not None:
                    # Audit + call log without duplicating telemetry assembly
                    enriched = dict(resp.get("telemetry") or {})
                    enriched.update(
                        {
                            "request_id": request_id,
                            "provider": "ollama",
                            "final_provider": "ollama",
                            "credential_id": None,
                            "quota_domain": None,
                            "attempts": total_attempts,
                            "provider_attempts": provider_attempts,
                            "total_latency_ms": round((time.perf_counter() - req_start) * 1000.0, 2),
                            "privacy_decision": privacy.to_dict(),
                        }
                    )
                    self._append_call_log(
                        {
                            "request_id": request_id,
                            "claim_id": claim_id,
                            "agent_name": agent_name,
                            "provider": "ollama",
                            "model": model_target,
                            "schema_valid": True,
                            "error_type": None,
                            "latency_ms": enriched["total_latency_ms"],
                            "prompt_eval_count": enriched.get("prompt_eval_count"),
                            "eval_count": enriched.get("eval_count"),
                        }
                    )
                    return {"ok": True, "data": resp["data"], "telemetry": enriched}

                last_provider = "ollama"
                last_error_type = err_cat.value
                last_error_msg = err_msg
                provider_error_type = err_cat.value
                provider_error_msg = err_msg
                last_resp_telemetry = dict((resp or {}).get("telemetry") or {})
                certainty = (
                    OutcomeCertainty.DEFINITIVE_FAILURE
                    if resp is None
                    else self._resolve_response_certainty(resp=resp, err_cat=err_cat, err_msg=err_msg)
                )
                last_outcome_certainty = certainty.value
                decision = evaluate_failure_policy(
                    err_cat,
                    outcome_certainty=certainty,
                    error_message=err_msg,
                    allow_ambiguous_failover=self.config.allow_ambiguous_failover,
                )
                if decision.mark_route_invalid_model:
                    with self._lock:
                        self._unavailable_model_routes.add(("ollama", model_target))
                if decision.action == FallbackAction.STOP:
                    break
                continue

            # ------------------------------------------------------------------
            # Cloud provider execution path (Gemini / Groq)
            # ------------------------------------------------------------------
            allowed_ids = self._resolve_allowed_credential_ids(provider, route.credential_ids)
            use_pool = self.reservation_manager is not None and self._provider_has_credentials(provider, allowed_ids)

            if not use_pool:
                static_adapter = reg.adapter
                if static_adapter is None:
                    continue
                total_attempts += 1
                t0 = time.perf_counter()
                resp = static_adapter.chat_json(
                    claim_id=claim_id,
                    agent_name=agent_name,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    schema=schema,
                )
                dur = (time.perf_counter() - t0) * 1000.0
                if resp.get("ok"):
                    return self._finalize_success(
                        request_id=request_id,
                        req_start=req_start,
                        claim_id=claim_id,
                        agent_name=agent_name,
                        provider=provider,
                        model_used=model_target,
                        credential_id=None,
                        quota_domain=None,
                        attempt_number=total_attempts,
                        provider_attempts=provider_attempts,
                        duration_ms=dur,
                        privacy=privacy,
                        resp=resp,
                    )

                err_cat = normalize_error_category(resp.get("error_type"))
                err_msg = sanitize_error_message(str(resp.get("error_message") or f"{provider} request failed"))
                certainty = self._resolve_response_certainty(resp=resp, err_cat=err_cat, err_msg=err_msg)
                decision = evaluate_failure_policy(
                    err_cat,
                    outcome_certainty=certainty,
                    error_message=err_msg,
                    allow_ambiguous_failover=self.config.allow_ambiguous_failover,
                )
                self._audit.record(
                    request_id=request_id,
                    claim_id=claim_id,
                    agent_name=agent_name,
                    selected_provider=provider,
                    model=model_target,
                    credential_id=None,
                    attempt_number=total_attempts,
                    error_category=err_cat.value,
                    fallback_reason=decision.reason,
                    quota_domain=None,
                    duration_ms=dur,
                    final_provider=None,
                    success=False,
                    privacy_decision=privacy.allowed,
                    privacy_authorized_by=privacy.authorized_by,
                    privacy_reason=privacy.reason,
                    privacy_data_classification=privacy.data_classification.value,
                    local_only_enforced=privacy.local_only_enforced,
                    outcome_certainty=certainty.value,
                )
                last_provider = provider
                last_error_type = err_cat.value
                last_error_msg = err_msg
                provider_error_type = err_cat.value
                provider_error_msg = err_msg
                last_outcome_certainty = certainty.value
                last_resp_telemetry = dict(resp.get("telemetry") or {})
                if decision.mark_route_invalid_model:
                    with self._lock:
                        self._unavailable_model_routes.add((provider, model_target))
                if decision.action == FallbackAction.STOP:
                    break
                continue

            # Multi-key reservation loop for cloud provider
            assert self.reservation_manager is not None and self.key_manager is not None
            excluded_cids: set[str] = set()
            stop_all = False

            if route.max_key_attempts is not None:
                key_budget = route.max_key_attempts
            else:
                enabled_creds = self.key_manager.list_credentials(provider, include_disabled=False)
                if allowed_ids is not None:
                    allowed_id_set = set(allowed_ids)
                    enabled_creds = [c for c in enabled_creds if c.credential_id in allowed_id_set]
                key_budget = max(1, len(enabled_creds))

            for _ in range(key_budget):
                if total_attempts >= self.config.max_total_attempts:
                    break
                try:
                    reservation_ctx = self.reservation_manager.reserve(
                        provider,
                        allowed_credential_ids=allowed_ids,
                        exclude_credential_ids=excluded_cids,
                    )
                    with reservation_ctx as lease:
                        total_attempts += 1
                        cred_id = lease.credential_id
                        q_domain = lease.quota_domain
                        excluded_cids.add(cred_id)
                        cred_adapter = self.registry.get_or_build_credential_adapter(
                            provider,
                            credential_id=cred_id,
                            key_manager=self.key_manager,
                            model=model_target,
                            timeout_seconds=route.timeout_seconds,
                        )
                        t0 = time.perf_counter()
                        resp = cred_adapter.chat_json(
                            claim_id=claim_id,
                            agent_name=agent_name,
                            system_prompt=system_prompt,
                            user_prompt=user_prompt,
                            schema=schema,
                        )
                        dur = (time.perf_counter() - t0) * 1000.0

                        if resp.get("ok"):
                            self._record_success_health(adapter=cred_adapter, credential_id=cred_id)
                            return self._finalize_success(
                                request_id=request_id,
                                req_start=req_start,
                                claim_id=claim_id,
                                agent_name=agent_name,
                                provider=provider,
                                model_used=model_target,
                                credential_id=cred_id,
                                quota_domain=q_domain,
                                attempt_number=total_attempts,
                                provider_attempts=provider_attempts,
                                duration_ms=dur,
                                privacy=privacy,
                                resp=resp,
                            )

                        err_cat = normalize_error_category(resp.get("error_type"))
                        err_msg = sanitize_error_message(str(resp.get("error_message") or f"{provider} call failed"))
                        certainty = self._resolve_response_certainty(resp=resp, err_cat=err_cat, err_msg=err_msg)
                        decision = evaluate_failure_policy(
                            err_cat,
                            outcome_certainty=certainty,
                            error_message=err_msg,
                            allow_ambiguous_failover=self.config.allow_ambiguous_failover,
                        )
                        self._update_trackers_for_failure(
                            adapter=cred_adapter,
                            credential_id=cred_id,
                            quota_domain=q_domain,
                            error_category=err_cat,
                            reason=err_msg,
                            decision=decision,
                        )
                        self._audit.record(
                            request_id=request_id,
                            claim_id=claim_id,
                            agent_name=agent_name,
                            selected_provider=provider,
                            model=model_target,
                            credential_id=cred_id,
                            attempt_number=total_attempts,
                            error_category=err_cat.value,
                            fallback_reason=decision.reason,
                            quota_domain=q_domain,
                            duration_ms=dur,
                            final_provider=None,
                            success=False,
                            privacy_decision=privacy.allowed,
                            privacy_authorized_by=privacy.authorized_by,
                            privacy_reason=privacy.reason,
                            privacy_data_classification=privacy.data_classification.value,
                            local_only_enforced=privacy.local_only_enforced,
                            outcome_certainty=certainty.value,
                        )
                        last_provider = provider
                        last_error_type = err_cat.value
                        last_error_msg = err_msg
                        provider_error_type = err_cat.value
                        provider_error_msg = err_msg
                        last_outcome_certainty = certainty.value
                        last_resp_telemetry = dict(resp.get("telemetry") or {})
                        if decision.mark_route_invalid_model:
                            with self._lock:
                                self._unavailable_model_routes.add((provider, model_target))
                        if decision.action == FallbackAction.STOP:
                            stop_all = True
                            break
                        if not decision.should_retry_other_key:
                            break
                except CredentialReservationError as exc:
                    res_cat = self._classify_reservation_exhaustion(str(exc))
                    res_msg = sanitize_error_message(str(exc))
                    reservation_error_type = res_cat.value
                    reservation_error_msg = res_msg
                    last_provider = provider
                    if provider_error_msg is None:
                        last_error_type = res_cat.value
                        last_error_msg = res_msg
                        last_outcome_certainty = OutcomeCertainty.DEFINITIVE_FAILURE.value
                    self._audit.record(
                        request_id=request_id,
                        claim_id=claim_id,
                        agent_name=agent_name,
                        selected_provider=provider,
                        model=model_target,
                        credential_id=None,
                        attempt_number=total_attempts,
                        error_category=res_cat.value,
                        fallback_reason="no_eligible_credentials_available",
                        quota_domain=None,
                        duration_ms=0.0,
                        final_provider=None,
                        success=False,
                        privacy_decision=privacy.allowed,
                        privacy_authorized_by=privacy.authorized_by,
                        privacy_reason=privacy.reason,
                        privacy_data_classification=privacy.data_classification.value,
                        local_only_enforced=privacy.local_only_enforced,
                        outcome_certainty=OutcomeCertainty.DEFINITIVE_FAILURE.value,
                    )
                    break

            if stop_all:
                break

        total_ms = round((time.perf_counter() - req_start) * 1000.0, 2)
        final_telem = {
            **last_resp_telemetry,
            "request_id": request_id,
            "provider": last_provider,
            "final_provider": None,
            "claim_id": claim_id,
            "agent_name": agent_name,
            "attempts": total_attempts,
            "provider_attempts": provider_attempts,
            "total_latency_ms": total_ms,
            "error_category": last_error_type,
            "error_type": last_error_type,
            "provider_error_type": provider_error_type,
            "provider_error_message": provider_error_msg,
            "reservation_error_type": reservation_error_type,
            "reservation_error_message": reservation_error_msg,
            "outcome_certainty": last_outcome_certainty,
            "privacy_decision": privacy.to_dict(),
            "prompt_tokens": last_resp_telemetry.get("prompt_tokens"),
            "completion_tokens": last_resp_telemetry.get("completion_tokens"),
            "total_tokens": last_resp_telemetry.get("total_tokens"),
            "prompt_eval_count": last_resp_telemetry.get("prompt_eval_count"),
            "eval_count": last_resp_telemetry.get("eval_count"),
        }
        self._append_call_log(
            {
                "request_id": request_id,
                "claim_id": claim_id,
                "agent_name": agent_name,
                "provider": last_provider,
                "schema_valid": False,
                "error_type": last_error_type,
                "provider_error_type": provider_error_type,
                "provider_error_message": provider_error_msg,
                "reservation_error_type": reservation_error_type,
                "reservation_error_message": reservation_error_msg,
                "outcome_certainty": last_outcome_certainty,
                "error_message": last_error_msg,
                "latency_ms": total_ms,
                "prompt_eval_count": final_telem["prompt_eval_count"],
                "eval_count": final_telem["eval_count"],
            }
        )
        return {
            "ok": False,
            "error_type": last_error_type,
            "error_message": last_error_msg,
            "telemetry": final_telem,
        }
