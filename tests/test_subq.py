"""Tests for the SubQ provider plugin, run against a real Hermes checkout.

The plugin is installed into a throwaway HERMES_HOME the way ``hermes plugins install``
lays it out (``$HERMES_HOME/plugins/subq/``), and every assertion goes through Hermes's
own discovery, transport, error classifier, pricing and metadata code. Nothing here
touches the network.

Run:  HERMES_AGENT_ROOT=/path/to/hermes-agent python3 -m unittest discover -s tests
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from decimal import Decimal
from unittest import mock
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent.parent
HERMES_ROOT = Path(os.environ.get("HERMES_AGENT_ROOT", Path.home() / ".hermes" / "hermes-agent"))
_HOME = None


def setUpModule():
    global _HOME
    if not (HERMES_ROOT / "providers" / "base.py").is_file():
        raise unittest.SkipTest(f"no Hermes checkout at {HERMES_ROOT} (set HERMES_AGENT_ROOT)")
    _HOME = tempfile.mkdtemp(prefix="hermes-subq-test-")
    dest = Path(_HOME) / "plugins" / "subq"
    shutil.copytree(PLUGIN_DIR, dest, ignore=shutil.ignore_patterns("tests", ".git", "__pycache__", "receipts"))
    for var in ("SUBQ_API_KEY", "SUBQ_BASE_URL"):
        os.environ.pop(var, None)
    os.environ["HERMES_HOME"] = _HOME
    sys.path.insert(0, str(HERMES_ROOT))
    import hermes_bootstrap  # noqa: F401  # puts Hermes's managed dependencies on sys.path


def tearDownModule():
    if _HOME:
        shutil.rmtree(_HOME, ignore_errors=True)


def _profile():
    import providers

    profile = providers.get_provider_profile("subq")
    assert profile is not None, "subq profile was not discovered from $HERMES_HOME/plugins/subq"
    return profile


def _wire(reasoning_config=None, temperature: float | None = 0.7, model="subq-savant-1.4"):
    """kwargs Hermes's chat-completions transport builds for one SubQ request."""
    from agent.transports.chat_completions import ChatCompletionsTransport

    return ChatCompletionsTransport().build_kwargs(
        model, [{"role": "user", "content": "hi"}], None,
        provider_profile=_profile(), provider_name="subq", base_url="https://api.subq.ai/v1",
        temperature=temperature, reasoning_config=reasoning_config, supports_reasoning=True,
        max_tokens=20000, max_tokens_param_fn=lambda v: {"max_tokens": v},
    )


class Discovery(unittest.TestCase):
    def test_installed_plugin_registers_profile(self):
        p = _profile()
        self.assertEqual(type(p).__name__, "SubQProfile")
        self.assertEqual(p.base_url, "https://api.subq.ai/v1")
        self.assertEqual(p.env_vars[0], "SUBQ_API_KEY")
        self.assertEqual(p.fallback_models, ("subq-savant-1.4",))

    def test_aliases_resolve_to_subq(self):
        import providers

        for alias in ("subquadratic", "savant"):
            profile = providers.get_provider_profile(alias)
            self.assertIsNotNone(profile, alias)
            self.assertEqual(getattr(profile, "name", None), "subq", alias)


class Wire(unittest.TestCase):
    def test_temperature_never_sent(self):
        # SubQ returns 400 unsupported_value for any temperature other than 1.
        for t in (0.0, 0.7, 1.0, None):
            self.assertNotIn("temperature", _wire(temperature=t), t)

    def test_effort_mapping(self):
        table = {
            "minimal": "low", "low": "low", "medium": "high", "high": "high",
            "xhigh": "max", "max": "max", "ultra": "max",
        }
        for requested, sent in table.items():
            kw = _wire({"enabled": True, "effort": requested})
            self.assertEqual(kw.get("reasoning_effort"), sent, requested)

    def test_reasoning_off_sends_low_not_none(self):
        # Reasoning cannot be turned off; ``none`` or a disabled reasoning object is a 400.
        for cfg in ({"enabled": False}, {"enabled": True, "effort": "none"}):
            kw = _wire(cfg)
            self.assertEqual(kw.get("reasoning_effort"), "low", cfg)
            self.assertNotIn("reasoning", kw.get("extra_body") or {}, cfg)

    def test_unset_effort_lets_subq_default(self):
        kw = _wire(None)
        self.assertNotIn("reasoning_effort", kw)
        self.assertNotIn("extra_body", kw)

    def test_no_generic_reasoning_object(self):
        # The generic OpenAI-compatible fallback would add extra_body.reasoning; SubQ 400s
        # a disabled one, so the profile must own reasoning entirely.
        for effort in ("low", "medium", "max"):
            self.assertNotIn("reasoning", _wire({"enabled": True, "effort": effort}).get("extra_body") or {})

    def test_max_tokens_field_name(self):
        kw = _wire({"enabled": True, "effort": "high"})
        self.assertEqual(kw.get("max_tokens"), 20000)
        self.assertNotIn("max_completion_tokens", kw)


class Catalog(unittest.TestCase):
    def test_picker_keeps_versioned_savant_only(self):
        from unittest import mock

        from providers.base import ProviderProfile

        live = ["subq-savant-1.4", "subq-savant-latest", "subq-snap-1.1", "subq-snap-1.2",
                "subq-snap-latest", "subq-snap-preview"]  # GET /v1/models on 2026-12-02
        with mock.patch.object(ProviderProfile, "fetch_models", return_value=live):
            self.assertEqual(_profile().fetch_models(api_key="k"), ["subq-savant-1.4"])
        with mock.patch.object(ProviderProfile, "fetch_models", return_value=None):
            self.assertIsNone(_profile().fetch_models(api_key="k"))

    def test_context_window_is_4m(self):
        from agent.model_metadata import get_model_context_length

        self.assertEqual(get_model_context_length("subq-savant-1.4", provider="subq"), 4_000_000)

    def test_context_window_is_4m_in_a_running_gateway(self):
        # The gateway's call shape: provider plus base_url, in a process that imported
        # agent.model_metadata before the plugin was installed. That module snapshots provider
        # hosts at import, so api.subq.ai is missing from its table, the endpoint is treated as
        # custom, /models carries no context_length, and the window lands on 256K unless the
        # profile states it. Probes are stubbed to fail, as the live one does.
        from agent import model_metadata as mm

        stale = {h: p for h, p in mm._URL_TO_PROVIDER.items() if p != "subq"}
        with mock.patch.dict(mm._URL_TO_PROVIDER, stale, clear=True), \
                mock.patch.object(mm, "_resolve_endpoint_context_length", return_value=None), \
                mock.patch.object(mm, "_query_ollama_api_show", return_value=None), \
                mock.patch.object(mm, "get_cached_context_length", return_value=None):
            got = mm.get_model_context_length("subq-savant-1.4", base_url="https://api.subq.ai/v1",
                                              api_key="k", provider="subq")
        self.assertEqual(got, 4_000_000)


def _api_error(status, code, message="error"):
    import httpx
    import openai

    req = httpx.Request("POST", "https://api.subq.ai/v1/chat/completions")
    body = {"error": {"message": message, "type": "error", "code": code}}
    resp = httpx.Response(status, request=req, json=body)
    cls = {401: openai.AuthenticationError, 403: openai.PermissionDeniedError,
           429: openai.RateLimitError}.get(status, openai.APIStatusError)
    return cls(message, response=resp, body=body)


def _classify(status, code, message="error"):
    from agent.error_classifier import classify_api_error

    return classify_api_error(_api_error(status, code, message), provider="subq", model="subq-savant-1.4")


class Errors(unittest.TestCase):
    def test_model_not_allowed_is_entitlement_not_bad_key(self):
        v = _classify(403, "model_not_allowed", "The model is not enabled for your organization.")
        self.assertEqual(v.reason.value, "model_entitlement")
        self.assertFalse(v.retryable)
        self.assertTrue(v.should_fallback)

    def test_busy_model_backs_off_without_rotating_key(self):
        v = _classify(429, "model_rejected_request", "The model is receiving too many requests.")
        self.assertEqual(v.reason.value, "overloaded")
        self.assertTrue(v.retryable)
        self.assertFalse(v.should_rotate_credential)

    def test_context_overflow_by_code_compresses(self):
        # The code alone must decide: Hermes reads a bare 400 as a malformed request.
        v = _classify(400, "context_length_exceeded", "error")
        self.assertEqual(v.reason.value, "context_overflow")
        self.assertTrue(v.should_compress)

    def test_other_codes_keep_builtin_verdicts(self):
        self.assertEqual(_classify(429, "rate_limit_exceeded").reason.value, "rate_limit")
        self.assertEqual(_classify(401, "invalid_api_key").reason.value, "auth")


class Cost(unittest.TestCase):
    def test_list_price_with_cached_input(self):
        from agent.usage_pricing import CanonicalUsage, estimate_usage_cost

        one_m = CanonicalUsage(input_tokens=1_000_000, cache_read_tokens=1_000_000, output_tokens=1_000_000)
        r = estimate_usage_cost("subq-savant-1.4", one_m, provider="subq")
        self.assertEqual(r.amount_usd, Decimal("0.61"))
        self.assertEqual(r.status, "estimated")
        self.assertEqual(r.source, "official_docs_snapshot")

    def test_unknown_model_falls_through(self):
        self.assertIsNone(_profile().get_usage_cost("subq-savant-9", object()))


if __name__ == "__main__":
    unittest.main()
