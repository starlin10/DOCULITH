"""Isolated API fixtures: every test writes only inside pytest's temporary path."""

import os

# Importing app.py creates its WSGI application. Keep that import from
# auto-creating a database in the developer's local backend/instance folder.
os.environ["APP_ENV"] = "testing"
os.environ["JWT_SECRET_KEY"] = "pytest-only-secret-that-must-never-be-used-outside-tests"

import pytest


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCUMIND_DATA_DIR", str(tmp_path / "module-data"))
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "pytest-gemini-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test-model")
    monkeypatch.setenv("GROQ_API_KEY", "pytest-groq-key")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")
    from app import create_app, db

    data_root = tmp_path / "data"
    config = {
        "TESTING": True,
        "APP_ENV": "testing",
        "JWT_SECRET_KEY": "test-secret-key-that-is-not-used-outside-tests",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'test.sqlite'}",
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "AUTO_CREATE_DB": False,
        "RATELIMIT_ENABLED": False,
        "UPLOAD_FOLDER": str(data_root / "uploads"),
        "INDEX_FOLDER": str(data_root / "indexes"),
        "METADATA_FOLDER": str(data_root / "metadata"),
        "STAGING_FOLDER": str(data_root / ".staging"),
        "CORS_ORIGINS": ["http://localhost:5173"],
        "LLM_PROVIDER": "gemini",
        "GEMINI_MODEL": "gemini-test-model",
        "GROQ_MODEL": "openai/gpt-oss-20b",
        "MAX_CONTENT_LENGTH": 20 * 1024 * 1024,
        "MAX_QUESTION_CHARS": 64,
        "MAX_GENERATION_PROMPT_CHARS": 128,
        "MAX_EXPORT_CHARS": 4096,
    }
    application = create_app(config)
    with application.app_context():
        db.create_all()

    yield application

    with application.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def api_module(app):
    import app as module

    return module


@pytest.fixture
def client(app):
    return app.test_client()


def create_account(client, username="Casey", email="casey@example.test", password="correct-horse-1"):
    created = client.post(
        "/register",
        json={"username": username, "email": email, "password": password},
    )
    assert created.status_code == 201
    signed_in = client.post("/login", json={"email": email, "password": password})
    assert signed_in.status_code == 200
    return {"Authorization": f"Bearer {signed_in.json['access_token']}"}


@pytest.fixture
def account_headers():
    return create_account
