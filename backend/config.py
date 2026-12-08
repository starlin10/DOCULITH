import os
import re
from datetime import timedelta
from urllib.parse import urlparse

from dotenv import load_dotenv

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
load_dotenv(os.path.join(BACKEND_DIR, ".env"))

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "").strip()


def _validate_model_identifier(provider, model):
    if not model:
        return
    if provider == "gemini":
        valid = re.fullmatch(r"gemini-[A-Za-z0-9][A-Za-z0-9._-]{0,90}", model)
    else:
        # Groq IDs may be namespaced, for example openai/gpt-oss-20b.
        valid = re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,119}", model)
        valid = valid and not model.endswith("/") and "//" not in model
    if not valid:
        raise RuntimeError(f"{provider.upper()}_MODEL must be a valid {provider.title()} model identifier.")


def _csv_setting(name, default=""):
    return [part.strip().rstrip("/") for part in os.getenv(name, default).split(",") if part.strip()]


def build_app_config(app_root, validate_production=True):
    environment = os.getenv("APP_ENV", "development").strip().lower()
    if environment not in {"development", "production", "testing"}:
        raise RuntimeError("APP_ENV must be development, testing, or production.")
    llm_provider = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
    if llm_provider not in {"gemini", "groq"}:
        raise RuntimeError("LLM_PROVIDER must be either gemini or groq.")
    gemini_model = os.getenv("GEMINI_MODEL", "").strip()
    groq_model = os.getenv("GROQ_MODEL", "").strip()
    _validate_model_identifier("gemini", gemini_model)
    _validate_model_identifier("groq", groq_model)

    try:
        max_upload_bytes = int(os.getenv("MAX_UPLOAD_BYTES", 20 * 1024 * 1024))
        token_minutes = int(os.getenv("JWT_ACCESS_TOKEN_MINUTES", "60"))
        proxy_hops = int(os.getenv("TRUSTED_PROXY_HOPS", "0"))
        max_question_chars = int(os.getenv("MAX_QUESTION_CHARS", "4000"))
        max_generation_prompt_chars = int(os.getenv("MAX_GENERATION_PROMPT_CHARS", "12000"))
        max_export_chars = int(os.getenv("MAX_EXPORT_CHARS", "200000"))
        max_conversation_documents = int(os.getenv("MAX_CONVERSATION_DOCUMENTS", "10"))
        max_context_chars = int(os.getenv("MAX_RETRIEVED_CONTEXT_CHARS", "24000"))
        max_analysis_chars = int(os.getenv("MAX_DOCUMENT_ANALYSIS_CHARS", "250000"))
        request_timeout_ms = int(os.getenv(
            "LLM_REQUEST_TIMEOUT_MS", os.getenv("GEMINI_REQUEST_TIMEOUT_MS", "30000")
        ))
        request_attempts = int(os.getenv(
            "LLM_REQUEST_ATTEMPTS", os.getenv("GEMINI_REQUEST_ATTEMPTS", "2")
        ))
    except ValueError as exc:
        raise RuntimeError("Upload, text input, JWT, proxy, and LLM request settings must be integers.") from exc
    if min(max_upload_bytes, token_minutes, max_question_chars, max_generation_prompt_chars, max_export_chars,
           max_conversation_documents, max_context_chars, max_analysis_chars) < 1 or proxy_hops < 0:
        raise RuntimeError("Upload, text input, and JWT limits must be positive; proxy hops cannot be negative.")
    if not 1_000 <= request_timeout_ms <= 120_000:
        raise RuntimeError("LLM_REQUEST_TIMEOUT_MS must be between 1000 and 120000.")
    if not 1 <= request_attempts <= 3:
        raise RuntimeError("LLM_REQUEST_ATTEMPTS must be between 1 and 3.")

    configured_data_root = os.getenv("DOCUMIND_DATA_DIR", "").strip()
    data_root = os.path.abspath(configured_data_root or app_root)
    cookie_samesite = os.getenv("JWT_COOKIE_SAMESITE", "Lax").strip().capitalize()
    if cookie_samesite not in {"Lax", "Strict", "None"}:
        raise RuntimeError("JWT_COOKIE_SAMESITE must be Lax, Strict, or None.")
    cookie_domain = os.getenv("JWT_COOKIE_DOMAIN", "").strip() or None
    config = {
        "APP_ENV": environment,
        "LLM_PROVIDER": llm_provider,
        "GEMINI_MODEL": gemini_model,
        "GROQ_MODEL": groq_model,
        "JWT_SECRET_KEY": os.getenv("JWT_SECRET_KEY"),
        "JWT_ACCESS_TOKEN_EXPIRES": timedelta(minutes=token_minutes),
        "JWT_TOKEN_LOCATION": ["headers"],
        "JWT_COOKIE_SECURE": environment == "production",
        "JWT_COOKIE_SAMESITE": cookie_samesite,
        "JWT_COOKIE_DOMAIN": cookie_domain,
        "JWT_COOKIE_CSRF_PROTECT": True,
        "JWT_ACCESS_COOKIE_PATH": "/",
        "JWT_ACCESS_CSRF_HEADER_NAME": "X-CSRF-TOKEN",
        "SQLALCHEMY_DATABASE_URI": os.getenv("DATABASE_URL", "sqlite:///database.db"),
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
        "MAX_CONTENT_LENGTH": max_upload_bytes,
        "MAX_QUESTION_CHARS": max_question_chars,
        "MAX_GENERATION_PROMPT_CHARS": max_generation_prompt_chars,
        "MAX_EXPORT_CHARS": max_export_chars,
        "MAX_CONVERSATION_DOCUMENTS": max_conversation_documents,
        "MAX_RETRIEVED_CONTEXT_CHARS": max_context_chars,
        "MAX_DOCUMENT_ANALYSIS_CHARS": max_analysis_chars,
        "LLM_REQUEST_TIMEOUT_MS": request_timeout_ms,
        "LLM_REQUEST_ATTEMPTS": request_attempts,
        # Keep aliases for deployments using the original Gemini setting names.
        "GEMINI_REQUEST_TIMEOUT_MS": request_timeout_ms,
        "GEMINI_REQUEST_ATTEMPTS": request_attempts,
        "CORS_ORIGINS": _csv_setting(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174",
        ),
        "TRUSTED_HOSTS": [host.lower() for host in _csv_setting("TRUSTED_HOSTS")] or None,
        "TRUSTED_PROXY_HOPS": proxy_hops,
        "RATELIMIT_STORAGE_URI": os.getenv("RATELIMIT_STORAGE_URI", "memory://"),
        "UPLOAD_FOLDER": os.path.abspath(os.getenv("UPLOAD_FOLDER", os.path.join(data_root, "uploads"))),
        "INDEX_FOLDER": os.path.abspath(os.getenv("INDEX_FOLDER", os.path.join(data_root, "indexes"))),
        "METADATA_FOLDER": os.path.abspath(os.getenv("METADATA_FOLDER", os.path.join(data_root, "metadata"))),
        "STAGING_FOLDER": os.path.abspath(os.getenv("STAGING_FOLDER", os.path.join(data_root, ".staging"))),
        "AUTO_CREATE_DB": os.getenv("AUTO_CREATE_DB", "true").strip().lower() in {"1", "true", "yes"},
    }
    if environment == "production" and validate_production:
        _validate_production_config(config, app_root)
        config["AUTO_CREATE_DB"] = False
        config["JWT_TOKEN_LOCATION"] = ["cookies"]
    return config


def _validate_production_config(config, app_root):
    problems = []
    secret = config["JWT_SECRET_KEY"] or ""
    if len(secret.encode("utf-8")) < 64 or secret.startswith("replace-with-"):
        problems.append("JWT_SECRET_KEY must be a randomly generated secret of at least 64 bytes")
    if config["JWT_ACCESS_TOKEN_EXPIRES"] > timedelta(hours=1):
        problems.append("JWT_ACCESS_TOKEN_MINUTES cannot exceed 60 in production")

    database_url = config["SQLALCHEMY_DATABASE_URI"]
    if not database_url.startswith("postgresql+psycopg://"):
        problems.append("DATABASE_URL must use PostgreSQL through the psycopg driver")
    provider = config["LLM_PROVIDER"]
    if not config[f"{provider.upper()}_MODEL"]:
        problems.append(f"{provider.upper()}_MODEL is required")
    if not os.getenv(f"{provider.upper()}_API_KEY"):
        problems.append(f"{provider.upper()}_API_KEY is required")

    origins = config["CORS_ORIGINS"]
    if not origins or "*" in origins:
        problems.append("CORS_ORIGINS must contain exact HTTPS origins and cannot contain *")
    for origin in origins:
        parsed = urlparse(origin)
        if parsed.scheme != "https" or not parsed.netloc or parsed.path not in {"", "/"}:
            problems.append("every CORS_ORIGINS entry must be an exact HTTPS origin")
            break

    hosts = config["TRUSTED_HOSTS"] or []
    if not hosts or any("*" in host or "://" in host or "/" in host for host in hosts):
        problems.append("TRUSTED_HOSTS must list exact hostnames without schemes, paths, or wildcards")
    elif any(urlparse(origin).hostname not in hosts for origin in origins):
        problems.append("every CORS frontend hostname must also appear in TRUSTED_HOSTS")

    cookie_domain = config["JWT_COOKIE_DOMAIN"]
    frontend_hosts = {urlparse(origin).hostname for origin in origins}
    if cookie_domain:
        normalized_domain = cookie_domain.lstrip(".").lower()
        labels = normalized_domain.split(".")
        valid_domain = len(labels) >= 2 and all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in labels
        )
        if not valid_domain:
            problems.append("JWT_COOKIE_DOMAIN must be a DNS domain, optionally beginning with a dot")
        elif any(
            host != normalized_domain and not host.endswith("." + normalized_domain)
            for host in [*hosts, *frontend_hosts]
        ):
            problems.append("JWT_COOKIE_DOMAIN must be a parent domain of every frontend and API hostname")
    elif any(host not in frontend_hosts for host in hosts) or len(frontend_hosts) > 1:
        problems.append("JWT_COOKIE_DOMAIN is required when the frontend and API use separate hostnames; use custom subdomains under one domain")

    storage_uri = config["RATELIMIT_STORAGE_URI"]
    if not storage_uri.startswith(("redis://", "rediss://")):
        problems.append("RATELIMIT_STORAGE_URI must point to a shared Redis service")

    data_root = os.getenv("DOCUMIND_DATA_DIR", "").strip()
    if not data_root:
        problems.append("DOCUMIND_DATA_DIR must point to a persistent data volume outside the application checkout")
    else:
        resolved_root = os.path.abspath(data_root)
        resolved_app_root = os.path.dirname(os.path.abspath(app_root))
        try:
            inside_checkout = os.path.commonpath([resolved_root, resolved_app_root]) == resolved_app_root
        except ValueError:
            inside_checkout = False
        if inside_checkout:
            problems.append("DOCUMIND_DATA_DIR must be outside the application checkout")
        for key in ("UPLOAD_FOLDER", "INDEX_FOLDER", "METADATA_FOLDER", "STAGING_FOLDER"):
            try:
                inside_data_root = os.path.commonpath([config[key], resolved_root]) == resolved_root
            except ValueError:
                inside_data_root = False
            if not inside_data_root:
                problems.append(f"{key} must remain inside DOCUMIND_DATA_DIR")

    if problems:
        formatted = "\n - ".join(problems)
        raise RuntimeError(f"Invalid production configuration:\n - {formatted}")
