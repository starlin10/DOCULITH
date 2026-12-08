"""Groq adapter behavior is tested with an SDK-shaped fake; no paid API calls."""

import sys
from types import ModuleType, SimpleNamespace

import pytest

from llm.provider_factory import ProviderFactory
from llm.providers.groq_provider import GroqProvider


def fake_groq_module(monkeypatch, replies=None):
    captured = {"client_args": [], "requests": []}
    replies = list(replies or ["Groq test response"])

    class FakeCompletions:
        def create(self, **kwargs):
            captured["requests"].append(kwargs)
            answer = replies.pop(0) if replies else "Groq test response"
            return SimpleNamespace(choices=[SimpleNamespace(
                message=SimpleNamespace(content=answer)
            )])

    class FakeGroq:
        def __init__(self, **kwargs):
            captured["client_args"].append(kwargs)
            self.chat = SimpleNamespace(completions=FakeCompletions())

        def close(self):
            return None

    module = ModuleType("groq")
    module.Groq = FakeGroq
    monkeypatch.setitem(sys.modules, "groq", module)
    return captured


def configure_groq(app, monkeypatch, key="test-groq-provider-key"):
    app.config.update(
        LLM_PROVIDER="groq",
        GROQ_MODEL="openai/gpt-oss-20b",
        LLM_REQUEST_TIMEOUT_MS=12_345,
        LLM_REQUEST_ATTEMPTS=3,
    )
    monkeypatch.setenv("GROQ_API_KEY", key)


def test_groq_client_uses_configured_model_timeout_and_retry_limit(app, monkeypatch):
    captured = fake_groq_module(monkeypatch)
    configure_groq(app, monkeypatch)

    with app.app_context():
        provider = ProviderFactory.get_provider()

    assert isinstance(provider, GroqProvider)
    assert provider.model == "openai/gpt-oss-20b"
    assert captured["client_args"][0]["timeout"] == 12.345
    # max_retries counts retries after the initial request.
    assert captured["client_args"][0]["max_retries"] == 2


def test_groq_chat_analysis_and_generation_use_chat_completion_contract(app, monkeypatch):
    captured = fake_groq_module(monkeypatch, ["chat answer", "analysis result", "draft result"])
    configure_groq(app, monkeypatch, "test-groq-operations-key")

    with app.app_context():
        provider = GroqProvider()
        assert provider.chat(
            "What is the delivery date?",
            "[Source: plan.txt | Passage 1] Delivery is 12 April 2027.",
            history=[{"role": "user", "content": "Earlier follow-up"}],
        ) == "chat answer"
        assert provider.analyze_document("Delivery is 12 April 2027.", "Summarize dates") == "analysis result"
        assert provider.generate_document("Draft the project plan", "Delivery is 12 April 2027.") == "draft result"

    chat_request = captured["requests"][0]
    assert chat_request["model"] == "openai/gpt-oss-20b"
    serialized = "\n".join(message["content"] for message in chat_request["messages"])
    assert "12 April 2027" in serialized
    assert "What is the delivery date?" in serialized
    assert "Earlier follow-up" in serialized
    assert len(captured["requests"]) == 3


def test_groq_requires_key_and_model(app, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    app.config.update(LLM_PROVIDER="groq", GROQ_MODEL="openai/gpt-oss-20b")
    with app.app_context(), pytest.raises(RuntimeError, match="GROQ_API_KEY"):
        GroqProvider()

    monkeypatch.setenv("GROQ_API_KEY", "test-groq-no-model")
    app.config["GROQ_MODEL"] = ""
    with app.app_context(), pytest.raises(RuntimeError, match="GROQ_MODEL"):
        GroqProvider()


def test_factory_rejects_unsupported_provider(app):
    with app.app_context(), pytest.raises(ValueError, match="LLM_PROVIDER"):
        ProviderFactory.get_provider("arbitrary")
