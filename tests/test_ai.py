"""Cloud AI calls (OpenAI / Gemini, both faked - nothing is sent anywhere),
error fallback to the local engine, and the local headline-sentiment engine.
Ported from verify_professional (12a-12c, 12e)."""
import sys
import types

import pytest

from stock_analyzer import ai
from stock_analyzer.ai import AISummarizer, llm_complete
from stock_analyzer.storage import SettingsManager


def test_openai_uses_max_completion_tokens(monkeypatch):
    seen = {}

    class Completions:
        def create(self, **kw):
            seen.update(kw)
            msg = types.SimpleNamespace(content=" ok from openai ")
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)])
    fake = types.ModuleType("openai")
    fake.OpenAI = lambda api_key: types.SimpleNamespace(chat=types.SimpleNamespace(completions=Completions()))
    monkeypatch.setitem(sys.modules, "openai", fake)
    out = llm_complete({"ai_provider": "openai", "openai_key": "k", "openai_model": "gpt-x"}, "sys", "hi")
    assert out == "ok from openai"
    assert "max_completion_tokens" in seen and "max_tokens" not in seen and "temperature" not in seen, \
        "newer OpenAI models reject max_tokens / non-default temperature"
    assert seen["model"] == "gpt-x" and seen["messages"][0] == {"role": "system", "content": "sys"}


def test_gemini_uses_current_sdk_and_default_model(monkeypatch):
    seen = {}

    class Models:
        def generate_content(self, model, contents, config):
            seen.update(model=model, contents=contents, config=config)
            return types.SimpleNamespace(text=" ok from gemini ")
    g = types.ModuleType("google.genai")
    g.Client = lambda api_key: types.SimpleNamespace(models=Models())
    t = types.ModuleType("google.genai.types")
    t.GenerateContentConfig = lambda **kw: kw
    g.types = t
    import google
    monkeypatch.setitem(sys.modules, "google.genai", g)
    monkeypatch.setitem(sys.modules, "google.genai.types", t)
    monkeypatch.setattr(google, "genai", g, raising=False)
    out = llm_complete({"ai_provider": "gemini", "gemini_key": "k"}, "sys", "hi")
    assert out == "ok from gemini" and seen["model"] == SettingsManager.DEFAULTS["gemini_model"]
    assert seen["config"]["system_instruction"] == "sys" and seen["config"]["max_output_tokens"] >= 512


@pytest.mark.parametrize("settings, msg", [({"ai_provider": "openai"}, "OpenAI API key missing"),
                                           ({"ai_provider": "gemini"}, "Gemini API key missing"),
                                           ({"ai_provider": "local"}, "no cloud AI provider")])
def test_llm_complete_refuses_without_provider_or_key(settings, msg):
    with pytest.raises(ValueError, match=msg):
        llm_complete(settings, "sys", "hi")


def test_provider_error_falls_back_to_local_engine(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("404 model not found")
    monkeypatch.setattr(ai, "llm_complete", boom)
    s = AISummarizer.summarize("AAPL", [{"title": "Apple beats estimates"}], 1.2,
                               {"ai_provider": "gemini", "gemini_key": "k"})
    assert s.startswith("Gemini error: 404 model not found")
    assert "NEWS SENTIMENT -- AAPL (local engine)" in s


def test_local_summary_without_key_or_news():
    assert AISummarizer.summarize("AAPL", [], 0.0, {"ai_provider": "openai"}) == "No recent news articles found."
    s = AISummarizer.summarize("AAPL", [{"title": "Apple beats estimates, raises guidance", "publisher": "X"}],
                               -2.0, {"ai_provider": "openai", "openai_key": ""})
    assert "(local engine)" in s and "MOOD:  STRONGLY POSITIVE" in s and "DOWN -2.00%" in s
    assert "not investment advice" in s


@pytest.mark.parametrize("headline, want", [
    ("Apple beats estimates, raises guidance", "+"),
    ("Company fails to beat estimates", "-"),
    ("No growth expected this year, CEO warns", "-"),
    ("Fed rate cut lifts stocks", "0"),
    ("Stock up 2% as markets open", "0"),
    ("Shares plunge after profit warning", "-"),
    ("Analysts upgraded to buy on strong demand", "+"),
])
def test_headline_sentiment(headline, want):
    p, n = AISummarizer.headline_sentiment(headline)
    assert ("+" if p > n else "-" if n > p else "0") == want, (p, n)
