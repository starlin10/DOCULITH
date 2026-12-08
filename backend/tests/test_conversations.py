from pathlib import Path

from flask_jwt_extended import decode_token
from models import Conversation, DocumentAnalysisCache, Message, db


def owner_user_id(headers, app):
    with app.app_context():
        return decode_token(headers["Authorization"].removeprefix("Bearer "))["sub"]


def seed_indexed_document(app, auth_headers, filename="paper-a.txt"):
    user_id = owner_user_id(auth_headers, app)
    upload_dir = Path(app.config["UPLOAD_FOLDER"]) / str(user_id)
    upload_dir.mkdir(parents=True, exist_ok=True)
    (upload_dir / filename).write_text("Study A evaluated a water filter on 20 samples.", encoding="utf-8")
    key = f"user_{user_id}_{Path(filename).stem}"
    index_dir = Path(app.config["INDEX_FOLDER"])
    metadata_dir = Path(app.config["METADATA_FOLDER"])
    index_dir.mkdir(parents=True, exist_ok=True)
    metadata_dir.mkdir(parents=True, exist_ok=True)
    (index_dir / f"{key}.index").write_bytes(b"test index artifact")
    (metadata_dir / f"{key}.pkl").write_bytes(b"test metadata artifact")
    return user_id


def test_conversation_crud_is_user_scoped_and_preserves_selected_documents(client, app, account_headers):
    owner = account_headers(client, "Owner", "conversation-owner@example.test")
    other = account_headers(client, "Other", "conversation-other@example.test")
    seed_indexed_document(app, owner, "private.txt")

    created = client.post("/conversations", headers=owner, json={"document_names": ["private.txt"]})
    assert created.status_code == 201
    conversation = created.json["conversation"]
    conversation_id = conversation["id"]
    assert conversation["document_names"] == ["private.txt"]
    assert client.get("/conversations", headers=owner).json[0]["id"] == conversation_id

    assert client.get(f"/conversations/{conversation_id}", headers=other).status_code == 404
    assert client.patch(f"/conversations/{conversation_id}", headers=other, json={"title": "stolen"}).status_code == 404
    assert client.delete(f"/conversations/{conversation_id}", headers=other).status_code == 404
    assert client.post(
        f"/conversations/{conversation_id}/messages", headers=other,
        json={"content": "read the private file"},
    ).status_code == 404
    assert client.post(
        "/conversations", headers=other,
        json={"document_names": ["private.txt"]},
    ).status_code == 404

    renamed = client.patch(
        f"/conversations/{conversation_id}", headers=owner,
        json={"title": "Private research", "document_names": []},
    )
    assert renamed.status_code == 200
    assert renamed.json["conversation"]["title"] == "Private research"
    assert renamed.json["conversation"]["document_names"] == []
    assert client.delete(f"/conversations/{conversation_id}", headers=owner).status_code == 200
    assert client.get(f"/conversations/{conversation_id}", headers=owner).status_code == 404


def test_multi_document_chat_saves_messages_and_actual_source_metadata(client, app, api_module, monkeypatch, account_headers):
    owner = account_headers(client, "Researcher", "conversation-rag@example.test")
    seed_indexed_document(app, owner, "paper-a.txt")
    seed_indexed_document(app, owner, "paper-b.txt")
    retrieved = []

    def fake_retrieval(names, query, user_id, index_folder, metadata_folder, **kwargs):
        retrieved.append((names, query, user_id, kwargs))
        sources = [
            {"document_name": name, "chunk_index": position, "score": .8, "text": f"Evidence from {name}."}
            for position, name in enumerate(names)
        ]
        context = "\n\n".join(source["text"] for source in sources)
        return context, sources

    class FakeLLMService:
        def __init__(self, provider=None):
            assert provider == "gemini"

        def chat(self, question, context="", history=None):
            assert "Evidence from paper-a.txt" in context
            assert "Evidence from paper-b.txt" in context
            assert question == "Compare the reported study methods."
            assert history == []
            return "## Comparison\nBoth studies report their methods."

    monkeypatch.setattr(api_module, "retrieve_multiple_document_passages", fake_retrieval)
    monkeypatch.setattr(api_module, "LLMService", FakeLLMService)
    created = client.post(
        "/conversations", headers=owner,
        json={"document_names": ["paper-a.txt", "paper-b.txt"]},
    )
    conversation_id = created.json["conversation"]["id"]
    sent = client.post(
        f"/conversations/{conversation_id}/messages", headers=owner,
        json={"content": "Compare the reported study methods."},
    )
    assert sent.status_code == 200
    assert sent.json["assistant_message"]["content"].startswith("## Comparison")
    assert [source["document_name"] for source in sent.json["assistant_message"]["sources"]] == ["paper-a.txt", "paper-b.txt"]
    assert retrieved[0][0] == ["paper-a.txt", "paper-b.txt"]

    history = client.get(f"/conversations/{conversation_id}", headers=owner).json
    assert [message["role"] for message in history["messages"]] == ["user", "assistant"]
    assert history["messages"][1]["status"] == "complete"
    assert history["conversation"]["title"] == "Compare the reported study methods."
    assert client.get("/chat-history", headers=owner).json == []

    with app.app_context():
        conversation = db.session.get(Conversation, conversation_id)
        assert conversation.user_id == int(owner_user_id(owner, app))
        assert Message.query.filter_by(conversation_id=conversation_id).count() == 2


def test_failed_assistant_response_can_be_retried_without_duplicate_user_message(
    client, app, api_module, monkeypatch, account_headers
):
    owner = account_headers(client, "Retry", "conversation-retry@example.test")
    seed_indexed_document(app, owner)
    monkeypatch.setattr(api_module, "provider_sdk_available", lambda _provider: True)
    monkeypatch.setattr(
        api_module, "retrieve_multiple_document_passages",
        lambda *_args, **_kwargs: ("[Source: paper-a.txt | Passage 1]\nA documented fact.", [
            {"document_name": "paper-a.txt", "chunk_index": 0, "score": .9, "text": "A documented fact."},
        ]),
    )
    attempts = {"count": 0}

    class IntermittentLLMService:
        def __init__(self, provider=None):
            assert provider == "groq"

        def chat(self, _question, _context="", history=None):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise RuntimeError("temporary provider failure")
            return "The document states a fact."

    monkeypatch.setattr(api_module, "LLMService", IntermittentLLMService)
    created = client.post("/conversations", headers=owner, json={"document_names": ["paper-a.txt"]})
    conversation_id = created.json["conversation"]["id"]
    failed = client.post(
        f"/conversations/{conversation_id}/messages", headers=owner,
        json={"content": "What does the document state?", "provider": "groq"},
    )
    assert failed.status_code == 503
    assistant_id = failed.json["assistant_message_id"]
    assert client.get(f"/conversations/{conversation_id}", headers=owner).json["messages"][1]["status"] == "failed"

    retried = client.post(
        f"/conversations/{conversation_id}/messages/{assistant_id}/retry", headers=owner,
    )
    assert retried.status_code == 200
    assert retried.json["assistant_message"]["content"] == "The document states a fact."
    assert retried.json["assistant_message"]["provider"] == "groq"
    messages = client.get(f"/conversations/{conversation_id}", headers=owner).json["messages"]
    assert len(messages) == 2
    assert [message["role"] for message in messages] == ["user", "assistant"]
    assert attempts["count"] == 2


def test_summary_and_key_points_use_extracted_content_and_content_hash_cache(client, app, api_module, monkeypatch, account_headers):
    owner = account_headers(client, "Analyst", "analysis@example.test")
    other = account_headers(client, "OtherAnalyst", "analysis-other@example.test")
    seed_indexed_document(app, owner, "findings.txt")
    extracted = {"text": "The report says 18 of 20 samples passed the test."}
    monkeypatch.setattr(api_module, "extract_text", lambda _path: extracted["text"])
    calls = []

    class FakeLLMService:
        def __init__(self, provider=None):
            assert provider == "gemini"

        def analyze_document(self, text, instruction):
            calls.append((text, instruction))
            return f"Evidence-based analysis: {text}"

    monkeypatch.setattr(api_module, "LLMService", FakeLLMService)
    first = client.post("/documents/findings.txt/summary", headers=owner, json={"style": "summary_brief"})
    assert first.status_code == 200
    assert "18 of 20" in first.json["result"]
    assert first.json["cached"] is False
    repeated = client.post("/documents/findings.txt/summary", headers=owner, json={"style": "summary_brief"})
    assert repeated.status_code == 200
    assert repeated.json["cached"] is True
    assert len(calls) == 1

    changed = client.post("/documents/findings.txt/summary", headers=owner, json={"style": "summary_detailed"})
    assert changed.status_code == 200
    assert len(calls) == 2
    extracted["text"] = "The revised report says 19 of 20 samples passed the test."
    invalidated = client.post("/documents/findings.txt/summary", headers=owner, json={"style": "summary_brief"})
    assert invalidated.status_code == 200
    assert "19 of 20" in invalidated.json["result"]
    assert len(calls) == 3

    points = client.post("/documents/findings.txt/key-points", headers=owner, json={})
    assert points.status_code == 200
    assert points.json["analysis_type"] == "key_points"
    assert len(calls) == 4
    assert client.post("/documents/findings.txt/summary", headers=other, json={"style": "summary_brief"}).status_code == 404
    assert client.post("/documents/findings.txt/summary", headers=owner, json={"style": "invented"}).status_code == 400

    with app.app_context():
        assert DocumentAnalysisCache.query.filter_by(user_id=int(owner_user_id(owner, app))).count() == 4
        assert DocumentAnalysisCache.query.filter_by(user_id=int(owner_user_id(other, app))).count() == 0




def test_gemini_503_is_reported_for_chat_and_document_generation(
    client, app, api_module, monkeypatch, account_headers
):
    owner = account_headers(client, "GeminiUnavailable", "gemini-unavailable@example.test")
    seed_indexed_document(app, owner)
    app.config.update(LLM_PROVIDER="gemini", GEMINI_MODEL="gemini-3.8-flash")
    monkeypatch.setattr(
        api_module,
        "retrieve_multiple_document_passages",
        lambda *_args, **_kwargs: (
            "[Source: paper-a.txt | Passage 1] Study A evaluated a water filter on 20 samples.",
            [{"document_name": "paper-a.txt", "chunk_index": 0, "score": .9,
              "text": "Study A evaluated a water filter on 20 samples."}],
        ),
    )

    class GeminiUnavailableError(Exception):
        code = 503

    class FailingLLMService:
        def __init__(self, provider=None):
            assert provider == "gemini"

        def chat(self, *_args, **_kwargs):
            raise GeminiUnavailableError("synthetic provider outage")

        def generate_document(self, *_args, **_kwargs):
            raise GeminiUnavailableError("synthetic provider outage")

    monkeypatch.setattr(api_module, "LLMService", FailingLLMService)
    expected = "Gemini is temporarily unavailable or at capacity. Wait briefly, then retry."
    created = client.post("/conversations", headers=owner, json={"document_names": ["paper-a.txt"]})
    conversation_id = created.json["conversation"]["id"]

    chat_failed = client.post(
        f"/conversations/{conversation_id}/messages",
        headers=owner,
        json={"content": "How many samples were evaluated?"},
    )
    assert chat_failed.status_code == 503
    assert chat_failed.json["message"] == expected
    stored_messages = client.get(f"/conversations/{conversation_id}", headers=owner).json["messages"]
    assert stored_messages[-1]["status"] == "failed"
    assert stored_messages[-1]["content"] == ""

    generation_failed = client.post(
        "/generate", headers=owner, json={"prompt": "Draft a brief."}
    )
    assert generation_failed.status_code == 503
    assert generation_failed.json["message"] == expected
