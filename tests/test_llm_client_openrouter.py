"""OpenRouter client: provider pin and completion cap from the environment; provider, finish reason, cached tokens and
the reported charge come back with the response."""
from types import SimpleNamespace

import pytest

from rtlscout.llm_client import OpenRouterClient, TokenUsage, usage_from_openai


def _fake_response(provider="Z.AI", finish_reason="tool_calls", usage=None):
    msg = SimpleNamespace(content="hi", tool_calls=None)
    usage = usage or SimpleNamespace(prompt_tokens=10, completion_tokens=5)
    return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason=finish_reason)], usage=usage,
                           provider=provider)


def _client(monkeypatch, response):
    client = OpenRouterClient(model="z-ai/glm-5.3-flash", api_key="x")
    seen = {}

    def create(**kwargs):
        seen.update(kwargs)
        return response
    monkeypatch.setattr(client._client.chat.completions, "create", create)
    return client, seen


def test_default_request_has_no_provider_pin_and_no_cap(monkeypatch):
    monkeypatch.delenv("RTLSCOUT_OPENROUTER_PROVIDERS", raising=False)
    monkeypatch.delenv("RTLSCOUT_OPENROUTER_MAX_TOKENS", raising=False)
    monkeypatch.delenv("RTLSCOUT_REASONING_EFFORT", raising=False)
    client, seen = _client(monkeypatch, _fake_response())
    out = client.chat_completion([{"role": "user", "content": "x"}], tools=[])
    assert seen["extra_body"] == {"usage": {"include": True}} and "max_tokens" not in seen   # usage accounting is always on
    assert out.provider == "Z.AI" and out.finish_reason == "tool_calls"
    assert out.usage.input_tokens == 10 and out.usage.output_tokens == 5
    assert out.usage.cached_prompt_tokens == 0 and out.usage.cost_usd is None          # a usage block without details


def test_env_pins_providers_and_caps_tokens(monkeypatch):
    monkeypatch.setenv("RTLSCOUT_OPENROUTER_PROVIDERS", "z-ai, deepinfra")
    monkeypatch.setenv("RTLSCOUT_OPENROUTER_MAX_TOKENS", "65536")
    monkeypatch.setenv("RTLSCOUT_REASONING_EFFORT", "high")
    client, seen = _client(monkeypatch, _fake_response(finish_reason="length"))
    out = client.chat_completion([{"role": "user", "content": "x"}], tools=[])
    assert seen["extra_body"] == {"usage": {"include": True}, "reasoning": {"effort": "high"},
                                  "provider": {"order": ["z-ai", "deepinfra"], "allow_fallbacks": False}}
    assert seen["max_tokens"] == 65536
    assert out.finish_reason == "length"


def test_response_without_provider_field(monkeypatch):
    monkeypatch.delenv("RTLSCOUT_OPENROUTER_PROVIDERS", raising=False)
    resp = _fake_response(); del resp.provider          # a plain OpenAI-compatible server
    client, seen = _client(monkeypatch, resp)
    assert client.chat_completion([{"role": "user", "content": "x"}], tools=[]).provider is None


def test_cached_tokens_and_charge_come_back_with_the_response(monkeypatch):
    """As OpenRouter reports a Gemini call served partly from Google's prompt cache (measured 2026-10-22): input_tokens
    keeps every prompt token, as before; the cache hits and OpenRouter's charge come back alongside, for information."""
    monkeypatch.delenv("RTLSCOUT_OPENROUTER_PROVIDERS", raising=False)
    usage = SimpleNamespace(prompt_tokens=3289, completion_tokens=5, cost=0.0042315,
                            prompt_tokens_details=SimpleNamespace(cached_tokens=1235, cache_write_tokens=0))
    client, _seen = _client(monkeypatch, _fake_response(provider="Google", usage=usage))
    out = client.chat_completion([{"role": "user", "content": "x"}], tools=[])
    assert (out.usage.input_tokens, out.usage.cached_prompt_tokens, out.usage.output_tokens) == (3289, 1235, 5)
    assert out.usage.cache_read_input_tokens == 0 and out.usage.total_input == 3289 and out.usage.cost_usd == 0.0042315
    assert out.usage.to_dict()["cached_prompt_tokens"] == 1235
    assert out.usage.to_dict()["cost_usd"] == pytest.approx(0.0042315, abs=1e-6)     # stored to the microdollar


def test_usage_from_openai_tolerates_sparse_blocks():
    assert usage_from_openai(None) == TokenUsage()
    sparse = SimpleNamespace(prompt_tokens=7, completion_tokens=None, prompt_tokens_details=None)
    assert usage_from_openai(sparse) == TokenUsage(input_tokens=7)
    assert "cached_prompt_tokens" not in usage_from_openai(sparse).to_dict()       # records of uncached calls stay as before
    written = SimpleNamespace(prompt_tokens=100, completion_tokens=1, cost=None,
                              prompt_tokens_details=SimpleNamespace(cached_tokens=30, cache_write_tokens=50))
    assert usage_from_openai(written) == TokenUsage(input_tokens=100, output_tokens=1, cached_prompt_tokens=30)


def test_token_usage_sums_the_charge_only_when_reported():
    a, b = TokenUsage(input_tokens=1, cost_usd=0.5), TokenUsage(input_tokens=2)
    assert (a + b).cost_usd == 0.5 and (b + b).cost_usd is None and (a + a).cost_usd == 1.0
    assert "cost_usd" not in (b + b).to_dict() and (a + b).to_dict()["cost_usd"] == 0.5
    assert (a + b).summary().endswith("cost=$0.5000") and "cost" not in (b + b).summary()
