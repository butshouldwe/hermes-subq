"""SubQ model provider for Hermes: SubQ Savant, a 4M-token-context chat model.

Registers one provider profile and nothing else. The profile carries the
Chat Completions rules SubQ documents for Savant
(https://docs.subq.ai/endpoints/chat-completions-api/):

* ``temperature`` is fixed at 1 and any other value returns 400, so it is never sent.
* ``reasoning_effort`` accepts only ``low``, ``high`` and ``max``, and reasoning cannot
  be turned off. Hermes levels map onto that set; "off" sends ``low``, the least reasoning.
* Only versioned Savant ids appear in the picker. SubQ Snap models serve the Decisions
  endpoint, not chat, and ``-latest`` aliases move without notice.
* Three SubQ error codes would otherwise be misread: 403 ``model_not_allowed`` as an
  auth failure, 429 ``model_rejected_request`` (the model is busy) as a rate limit that
  rotates the key, and 400 ``context_length_exceeded`` without context wording in the
  message as a malformed request instead of a reason to compress.
* The 4M window is stated on the profile, so a gateway that was running before the plugin
  was installed does not fall back to Hermes's 256K default.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from agent.reasoning_effort import clamp_effort
from providers import register_provider
from providers.base import OMIT_TEMPERATURE, ProviderProfile

SAVANT = "subq-savant-1.4"
SAVANT_EFFORTS: tuple[str, ...] = ("low", "high", "max")
# ``high`` is SubQ's default and the middle level, so ``medium`` rounds up to it rather than
# down to ``low``; Hermes levels above ``high`` go to ``max``.
SAVANT_OVERRIDES: dict[str, str] = {"medium": "high", "xhigh": "max", "ultra": "max"}

# Versioned Savant ids only: drops Snap (Decisions endpoint) and ``-latest`` aliases.
_CHAT_MODEL_ID = re.compile(r"^subq-savant-\d+(\.\d+)*$")

# Per 1M tokens, from https://docs.subq.ai/using-the-api/models/ ("same at any prompt length").
PRICING_URL = "https://docs.subq.ai/using-the-api/models/"
PRICING_VERSION = "subq-docs-2026-12-02"
_RATES = {SAVANT: (Decimal("0.10"), Decimal("0.01"), Decimal("0.50"))}  # input, cached input, output
_MILLION = Decimal(1_000_000)


def savant_effort(reasoning_config: dict | None) -> str | None:
    """Top-level ``reasoning_effort`` for a Hermes reasoning config, or None to omit it.

    Unset sends nothing, so SubQ applies its own default (``high``). A request to turn
    reasoning off sends ``low``, because SubQ returns 400 for ``none`` and for a disabled
    ``reasoning`` object.
    """
    if not isinstance(reasoning_config, dict):
        return None
    effort = str(reasoning_config.get("effort") or "").strip().lower()
    if reasoning_config.get("enabled") is False or effort in {"none", "off", "false", "disabled"}:
        return "low"
    if not effort:
        return None
    clamped = clamp_effort(effort, SAVANT_EFFORTS, SAVANT_OVERRIDES)
    # A level outside Hermes's ladder passes through clamp_effort unchanged; SubQ would 400 it.
    return clamped if clamped in SAVANT_EFFORTS else None


def classify_subq_error(error: Any, *, status_code: int | None, error_code: str | None,
                        message: str, body: Any, model: str | None) -> dict | None:
    """Verdicts for SubQ codes the built-in classifier misreads; None keeps its verdict."""
    code = (error_code or "").strip().lower()
    if not code and isinstance(body, dict) and isinstance(body.get("error"), dict):
        code = str(body["error"].get("code") or "").strip().lower()
    if status_code == 403 and code == "model_not_allowed":
        # The same flags as Hermes's built-in entitlement verdict: this model, not this key.
        return {"reason": "model_entitlement", "retryable": False,
                "should_rotate_credential": True, "should_fallback": True}
    if status_code == 400 and code == "context_length_exceeded":
        return {"reason": "context_overflow", "should_compress": True}
    if status_code == 429 and code == "model_rejected_request":
        return {"reason": "overloaded", "retryable": True, "should_rotate_credential": False}
    return None


def _usd_label(amount: Decimal) -> str:
    if amount == 0:
        return "$0.00"
    if amount < Decimal("0.01"):
        return "~$<0.0001" if amount < Decimal("0.00005") else f"~${amount:.4f}"
    return f"~${amount:.2f}"


class SubQProfile(ProviderProfile):
    """SubQ Chat Completions: fixed temperature, low/high/max reasoning, Savant-only catalog."""

    def build_api_kwargs_extras(
        self, *, reasoning_config: dict | None = None, **context: Any
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        effort = savant_effort(reasoning_config)
        return {}, ({"reasoning_effort": effort} if effort else {})

    def supported_reasoning_efforts(self, model: str | None) -> tuple[str, ...] | None:
        return SAVANT_EFFORTS

    def get_model_context_length(self, model: str) -> int | None:
        # Hermes asks this before it probes the endpoint. Without it, a process that imported
        # agent.model_metadata before this plugin was installed (a running gateway) treats
        # api.subq.ai as a custom endpoint, whose /models has no context_length: 256K.
        window = (self.model_capabilities or {}).get((model or "").strip(), {}).get("context_window")
        return window if type(window) is int and window > 0 else None

    def fetch_models(self, *, api_key: str | None = None, base_url: str | None = None,
                     timeout: float = 8.0) -> list[str] | None:
        models = super().fetch_models(api_key=api_key, base_url=base_url, timeout=timeout)
        if models is None:
            return None
        return [m for m in models if _CHAT_MODEL_ID.match(m.strip())]

    def get_usage_cost(self, model: str, usage: Any) -> Any | None:
        rates = _RATES.get((model or "").strip())
        if rates is None:
            return None
        from agent.usage_pricing import CostResult

        inp, cached, out = rates
        amount = (Decimal(getattr(usage, "input_tokens", 0) or 0) * inp
                  + Decimal(getattr(usage, "cache_read_tokens", 0) or 0) * cached
                  + Decimal(getattr(usage, "output_tokens", 0) or 0) * out) / _MILLION
        return CostResult(amount_usd=amount, status="estimated", source="official_docs_snapshot",
                          label=_usd_label(amount), pricing_version=PRICING_VERSION,
                          notes=(f"SubQ list price, {PRICING_URL}",))


subq = SubQProfile(
    name="subq",
    aliases=("subquadratic", "savant"),
    display_name="SubQ",
    description="SubQ Savant: 4M-token context, reasoning, long-document and codebase reading",
    signup_url="https://docs.subq.ai/",
    env_vars=("SUBQ_API_KEY", "SUBQ_BASE_URL"),
    base_url="https://api.subq.ai/v1",
    fixed_temperature=OMIT_TEMPERATURE,
    fallback_models=(SAVANT,),
    model_capabilities={
        SAVANT: {
            "supports_reasoning": True,
            "supports_tools": True,
            "supports_vision": True,
            "context_window": 4_000_000,
            "model_family": "subq-savant",
        },
    },
    classify_api_error=classify_subq_error,
)

register_provider(subq)
