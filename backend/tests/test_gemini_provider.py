"""Provider client settings are bounded and use the backend runtime config."""

from llm.providers import gemini_provider


def test_gemini_client_uses_configured_timeout_and_attempts(app, monkeypatch):
    captured = {}

    def fake_client(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(gemini_provider.genai, "Client", fake_client)
    monkeypatch.setenv("GEMINI_API_KEY", "pytest-provider-key")

    app.config["LLM_REQUEST_TIMEOUT_MS"] = 12_345
    app.config["LLM_REQUEST_ATTEMPTS"] = 3
    with app.app_context():
        gemini_provider.GeminiProvider()

    options = captured["http_options"]
    assert options.timeout == 12_345
    assert options.retry_options.attempts == 3




def test_gemini_chat_and_generation_use_configured_sdk_contract(app, monkeypatch):
    from types import SimpleNamespace

    captured = {"requests": []}

    class FakeModels:
        def generate_content(self, **kwargs):
            captured["requests"].append(kwargs)
            return SimpleNamespace(text=f"Gemini response {len(captured['requests'])}")

    class FakeClient:
        def __init__(self):
            self.models = FakeModels()

    monkeypatch.setattr(gemini_provider.genai, "Client", lambda **_kwargs: FakeClient())
    monkeypatch.setenv("GEMINI_API_KEY", "pytest-gemini-contract-key")
    app.config["GEMINI_MODEL"] = "gemini-test-model"

    with app.app_context():
        provider = gemini_provider.GeminiProvider()
        assert provider.chat(
            "When is launch?",
            "[Source: plan.txt | Passage 1] Launch is 12 April 2027.",
            history=[{"role": "user", "content": "Earlier question"}],
        ) == "Gemini response 1"
        assert provider.generate_document("Draft a launch brief", "Launch is 12 April 2027.") == "Gemini response 2"

    assert len(captured["requests"]) == 2
    assert all(call["model"] == "gemini-test-model" for call in captured["requests"])
    assert "When is launch?" in captured["requests"][0]["contents"]
    assert "12 April 2027" in captured["requests"][0]["contents"]
    assert "Earlier question" in captured["requests"][0]["contents"]
    assert "Draft a launch brief" in captured["requests"][1]["contents"]
