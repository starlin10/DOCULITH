"""Fail-closed production configuration checks."""

import pytest

from config import build_app_config


def production_environment(monkeypatch, tmp_path):
    checkout = tmp_path / "checkout" / "backend"
    data = tmp_path / "persistent-data"
    checkout.mkdir(parents=True)
    data.mkdir()
    values = {
        "APP_ENV": "production",
        "JWT_SECRET_KEY": "s" * 64,
        "JWT_ACCESS_TOKEN_MINUTES": "60",
        "DATABASE_URL": "postgresql+psycopg://documind:secret@postgres/documind",
        "GEMINI_API_KEY": "test-provider-key",
        "GEMINI_MODEL": "gemini-3.8-flash",
        "LLM_PROVIDER": "gemini",
        "CORS_ORIGINS": "https://documind.example.test",
        "TRUSTED_HOSTS": "documind.example.test",
        "RATELIMIT_STORAGE_URI": "redis://redis:6379/0",
        "DOCUMIND_DATA_DIR": str(data),
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    return checkout, data


def test_valid_production_configuration_requires_shared_services(monkeypatch, tmp_path):
    checkout, data = production_environment(monkeypatch, tmp_path)
    config = build_app_config(str(checkout))

    assert config["APP_ENV"] == "production"
    assert config["AUTO_CREATE_DB"] is False
    assert config["JWT_TOKEN_LOCATION"] == ["cookies"]
    assert config["UPLOAD_FOLDER"].startswith(str(data))
    assert config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql+psycopg://")
    assert config["LLM_PROVIDER"] == "gemini"
    assert config["GEMINI_MODEL"] == "gemini-3.8-flash"
    assert config["LLM_REQUEST_TIMEOUT_MS"] == 60_000
    assert config["LLM_REQUEST_ATTEMPTS"] == 3


def test_valid_groq_production_configuration_uses_groq_credentials(monkeypatch, tmp_path):
    checkout, _data = production_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    monkeypatch.setenv("GROQ_MODEL", "openai/gpt-oss-20b")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    config = build_app_config(str(checkout))

    assert config["LLM_PROVIDER"] == "groq"
    assert config["GROQ_MODEL"] == "openai/gpt-oss-20b"


def test_split_frontend_and_api_require_shared_parent_cookie_domain(monkeypatch, tmp_path):
    checkout, _data = production_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("CORS_ORIGINS", "https://app.documind.example.test")
    monkeypatch.setenv("TRUSTED_HOSTS", "app.documind.example.test,api.documind.example.test")
    monkeypatch.setenv("JWT_COOKIE_DOMAIN", ".documind.example.test")

    config = build_app_config(str(checkout))

    assert config["JWT_COOKIE_DOMAIN"] == ".documind.example.test"
    assert config["JWT_COOKIE_SAMESITE"] == "Lax"


def test_split_frontend_and_api_without_parent_cookie_domain_fail_closed(monkeypatch, tmp_path):
    checkout, _data = production_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("CORS_ORIGINS", "https://app.documind.example.test")
    monkeypatch.setenv("TRUSTED_HOSTS", "app.documind.example.test,api.documind.example.test")
    monkeypatch.delenv("JWT_COOKIE_DOMAIN", raising=False)

    with pytest.raises(RuntimeError, match="JWT_COOKIE_DOMAIN is required"):
        build_app_config(str(checkout))


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("CORS_ORIGINS", "*", "exact HTTPS origins"),
        ("RATELIMIT_STORAGE_URI", "memory://", "shared Redis"),
        ("JWT_ACCESS_TOKEN_MINUTES", "120", "cannot exceed 60"),
        ("GEMINI_REQUEST_TIMEOUT_MS", "500", "between 1000 and 120000"),
        ("GEMINI_REQUEST_ATTEMPTS", "4", "between 1 and 3"),
        ("LLM_PROVIDER", "arbitrary", "LLM_PROVIDER must be either gemini or groq"),
    ],
)
def test_invalid_production_configuration_fails_closed(monkeypatch, tmp_path, name, value, message):
    checkout, _data = production_environment(monkeypatch, tmp_path)
    monkeypatch.setenv(name, value)

    with pytest.raises(RuntimeError, match=message):
        build_app_config(str(checkout))
