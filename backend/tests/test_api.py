"""API contract and ownership tests; LLM output is mocked in these tests."""

from io import BytesIO
from pathlib import Path

import bcrypt
from sqlalchemy import inspect
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from models import User, db


def test_registration_login_and_duplicate_account(client, app):
    malformed = client.post("/register", json=["not", "an", "object"])
    assert malformed.status_code == 400

    created = client.post(
        "/register",
        json={"username": "Casey", "email": "CASEY@example.test", "password": "correct-horse-1"},
    )
    assert created.status_code == 201

    with app.app_context():
        user = User.query.filter_by(email="casey@example.test").one()
        assert bcrypt.checkpw(b"correct-horse-1", user.password.encode())
        assert user.password != "correct-horse-1"

    duplicate = client.post(
        "/register",
        json={"username": "Another", "email": "casey@example.test", "password": "correct-horse-2"},
    )
    assert duplicate.status_code == 409

    signed_in = client.post("/login", json={"email": "casey@example.test", "password": "correct-horse-1"})
    assert signed_in.status_code == 200
    assert signed_in.json["access_token"]
    assert client.post("/login", json={"email": "casey@example.test", "password": "incorrect-password"}).status_code == 401


def test_registration_unique_constraint_race_returns_conflict(client, monkeypatch):
    def conflicting_commit(_self):
        raise IntegrityError("INSERT", {}, Exception("unique constraint"))

    monkeypatch.setattr(Session, "commit", conflicting_commit)
    response = client.post(
        "/register",
        json={"username": "Race", "email": "race@example.test", "password": "correct-horse-3"},
    )
    assert response.status_code == 409
    assert "already exists" in response.json["message"]


def test_document_upload_search_history_and_cross_user_isolation(client, app, api_module, monkeypatch, account_headers):
    owner = account_headers(client, "Owner", "owner@example.test")
    other = account_headers(client, "Other", "other@example.test")

    monkeypatch.setattr(api_module, "extract_text", lambda _path: "The launch date is 12 April 2027.")
    monkeypatch.setattr(api_module, "create_embeddings", lambda chunks: [["synthetic-vector"] for _ in chunks])
    monkeypatch.setattr(api_module, "create_faiss_index", lambda embeddings: embeddings)

    def save_test_index(_index, name, folder):
        target = Path(folder)
        target.mkdir(parents=True, exist_ok=True)
        (target / f"{name}.index").write_bytes(b"synthetic-index")

    def save_test_chunks(chunks, name, folder):
        target = Path(folder)
        target.mkdir(parents=True, exist_ok=True)
        (target / f"{name}.pkl").write_bytes("\n".join(chunks).encode())

    monkeypatch.setattr(api_module, "save_faiss_index", save_test_index)
    monkeypatch.setattr(api_module, "save_chunks", save_test_chunks)

    upload = client.post(
        "/upload",
        headers=owner,
        data={"file": (BytesIO(b"The launch date is 12 April 2027."), "project.txt")},
        content_type="multipart/form-data",
    )
    assert upload.status_code == 201
    assert upload.json["chunks"] == 1

    owner_documents = client.get("/documents", headers=owner)
    assert owner_documents.status_code == 200
    assert owner_documents.json[0]["name"] == "project.txt"
    assert owner_documents.json[0]["indexed"] is True
    assert client.get("/documents", headers=other).json == []
    assert client.get("/chunks/project.txt", headers=owner).json["chunks"] == ["The launch date is 12 April 2027."]
    assert client.get("/chunks/project.txt", headers=other).status_code == 404
    assert client.delete("/documents/project.txt", headers=other).status_code == 404

    monkeypatch.setattr(
        api_module,
        "answer_question_with_sources",
        lambda *_args: ("The launch date is 12 April 2027.", ["The launch date is 12 April 2027."]),
    )
    asked = client.post("/ask/project.txt", headers=owner, json={"question": "When is launch?"})
    assert asked.status_code == 200
    assert asked.json["sources"] == ["The launch date is 12 April 2027."]
    saved_history = client.get("/chat-history", headers=owner).json
    assert saved_history[0]["answer"] == asked.json["answer"]
    assert saved_history[0]["created_at"].endswith("Z")
    assert client.get("/chat-history", headers=other).json == []

    with app.app_context():
        assert (tmp_path_path(app.config["UPLOAD_FOLDER"], owner_user_id(owner))).is_file()


def owner_user_id(headers):
    token = headers["Authorization"].removeprefix("Bearer ")
    from flask_jwt_extended import decode_token

    return decode_token(token)["sub"]


def tmp_path_path(upload_root, user_id):
    from pathlib import Path

    return Path(upload_root) / str(user_id) / "project.txt"


def test_generation_and_export_limits_are_explicit(client, app, api_module, monkeypatch, account_headers):
    headers = account_headers(client)

    class FakeLLMService:
        def __init__(self, provider=None):
            assert provider == app.config["LLM_PROVIDER"]

        def generate_document(self, prompt, context=""):
            assert prompt == "Write a project update"
            assert context == ""
            return "Project update draft"

    monkeypatch.setattr(api_module, "LLMService", FakeLLMService)
    generated = client.post("/generate", headers=headers, json={"prompt": "Write a project update"})
    assert generated.status_code == 200
    assert generated.json["content"] == "Project update draft"
    assert generated.json["provider"] == app.config["LLM_PROVIDER"]

    too_long_prompt = client.post("/generate", headers=headers, json={"prompt": "x" * 129})
    assert too_long_prompt.status_code == 413

    too_long_question = client.post("/ask/anything.txt", headers=headers, json={"question": "x" * 65})
    assert too_long_question.status_code == 413

    bad_content_type = client.post("/export", headers=headers, json={"content": ["not", "text"]})
    assert bad_content_type.status_code == 400

    too_long_export = client.post("/export", headers=headers, json={"content": "x" * 4097})
    assert too_long_export.status_code == 413

    pdf = client.post("/export", headers=headers, json={"content": "A short draft", "format": "pdf"})
    assert pdf.status_code == 200
    assert pdf.data.startswith(b"%PDF")

    docx = client.post("/export", headers=headers, json={"content": "A short draft", "format": "docx"})
    assert docx.status_code == 200
    assert docx.data.startswith(b"PK")


def test_generation_provider_errors_are_scoped_and_do_not_expose_secrets(client, app, api_module, monkeypatch, account_headers):
    headers = account_headers(client)
    app.config.update(LLM_PROVIDER="groq", GROQ_MODEL="openai/gpt-oss-20b")
    monkeypatch.setattr(api_module, "provider_sdk_available", lambda _provider: True)

    class FakeRateLimitError(Exception):
        status_code = 429

    class FailingLLMService:
        def __init__(self, provider=None):
            assert provider == "groq"

        def generate_document(self, _prompt, _context=""):
            raise FakeRateLimitError("private-test-api-key must not appear in client response")

    monkeypatch.setattr(api_module, "LLMService", FailingLLMService)
    response = client.post("/generate", headers=headers, json={"prompt": "Write a short report"})

    assert response.status_code == 503
    assert response.json["message"] == "Groq rate limit reached. Wait briefly, then retry."
    assert "private-test-api-key" not in response.get_data(as_text=True)


def test_protected_routes_require_authentication(client):
    assert client.get("/documents").status_code == 401
    assert client.get("/chat-history").status_code == 401


def test_initial_migration_applies_to_a_fresh_database(app):
    with app.app_context():
        db.drop_all()

    result = app.test_cli_runner().invoke(args=["db", "upgrade"])
    assert result.exit_code == 0, result.output

    with app.app_context():
        inspector = inspect(db.engine)
        assert inspector.has_table("user")
        assert inspector.has_table("chat_history")
        assert "ix_chat_history_user_created_at" in {
            index["name"] for index in inspector.get_indexes("chat_history")
        }
        assert "provider" in {column["name"] for column in inspector.get_columns("message")}


def test_production_cookie_auth_requires_csrf_and_uses_secure_cookies(client, app):
    app.config.update(
        APP_ENV="production",
        JWT_TOKEN_LOCATION=["cookies"],
        JWT_COOKIE_SECURE=True,
        JWT_COOKIE_CSRF_PROTECT=True,
        JWT_COOKIE_SAMESITE="Lax",
    )
    client.post(
        "/register",
        json={"username": "Cookie", "email": "cookie@example.test", "password": "correct-horse-4"},
    )
    signed_in = client.post(
        "/login",
        json={"email": "cookie@example.test", "password": "correct-horse-4"},
        base_url="https://localhost",
    )
    assert signed_in.status_code == 200
    assert "access_token" not in signed_in.json
    assert client.get("/documents", base_url="https://localhost").status_code == 200

    cookie_headers = signed_in.headers.getlist("Set-Cookie")
    assert any("access_token_cookie=" in header and "HttpOnly" in header and "Secure" in header for header in cookie_headers)
    csrf_cookie = client.get_cookie("csrf_access_token", domain="localhost")
    assert csrf_cookie is not None

    rejected_logout = client.post("/logout", base_url="https://localhost")
    assert rejected_logout.status_code == 401
    logged_out = client.post(
        "/logout",
        headers={"X-CSRF-TOKEN": csrf_cookie.value},
        base_url="https://localhost",
    )
    assert logged_out.status_code == 200
