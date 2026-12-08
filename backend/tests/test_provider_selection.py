"""Per-request provider selection, safe discovery, and saved chat behavior."""

from models import Message, db

from test_conversations import owner_user_id, seed_indexed_document


def test_provider_directory_is_authenticated_and_never_returns_credentials(
    client, app, api_module, monkeypatch, account_headers
):
    assert client.get("/llm/providers").status_code == 401
    headers = account_headers(client, "Provider", "provider-list@example.test")
    monkeypatch.setattr(api_module, "provider_sdk_available", lambda _provider: True)

    response = client.get("/llm/providers", headers=headers)

    assert response.status_code == 200
    assert response.json["default_provider"] == "gemini"
    assert [item["id"] for item in response.json["providers"]] == ["gemini", "groq"]
    assert all(item["available"] and item["configured"] for item in response.json["providers"])
    assert "pytest-gemini-key" not in response.get_data(as_text=True)
    assert "pytest-groq-key" not in response.get_data(as_text=True)


def test_provider_directory_marks_missing_sdk_as_unavailable(
    client, api_module, monkeypatch, account_headers
):
    headers = account_headers(client, "Unavailable", "provider-unavailable@example.test")
    monkeypatch.setattr(api_module, "provider_sdk_available", lambda provider: provider == "gemini")

    response = client.get("/llm/providers", headers=headers)

    assert response.status_code == 200
    groq = next(item for item in response.json["providers"] if item["id"] == "groq")
    assert groq["configured"] is True
    assert groq["available"] is False
    assert "SDK is not installed" in groq["reason"]


def test_generation_uses_explicit_provider_and_reports_selected_model(
    client, app, api_module, monkeypatch, account_headers
):
    headers = account_headers(client, "Draft", "provider-generation@example.test")
    monkeypatch.setattr(api_module, "provider_sdk_available", lambda _provider: True)
    instances = []

    class FakeLLMService:
        def __init__(self, provider=None):
            self.provider = provider
            instances.append(provider)

        def generate_document(self, prompt, context=""):
            assert prompt == "Write a short report"
            assert context == ""
            return f"Draft from {self.provider}."

    monkeypatch.setattr(api_module, "LLMService", FakeLLMService)
    response = client.post(
        "/generate", headers=headers,
        json={"prompt": "Write a short report", "provider": "groq"},
    )

    assert response.status_code == 200
    assert response.json["provider"] == "groq"
    assert response.json["model"] == app.config["GROQ_MODEL"]
    assert response.json["content"] == "Draft from groq."
    assert instances == ["groq"]


def test_invalid_or_unavailable_provider_is_rejected_without_fallback(
    client, api_module, monkeypatch, account_headers
):
    headers = account_headers(client, "ProviderValidation", "provider-validation@example.test")
    monkeypatch.setattr(api_module, "provider_sdk_available", lambda _provider: True)

    invalid = client.post("/generate", headers=headers, json={"prompt": "Draft", "provider": "ollama"})
    assert invalid.status_code == 400
    assert "gemini or groq" in invalid.json["message"]

    monkeypatch.setattr(api_module, "provider_sdk_available", lambda provider: provider != "groq")
    unavailable = client.post("/generate", headers=headers, json={"prompt": "Draft", "provider": "groq"})
    assert unavailable.status_code == 503
    assert "Groq SDK is not installed" in unavailable.json["message"]


def test_conversation_can_switch_provider_and_persist_actual_provider(
    client, app, api_module, monkeypatch, account_headers
):
    owner = account_headers(client, "Switch", "provider-switch@example.test")
    user_id = owner_user_id(owner, app)
    seed_indexed_document(app, owner, "facts.txt")
    monkeypatch.setattr(api_module, "provider_sdk_available", lambda _provider: True)
    calls = []

    def retrieve(names, query, requested_user_id, _index_dir, _metadata_dir, **_kwargs):
        assert requested_user_id == int(user_id)
        chunk = "The release date is 14 June 2027 and the project code is Cedar."
        calls.append((names, query, requested_user_id))
        return chunk, [{"document_name": names[0], "chunk_index": 0, "score": 0.97, "text": chunk}]

    class FakeLLMService:
        def __init__(self, provider=None):
            self.provider = provider

        def chat(self, question, context="", history=None):
            assert "14 June 2027" in context
            calls.append((self.provider, question, list(history or [])))
            return f"{self.provider} answer grounded in the selected document."

    monkeypatch.setattr(api_module, "retrieve_multiple_document_passages", retrieve)
    monkeypatch.setattr(api_module, "LLMService", FakeLLMService)
    created = client.post("/conversations", headers=owner, json={"document_names": ["facts.txt"]})
    conversation_id = created.json["conversation"]["id"]

    first = client.post(
        f"/conversations/{conversation_id}/messages", headers=owner,
        json={"content": "When is the release?", "provider": "gemini"},
    )
    second = client.post(
        f"/conversations/{conversation_id}/messages", headers=owner,
        json={"content": "What is the project code?", "provider": "groq"},
    )

    assert first.status_code == second.status_code == 200
    assert first.json["assistant_message"]["provider"] == "gemini"
    assert second.json["assistant_message"]["provider"] == "groq"
    assert second.json["assistant_message"]["sources"][0]["text"].startswith("The release date")
    assert calls[-1][0] == "groq"
    assert calls[-1][2] == [
        {"role": "user", "content": "When is the release?"},
        {"role": "assistant", "content": "gemini answer grounded in the selected document."},
    ]
    with app.app_context():
        assistant_messages = Message.query.filter_by(conversation_id=conversation_id, role="assistant").order_by(Message.id).all()
        assert [message.provider for message in assistant_messages] == ["gemini", "groq"]
