import importlib.util
import os
import re
import hashlib
import tempfile
import threading
import time
from datetime import datetime, timezone

import bcrypt
from dotenv import load_dotenv
from flask import Flask, current_app, jsonify, request, send_file
from flask_cors import CORS
from flask_jwt_extended import (
    JWTManager, create_access_token, get_jwt_identity, jwt_required,
    set_access_cookies, unset_jwt_cookies,
)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_migrate import Migrate
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

from config import build_app_config
from document_analysis import ANALYSIS_MODES, analyze_document_text
from document_exporter import export_to_docx, export_to_pdf
from document_processor import (
    chunk_text, create_embeddings, create_faiss_index, extract_text,
    save_faiss_index, save_chunks,
)
from llm.llm_service import LLMService
from models import ChatHistory, Conversation, DocumentAnalysisCache, Message, User, db
from performance import logger as performance_logger
from rag_service import (
    NoRetrievedPassagesError,
    answer_question_with_sources,
    retrieve_document_passages,
    retrieve_multiple_document_passages,
)

SUPPORTED_LLM_PROVIDERS = ("gemini", "groq")
PROVIDER_DETAILS = {
    "gemini": ("Gemini", "GEMINI_API_KEY", "GEMINI_MODEL", "google.genai"),
    "groq": ("Groq", "GROQ_API_KEY", "GROQ_MODEL", "groq"),
}


def provider_sdk_available(provider):
    details = PROVIDER_DETAILS.get(provider)
    if not details:
        return False
    try:
        return importlib.util.find_spec(details[3]) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
ALLOWED_EXTENSIONS = {"pdf", "docx", "txt"}
upload_replace_lock = threading.Lock()
migrate = Migrate()
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[],
    headers_enabled=True,
    swallow_errors=False,
)


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(build_app_config(app.root_path, validate_production=test_config is None))
    if test_config:
        app.config.update(test_config)
    if not app.config.get("JWT_SECRET_KEY"):
        raise RuntimeError("Set JWT_SECRET_KEY in the backend environment.")

    CORS(
        app,
        origins=app.config["CORS_ORIGINS"],
        allow_headers=["Content-Type", "Authorization", "X-CSRF-TOKEN"],
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        supports_credentials=True,
    )
    if app.config["TRUSTED_PROXY_HOPS"]:
        hops = app.config["TRUSTED_PROXY_HOPS"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops, x_port=hops)

    for folder_key in ("UPLOAD_FOLDER", "INDEX_FOLDER", "METADATA_FOLDER", "STAGING_FOLDER"):
        os.makedirs(app.config[folder_key], exist_ok=True)

    db.init_app(app)
    migrate.init_app(app, db)
    JWTManager(app)
    limiter.init_app(app)
    redis_health_client = None
    if app.config["RATELIMIT_STORAGE_URI"].startswith(("redis://", "rediss://")):
        from redis import Redis
        redis_health_client = Redis.from_url(
            app.config["RATELIMIT_STORAGE_URI"],
            socket_connect_timeout=2,
            socket_timeout=2,
        )

    def error(message, status):
        return jsonify(message=message), status

    def json_payload():
        payload = request.get_json(silent=True)
        return payload if isinstance(payload, dict) else {}

    def provider_error_message(provider, exc):
        provider = (provider or "").lower()
        code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
        try:
            code = int(code)
        except (TypeError, ValueError):
            code = None

        if provider == "gemini":
            if code == 429:
                return "Gemini rate limit reached. Check the project quota, then retry."
            if code in {401, 403}:
                return "Gemini rejected the API key or project permissions. Check the backend configuration."
            if code == 404:
                return "Gemini could not find the configured model. Check GEMINI_MODEL in the backend environment."
            if code == 504:
                return "Gemini returned HTTP 504 because generation exceeded the API processing deadline. Retry shortly; repeated 504s require provider-side investigation."
            if code == 408 or "timeout" in type(exc).__name__.lower():
                return "Gemini request timed out before a response was received. Retry with a shorter request."
            if code == 500:
                return "Gemini returned an internal HTTP 500 error. Retry once; if it persists, check provider status."
            if code in {502, 503}:
                return "Gemini is temporarily unavailable or at capacity. Wait briefly, then retry."
            return f"Gemini request failed ({type(exc).__name__}). See the backend log for details."
        if provider == "groq":
            if code == 429:
                return "Groq rate limit reached. Wait briefly, then retry."
            if code in {500, 502, 503, 504}:
                return "Groq is temporarily unavailable or at capacity. Wait briefly, then retry."
            if code in {401, 403}:
                return "Groq rejected the API key or project permissions. Check the backend configuration."
            if code == 404:
                return "Groq could not find the configured model. Check GROQ_MODEL in the backend environment."
            if "timeout" in type(exc).__name__.lower():
                return "Groq request timed out. Wait briefly, then retry."
            return f"Groq request failed ({type(exc).__name__}). See the backend log for details."

        return f"The {provider or 'AI provider'} request failed ({type(exc).__name__}). See the backend log for details."

    def active_provider_settings(provider=None):
        provider = provider or app.config["LLM_PROVIDER"]
        return provider, app.config[f"{provider.upper()}_MODEL"]

    def provider_status(provider):
        display_name, key_name, model_name, _sdk_module = PROVIDER_DETAILS[provider]
        key_configured = bool(os.getenv(key_name, "").strip())
        model_configured = bool(str(app.config.get(model_name, "")).strip())
        sdk_ready = provider_sdk_available(provider)
        requirements = []
        if not key_configured:
            requirements.append(f"Set {key_name} in the backend environment.")
        if not model_configured:
            requirements.append(f"Set {model_name} in the backend environment.")
        if not sdk_ready:
            requirements.append(f"The {display_name} SDK is not installed in the backend environment.")
        reason = " ".join(requirements) or None
        return {
            "id": provider,
            "display_name": display_name,
            "configured": key_configured and model_configured,
            "available": key_configured and model_configured and sdk_ready,
            "reason": reason,
        }

    def resolve_provider(requested_provider=None):
        if requested_provider is None:
            provider = app.config["LLM_PROVIDER"]
        elif not isinstance(requested_provider, str):
            return None, error("Provider must be either gemini or groq.", 400)
        else:
            provider = requested_provider.strip().lower()
        if provider not in SUPPORTED_LLM_PROVIDERS:
            return None, error("Unsupported provider. Choose gemini or groq.", 400)
        status = provider_status(provider)
        if not status["available"]:
            return None, error(status["reason"], 503)
        return provider, None

    def user_directory(user_id):
        path = os.path.join(app.config["UPLOAD_FOLDER"], str(user_id))
        os.makedirs(path, exist_ok=True)
        return path

    def owned_file(filename, user_id):
        if not isinstance(filename, str):
            return None
        safe_name = secure_filename(filename or "")
        if not safe_name or safe_name != filename:
            return None
        path = os.path.abspath(os.path.join(user_directory(user_id), safe_name))
        if os.path.commonpath([path, os.path.abspath(user_directory(user_id))]) != os.path.abspath(user_directory(user_id)):
            return None
        return path if os.path.isfile(path) else None

    def indexed_document_paths(filename, user_id):
        path = owned_file(filename, user_id)
        if not path:
            return None
        key = f"user_{user_id}_{os.path.splitext(filename)[0]}"
        index_path = os.path.join(app.config["INDEX_FOLDER"], secure_filename(key) + ".index")
        metadata_path = os.path.join(app.config["METADATA_FOLDER"], secure_filename(key) + ".pkl")
        return path if os.path.isfile(index_path) and os.path.isfile(metadata_path) else None

    def validate_document_names(raw_names, user_id, allow_empty=False):
        if not isinstance(raw_names, list):
            return None, error("Document selection must be a list of document names.", 400)
        if any(not isinstance(name, str) for name in raw_names):
            return None, error("Every selected document name must be text.", 400)
        names = list(dict.fromkeys(raw_names))
        if len(names) > app.config["MAX_CONVERSATION_DOCUMENTS"]:
            return None, error(
                f"Select no more than {app.config['MAX_CONVERSATION_DOCUMENTS']} documents.", 400
            )
        if not names and not allow_empty:
            return None, error("Select at least one indexed document to continue.", 400)
        for name in names:
            if not isinstance(name, str) or not indexed_document_paths(name, user_id):
                return None, error("A selected document is missing, not indexed, or not accessible.", 404)
        return names, None

    def utc_string(value):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat().replace("+00:00", "Z")

    def serialize_message(message):
        return {
            "id": message.id,
            "reply_to_id": message.reply_to_id,
            "role": message.role,
            "content": message.content,
            "status": message.status,
            "action": message.action,
            "provider": message.provider,
            "sources": message.sources or [],
            "created_at": utc_string(message.created_at),
        }

    def serialize_conversation(conversation):
        return {
            "id": conversation.id,
            "title": conversation.title,
            "document_names": conversation.document_names or [],
            "created_at": utc_string(conversation.created_at),
            "updated_at": utc_string(conversation.updated_at),
        }

    def owned_conversation(conversation_id, user_id):
        return Conversation.query.filter_by(id=conversation_id, user_id=int(user_id)).first()

    def analyze_with_cache(path, filename, user_id, mode, provider=None):
        text = extract_text(path)
        if not text.strip():
            raise ValueError("No readable text was found in this document.")
        if len(text) > app.config["MAX_DOCUMENT_ANALYSIS_CHARS"]:
            raise OverflowError(
                f"Document text exceeds the {app.config['MAX_DOCUMENT_ANALYSIS_CHARS']:,} character analysis limit."
            )
        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        provider, model = active_provider_settings(provider)
        model_key = f"{provider}:{model}"
        cache = DocumentAnalysisCache.query.filter_by(
            user_id=int(user_id), document_name=filename, content_hash=content_hash,
            analysis_type=mode, model_name=model_key,
        ).first()
        if cache:
            return cache.result, True
        result = analyze_document_text(text, mode, llm_service=LLMService(provider))
        cache = DocumentAnalysisCache(
            user_id=int(user_id), document_name=filename, content_hash=content_hash,
            analysis_type=mode, model_name=model_key, result=result,
        )
        db.session.add(cache)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            existing = DocumentAnalysisCache.query.filter_by(
                user_id=int(user_id), document_name=filename, content_hash=content_hash,
                analysis_type=mode, model_name=model_key,
            ).first()
            if existing:
                return existing.result, True
            raise
        return result, False

    @app.get("/")
    def home():
        return jsonify(message="Backend is working")

    @app.get("/health/live")
    def health_live():
        return jsonify(status="ok")

    @app.get("/llm/providers")
    @jwt_required()
    def get_llm_providers():
        return jsonify(
            default_provider=app.config["LLM_PROVIDER"],
            providers=[provider_status(provider) for provider in SUPPORTED_LLM_PROVIDERS],
        )

    @app.get("/health/ready")
    def health_ready():
        try:
            db.session.execute(text("SELECT 1"))
            required_folders = ("UPLOAD_FOLDER", "INDEX_FOLDER", "METADATA_FOLDER", "STAGING_FOLDER")
            if any(not os.path.isdir(app.config[key]) for key in required_folders):
                raise OSError("A configured data directory is unavailable.")
            if redis_health_client is not None:
                redis_health_client.ping()
        except Exception:
            app.logger.exception("Readiness check failed")
            return jsonify(status="unavailable"), 503
        return jsonify(status="ready")

    @app.post("/register")
    @limiter.limit("5 per hour")
    def register():
        data = json_payload()
        username = str(data.get("username", "")).strip()
        email = str(data.get("email", "")).strip().lower()
        password = data.get("password", "")
        if not username or len(username) > 100 or len(email) > 120 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or not isinstance(password, str) or not 8 <= len(password.encode("utf-8")) <= 72:
            return error("Enter a username, valid email, and password between 8 and 72 characters.", 400)
        if User.query.filter((User.email == email) | (User.username == username)).first():
            return error("An account with that email or username already exists.", 409)
        user = User(username=username, email=email, password=bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode())
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            # The unique constraint is the final guard when simultaneous
            # registrations race past the pre-insert lookup.
            db.session.rollback()
            return error("An account with that email or username already exists.", 409)
        return jsonify(message="Account created successfully."), 201

    @app.post("/login")
    @limiter.limit("10 per minute")
    def login():
        data = json_payload()
        email = str(data.get("email", "")).strip().lower()
        password = data.get("password", "")
        user = User.query.filter_by(email=email).first()
        if not user or not isinstance(password, str) or len(password.encode("utf-8")) > 72 or not bcrypt.checkpw(password.encode(), user.password.encode()):
            return error("Email or password is incorrect.", 401)
        token = create_access_token(identity=str(user.id))
        response_body = {"message": "Login successful", "user": {"id": user.id, "username": user.username, "email": user.email}}
        if app.config["APP_ENV"] == "production":
            response = jsonify(response_body)
            set_access_cookies(response, token)
            return response
        response_body["access_token"] = token
        return jsonify(response_body)

    @app.post("/logout")
    @jwt_required()
    def logout():
        response = jsonify(message="Signed out.")
        unset_jwt_cookies(response)
        return response

    @app.post("/upload")
    @jwt_required()
    @limiter.limit("10 per hour")
    def upload_file():
        request_started = time.perf_counter()
        file = request.files.get("file")
        if not file or not file.filename:
            return error("Choose a file to upload.", 400)
        filename = secure_filename(file.filename)
        extension = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
        if not filename or extension not in ALLOWED_EXTENSIONS:
            return error("Supported file types are PDF, DOCX, and TXT.", 400)
        performance_logger.info("operation=upload stage=validation duration_ms=%.1f", (time.perf_counter() - request_started) * 1000)
        folder = user_directory(get_jwt_identity())
        path = os.path.join(folder, filename)
        doc_key = f"user_{get_jwt_identity()}_{os.path.splitext(filename)[0]}"
        index_name = secure_filename(doc_key) + ".index"
        metadata_name = secure_filename(doc_key) + ".pkl"
        try:
            os.makedirs(app.config["INDEX_FOLDER"], exist_ok=True)
            os.makedirs(app.config["METADATA_FOLDER"], exist_ok=True)
            # Stage the replacement and its search artifacts first. A failed
            # retry with the same name must not delete the user's prior file.
            with tempfile.TemporaryDirectory(prefix="documind-upload-", dir=app.config["STAGING_FOLDER"]) as staging:
                staged_upload = os.path.join(staging, filename)
                stage_started = time.perf_counter()
                file.save(staged_upload)
                performance_logger.info("operation=upload stage=file_storage duration_ms=%.1f", (time.perf_counter() - stage_started) * 1000)
                stage_started = time.perf_counter()
                text = extract_text(staged_upload)
                performance_logger.info("operation=upload stage=text_extraction duration_ms=%.1f text_chars=%d", (time.perf_counter() - stage_started) * 1000, len(text))
                stage_started = time.perf_counter()
                chunks = chunk_text(text)
                performance_logger.info("operation=upload stage=chunking duration_ms=%.1f chunks=%d", (time.perf_counter() - stage_started) * 1000, len(chunks))
                if not chunks:
                    return error("No readable text was found in this file.", 422)
                embeddings = create_embeddings(chunks)
                stage_started = time.perf_counter()
                index = create_faiss_index(embeddings)
                performance_logger.info("operation=upload stage=faiss_index_creation duration_ms=%.1f vectors=%d", (time.perf_counter() - stage_started) * 1000, len(chunks))
                staged_index_folder = os.path.join(staging, "indexes")
                staged_metadata_folder = os.path.join(staging, "metadata")
                stage_started = time.perf_counter()
                save_faiss_index(index, doc_key, staged_index_folder)
                save_chunks(chunks, doc_key, staged_metadata_folder)
                performance_logger.info("operation=upload stage=index_persistence duration_ms=%.1f", (time.perf_counter() - stage_started) * 1000)

                replacements = (
                    (staged_upload, path),
                    (os.path.join(staged_index_folder, index_name), os.path.join(app.config["INDEX_FOLDER"], index_name)),
                    (os.path.join(staged_metadata_folder, metadata_name), os.path.join(app.config["METADATA_FOLDER"], metadata_name)),
                )
                backups = []
                installed = []
                with upload_replace_lock:
                    try:
                        for position, (_staged, target) in enumerate(replacements):
                            if os.path.exists(target):
                                backup = os.path.join(staging, f"backup-{position}")
                                os.replace(target, backup)
                                backups.append((backup, target))
                        for staged, target in replacements:
                            os.replace(staged, target)
                            installed.append(target)
                    except Exception:
                        for target in installed:
                            if os.path.exists(target):
                                os.remove(target)
                        for backup, target in backups:
                            if os.path.exists(backup):
                                os.replace(backup, target)
                        raise
        except Exception as exc:
            app.logger.exception("Document processing failed")
            if "Application Control policy has blocked this file" in str(exc):
                return error("Document indexing is blocked by Windows Application Control while loading the embedding runtime. Ask your administrator to review the blocked SciPy extension.", 503)
            return error("The file could not be processed. Check that it is a valid, text-readable document.", 422)
        performance_logger.info("operation=upload stage=total duration_ms=%.1f chunks=%d", (time.perf_counter() - request_started) * 1000, len(chunks))
        return jsonify(message="Document uploaded and indexed.", filename=filename, chunks=len(chunks)), 201

    @app.get("/documents")
    @jwt_required()
    def get_documents():
        folder = user_directory(get_jwt_identity())
        documents = []
        for filename in sorted(os.listdir(folder), key=str.casefold):
            path = os.path.join(folder, filename)
            if os.path.isfile(path):
                stat = os.stat(path)
                doc_key = f"user_{get_jwt_identity()}_{os.path.splitext(filename)[0]}"
                index_path = os.path.join(app.config["INDEX_FOLDER"], secure_filename(doc_key) + ".index")
                metadata_path = os.path.join(app.config["METADATA_FOLDER"], secure_filename(doc_key) + ".pkl")
                documents.append({
                    "name": filename,
                    "size": stat.st_size,
                    "uploaded_at": stat.st_mtime,
                    "indexed": os.path.isfile(index_path) and os.path.isfile(metadata_path),
                })
        return jsonify(documents)

    @app.delete("/documents/<path:filename>")
    @jwt_required()
    def delete_document(filename):
        path = owned_file(filename, get_jwt_identity())
        if not path:
            return error("Document not found.", 404)
        os.remove(path)
        key = f"user_{get_jwt_identity()}_{os.path.splitext(filename)[0]}"
        for folder, suffix in ((app.config["INDEX_FOLDER"], ".index"), (app.config["METADATA_FOLDER"], ".pkl")):
            artifact = os.path.join(folder, secure_filename(key) + suffix)
            if os.path.isfile(artifact):
                os.remove(artifact)
        DocumentAnalysisCache.query.filter_by(
            user_id=int(get_jwt_identity()), document_name=filename
        ).delete(synchronize_session=False)
        db.session.commit()
        return jsonify(message="Document deleted.")

    @app.get("/chunks/<path:filename>")
    @jwt_required()
    def get_chunks(filename):
        path = owned_file(filename, get_jwt_identity())
        if not path:
            return error("Document not found.", 404)
        chunks = chunk_text(extract_text(path))
        return jsonify(filename=filename, total_chunks=len(chunks), chunks=chunks)

    @app.post("/ask/<path:filename>")
    @jwt_required()
    @limiter.limit("30 per minute")
    def ask_document(filename):
        request_started = time.perf_counter()
        data = json_payload()
        question = str(data.get("question", "")).strip()
        if not question:
            return error("Question is required.", 400)
        if len(question) > app.config["MAX_QUESTION_CHARS"]:
            return error(f"Question must be {app.config['MAX_QUESTION_CHARS']} characters or fewer.", 413)
        user_id = get_jwt_identity()
        path = owned_file(filename, user_id)
        if not path:
            return error("Document not found.", 404)
        performance_logger.info("operation=chat stage=validation duration_ms=%.1f", (time.perf_counter() - request_started) * 1000)
        try:
            answer, sources = answer_question_with_sources(
                path, question, user_id, app.config["INDEX_FOLDER"], app.config["METADATA_FOLDER"]
            )
        except FileNotFoundError:
            return error("This document has no saved index. Upload it again to enable AI chat.", 409)
        except NoRetrievedPassagesError:
            return error("No passages were retrieved from this document, so no answer was generated.", 409)
        except Exception as exc:
            app.logger.exception("Question answering failed")
            if "Application Control policy has blocked this file" in str(exc):
                return error("Document search is blocked by Windows Application Control while loading the embedding runtime. Ask your administrator to review the blocked SciPy extension.", 503)
            return error(provider_error_message(app.config["LLM_PROVIDER"], exc), 503)
        persistence_started = time.perf_counter()
        db.session.add(ChatHistory(user_id=int(user_id), document_name=filename, question=question, answer=answer))
        db.session.commit()
        performance_logger.info("operation=chat stage=history_persistence duration_ms=%.1f total_ms=%.1f", (time.perf_counter() - persistence_started) * 1000, (time.perf_counter() - request_started) * 1000)
        return jsonify(question=question, answer=answer, sources=sources)

    @app.get("/chat-history")
    @jwt_required()
    def get_chat_history():
        chats = ChatHistory.query.filter_by(user_id=int(get_jwt_identity())).order_by(ChatHistory.created_at.desc()).limit(100).all()
        history = []
        for chat in chats:
            created_at = chat.created_at
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            history.append({
                "id": chat.id,
                "document_name": chat.document_name,
                "question": chat.question,
                "answer": chat.answer,
                "created_at": created_at.isoformat().replace("+00:00", "Z"),
            })
        return jsonify(history)

    @app.post("/documents/<path:filename>/summary")
    @jwt_required()
    @limiter.limit("10 per hour")
    def summarize_document(filename):
        data = json_payload()
        mode = data.get("style", "summary_brief")
        if not isinstance(mode, str) or mode not in {"summary_brief", "summary_detailed", "summary_section_by_section", "summary_executive"}:
            return error("Choose a supported summary style.", 400)
        user_id = get_jwt_identity()
        path = owned_file(filename, user_id)
        if not path:
            return error("Document not found.", 404)
        try:
            result, cached = analyze_with_cache(path, filename, user_id, mode)
        except ValueError as exc:
            return error(str(exc), 422)
        except OverflowError as exc:
            return error(str(exc), 413)
        except Exception as exc:
            app.logger.exception("Document summary failed")
            return error(provider_error_message(app.config["LLM_PROVIDER"], exc), 503)
        provider, model = active_provider_settings()
        return jsonify(
            filename=filename, analysis_type=mode, result=result,
            cached=cached, provider=provider, model=model,
        )

    @app.post("/documents/<path:filename>/key-points")
    @jwt_required()
    @limiter.limit("10 per hour")
    def extract_document_key_points(filename):
        user_id = get_jwt_identity()
        path = owned_file(filename, user_id)
        if not path:
            return error("Document not found.", 404)
        try:
            result, cached = analyze_with_cache(path, filename, user_id, "key_points")
        except ValueError as exc:
            return error(str(exc), 422)
        except OverflowError as exc:
            return error(str(exc), 413)
        except Exception as exc:
            app.logger.exception("Document key-point extraction failed")
            return error(provider_error_message(app.config["LLM_PROVIDER"], exc), 503)
        provider, model = active_provider_settings()
        return jsonify(
            filename=filename, analysis_type="key_points", result=result,
            cached=cached, provider=provider, model=model,
        )

    @app.get("/conversations")
    @jwt_required()
    def list_conversations():
        query = Conversation.query.filter_by(user_id=int(get_jwt_identity()))
        search = request.args.get("search", "").strip()
        if search:
            query = query.filter(Conversation.title.ilike(f"%{search[:120]}%"))
        conversations = query.order_by(Conversation.updated_at.desc(), Conversation.id.desc()).limit(100).all()
        return jsonify([serialize_conversation(conversation) for conversation in conversations])

    @app.post("/conversations")
    @jwt_required()
    def create_conversation():
        data = json_payload()
        user_id = get_jwt_identity()
        raw_names = data.get("document_names", [])
        names, validation_error = validate_document_names(raw_names, user_id, allow_empty=True)
        if validation_error:
            return validation_error
        title = str(data.get("title", "New chat")).strip() or "New chat"
        if len(title) > 160:
            return error("Conversation titles must be 160 characters or fewer.", 400)
        conversation = Conversation(user_id=int(user_id), title=title, document_names=names)
        db.session.add(conversation)
        db.session.commit()
        return jsonify(conversation=serialize_conversation(conversation)), 201

    @app.get("/conversations/<int:conversation_id>")
    @jwt_required()
    def get_conversation(conversation_id):
        conversation = owned_conversation(conversation_id, get_jwt_identity())
        if not conversation:
            return error("Conversation not found.", 404)
        try:
            limit = min(200, max(1, int(request.args.get("limit", "100"))))
            raw_before_id = request.args.get("before_id")
            before_id = int(raw_before_id) if raw_before_id is not None else None
        except (TypeError, ValueError):
            return error("Message pagination values must be positive integers.", 400)
        messages_query = Message.query.filter_by(conversation_id=conversation.id)
        if before_id is not None:
            if before_id < 1:
                return error("before_id must be a positive message id.", 400)
            messages_query = messages_query.filter(Message.id < before_id)
        rows = messages_query.order_by(Message.id.desc()).limit(limit + 1).all()
        has_more = len(rows) > limit
        messages = list(reversed(rows[:limit]))
        return jsonify(
            conversation=serialize_conversation(conversation),
            messages=[serialize_message(message) for message in messages],
            has_more=has_more,
        )

    @app.patch("/conversations/<int:conversation_id>")
    @jwt_required()
    def update_conversation(conversation_id):
        conversation = owned_conversation(conversation_id, get_jwt_identity())
        if not conversation:
            return error("Conversation not found.", 404)
        data = json_payload()
        if "title" in data:
            title = str(data["title"]).strip()
            if not title or len(title) > 160:
                return error("Conversation titles must contain 1 to 160 characters.", 400)
            conversation.title = title
        if "document_names" in data:
            names, validation_error = validate_document_names(data["document_names"], get_jwt_identity(), allow_empty=True)
            if validation_error:
                return validation_error
            conversation.document_names = names
        conversation.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        return jsonify(conversation=serialize_conversation(conversation))

    @app.delete("/conversations/<int:conversation_id>")
    @jwt_required()
    def delete_conversation(conversation_id):
        conversation = owned_conversation(conversation_id, get_jwt_identity())
        if not conversation:
            return error("Conversation not found.", 404)
        db.session.delete(conversation)
        db.session.commit()
        return jsonify(message="Conversation deleted.")

    def generate_conversation_answer(conversation, user_message, provider):
        user_id = conversation.user_id
        document_names = conversation.document_names or []
        action = user_message.action
        if action in ANALYSIS_MODES:
            if len(document_names) != 1:
                raise ValueError("Select exactly one document for a summary or key-point extraction.")
            path = owned_file(document_names[0], user_id)
            if not path:
                raise FileNotFoundError("The selected document is no longer available.")
            result, _cached = analyze_with_cache(path, document_names[0], user_id, action, provider=provider)
            return result, [{"document_name": document_names[0], "kind": "document_analysis", "analysis_type": action}]

        if not document_names:
            raise ValueError("Select at least one document before asking a document question.")
        _names, validation_error = validate_document_names(document_names, user_id)
        if validation_error:
            raise FileNotFoundError("A selected document is missing or no longer indexed.")
        context, sources = retrieve_multiple_document_passages(
            document_names,
            user_message.content,
            user_id,
            app.config["INDEX_FOLDER"],
            app.config["METADATA_FOLDER"],
            per_document=2,
            max_context_chars=app.config["MAX_RETRIEVED_CONTEXT_CHARS"],
        )
        history_rows = Message.query.filter(
            Message.conversation_id == conversation.id,
            Message.id < user_message.id,
            Message.status == "complete",
            Message.role.in_(["user", "assistant"]),
        ).order_by(Message.id.desc()).limit(10).all()
        history = [
            {"role": row.role, "content": row.content[:4000]}
            for row in reversed(history_rows)
            if row.content
        ]
        started = time.perf_counter()
        answer = LLMService(provider).chat(user_message.content, context, history=history)
        performance_logger.info(
            "operation=conversation_chat stage=llm duration_ms=%.1f source_count=%d context_chars=%d",
            (time.perf_counter() - started) * 1000, len(sources), len(context),
        )
        return answer, sources

    def complete_assistant_message(conversation, user_message, assistant_message, provider):
        assistant_message.provider = provider
        assistant_message.status = "pending"
        assistant_message.content = ""
        assistant_message.sources = []
        db.session.commit()
        started = time.perf_counter()
        try:
            answer, sources = generate_conversation_answer(conversation, user_message, provider)
            assistant_message.content = answer
            assistant_message.sources = sources
            assistant_message.status = "complete"
            conversation.updated_at = datetime.now(timezone.utc)
            persistence_started = time.perf_counter()
            db.session.commit()
            persistence_ms = (time.perf_counter() - persistence_started) * 1000
            performance_logger.info(
                "operation=conversation_chat stage=persistence duration_ms=%.1f total_ms=%.1f",
                persistence_ms, (time.perf_counter() - started) * 1000,
            )
            return jsonify(
                conversation=serialize_conversation(conversation),
                user_message=serialize_message(user_message),
                assistant_message=serialize_message(assistant_message),
            )
        except (ValueError, OverflowError) as exc:
            db.session.rollback()
            assistant_message = db.session.get(Message, assistant_message.id)
            assistant_message.status = "failed"
            assistant_message.content = ""
            db.session.commit()
            status = 413 if isinstance(exc, OverflowError) else 400
            return jsonify(message=str(exc), assistant_message_id=assistant_message.id), status
        except FileNotFoundError as exc:
            db.session.rollback()
            assistant_message = db.session.get(Message, assistant_message.id)
            assistant_message.status = "failed"
            db.session.commit()
            return jsonify(message=str(exc), assistant_message_id=assistant_message.id), 409
        except NoRetrievedPassagesError as exc:
            db.session.rollback()
            assistant_message = db.session.get(Message, assistant_message.id)
            assistant_message.status = "failed"
            db.session.commit()
            return jsonify(message=str(exc), assistant_message_id=assistant_message.id), 409
        except Exception as exc:
            db.session.rollback()
            app.logger.exception("Conversation response failed")
            assistant_message = db.session.get(Message, assistant_message.id)
            assistant_message.status = "failed"
            db.session.commit()
            if "Application Control policy has blocked this file" in str(exc):
                message = "Document search is blocked by Windows Application Control while loading the embedding runtime. Ask your administrator to review the blocked SciPy extension."
            else:
                message = provider_error_message(provider, exc)
            return jsonify(message=message, assistant_message_id=assistant_message.id), 503

    @app.post("/conversations/<int:conversation_id>/messages")
    @jwt_required()
    @limiter.limit("30 per minute")
    def send_conversation_message(conversation_id):
        conversation = owned_conversation(conversation_id, get_jwt_identity())
        if not conversation:
            return error("Conversation not found.", 404)
        data = json_payload()
        content = data.get("content", "")
        action = data.get("action")
        if not isinstance(content, str) or not content.strip():
            return error("Message content is required.", 400)
        content = content.strip()
        if len(content) > app.config["MAX_QUESTION_CHARS"]:
            return error(f"Message must be {app.config['MAX_QUESTION_CHARS']} characters or fewer.", 413)
        if action is not None and (not isinstance(action, str) or action not in ANALYSIS_MODES):
            return error("Unsupported document analysis action.", 400)
        if action in ANALYSIS_MODES:
            if len(conversation.document_names or []) != 1:
                return error("Select exactly one document for a summary or key-point extraction.", 400)
            if not owned_file(conversation.document_names[0], get_jwt_identity()):
                return error("The selected document is missing or not accessible.", 404)
        else:
            _names, validation_error = validate_document_names(
                conversation.document_names or [], get_jwt_identity()
            )
            if validation_error:
                return validation_error
        provider, provider_error = resolve_provider(data.get("provider"))
        if provider_error:
            return provider_error

        user_message = Message(
            conversation_id=conversation.id, role="user", content=content,
            action=action, status="complete", sources=[],
        )
        db.session.add(user_message)
        db.session.flush()
        assistant_message = Message(
            conversation_id=conversation.id, reply_to_id=user_message.id, role="assistant",
            content="", status="pending", action=action, sources=[], provider=provider,
        )
        db.session.add(assistant_message)
        if conversation.title == "New chat":
            if action:
                conversation.title = f"{action.replace('_', ' ').title()} · {conversation.document_names[0]}"[:160]
            else:
                conversation.title = content.splitlines()[0][:80]
        conversation.updated_at = datetime.now(timezone.utc)
        db.session.commit()
        return complete_assistant_message(conversation, user_message, assistant_message, provider)

    @app.post("/conversations/<int:conversation_id>/messages/<int:message_id>/retry")
    @jwt_required()
    @limiter.limit("30 per minute")
    def retry_conversation_message(conversation_id, message_id):
        conversation = owned_conversation(conversation_id, get_jwt_identity())
        if not conversation:
            return error("Conversation not found.", 404)
        assistant_message = Message.query.filter_by(
            id=message_id, conversation_id=conversation.id, role="assistant", status="failed"
        ).first()
        if not assistant_message or not assistant_message.reply_to_id:
            return error("There is no failed assistant response to retry.", 404)
        user_message = Message.query.filter_by(
            id=assistant_message.reply_to_id, conversation_id=conversation.id, role="user"
        ).first()
        if not user_message:
            return error("The original user message is unavailable.", 409)
        if user_message.action in ANALYSIS_MODES:
            if len(conversation.document_names or []) != 1 or not owned_file(conversation.document_names[0], get_jwt_identity()):
                return error("The selected document is missing or not accessible.", 404)
        else:
            _names, validation_error = validate_document_names(
                conversation.document_names or [], get_jwt_identity()
            )
            if validation_error:
                return validation_error
        provider, provider_error = resolve_provider(assistant_message.provider)
        if provider_error:
            return provider_error
        return complete_assistant_message(conversation, user_message, assistant_message, provider)

    @app.post("/generate")
    @jwt_required()
    @limiter.limit("20 per hour")
    def generate_document_route():
        request_started = time.perf_counter()
        data = json_payload()
        prompt = str(data.get("prompt", "")).strip()
        requested_provider = data.get("provider")
        source = data.get("source_document")
        if not prompt:
            return error("Prompt is required.", 400)
        if len(prompt) > app.config["MAX_GENERATION_PROMPT_CHARS"]:
            return error(f"Prompt must be {app.config['MAX_GENERATION_PROMPT_CHARS']} characters or fewer.", 413)
        configured_provider, provider_error = resolve_provider(requested_provider)
        if provider_error:
            return provider_error
        performance_logger.info(
            "operation=generation stage=validation duration_ms=%.1f provider=%s",
            (time.perf_counter() - request_started) * 1000,
            configured_provider,
        )
        context, chunks = "", []
        if source:
            path = owned_file(source, get_jwt_identity())
            if not path:
                return error("Reference document not found.", 404)
            try:
                context, chunks = retrieve_document_passages(
                    source, prompt, get_jwt_identity(),
                    app.config["INDEX_FOLDER"], app.config["METADATA_FOLDER"], k=5,
                )
                performance_logger.info("operation=generation stage=source_context chunks=%d context_chars=%d", len(chunks), len(context))
            except FileNotFoundError:
                return error("This reference document has no saved index. Upload it again to enable source-based drafting.", 409)
            except NoRetrievedPassagesError:
                return error("No passages were retrieved from the reference document, so a source-based draft was not generated.", 409)
            except Exception as exc:
                app.logger.exception("Reference document retrieval failed")
                if "Application Control policy has blocked this file" in str(exc):
                    return error("Reference retrieval is blocked by Windows Application Control while loading the embedding runtime. Ask your administrator to review the blocked SciPy extension.", 503)
                return error("Could not retrieve text from the reference document.", 422)
        try:
            provider_started = time.perf_counter()
            content = LLMService(configured_provider).generate_document(prompt, context)
            performance_logger.info(
                "operation=generation stage=provider_total duration_ms=%.1f",
                (time.perf_counter() - provider_started) * 1000,
            )
        except ValueError as exc:
            return error(str(exc), 400)
        except Exception as exc:
            upstream_status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            try:
                upstream_status = int(upstream_status)
            except (TypeError, ValueError):
                upstream_status = None
            app.logger.error(
                "Document generation failed provider=%s model=%s exception_type=%s upstream_status=%s",
                configured_provider,
                app.config.get(f"{configured_provider.upper()}_MODEL", ""),
                type(exc).__name__,
                upstream_status,
            )
            return error(provider_error_message(configured_provider, exc), 503)
        performance_logger.info(
            "operation=generation stage=total duration_ms=%.1f provider=%s",
            (time.perf_counter() - request_started) * 1000,
            configured_provider,
        )
        _provider, model = active_provider_settings(configured_provider)
        return jsonify(
            prompt=prompt, source_document=source, content=content,
            retrieved_chunks=chunks, chunks_used=len(chunks),
            provider=configured_provider, model=model,
        )

    @app.post("/export")
    @jwt_required()
    def export_document_route():
        data = json_payload()
        content = data.get("content", "")
        fmt = str(data.get("format", "pdf")).lower()
        title = str(data.get("title", "Generated Document")).strip() or "Generated Document"
        if not isinstance(content, str):
            return error("Document content must be text.", 400)
        content = content.strip()
        if not content:
            return error("Document content is required.", 400)
        if len(content) > app.config["MAX_EXPORT_CHARS"]:
            return error(f"Document content must be {app.config['MAX_EXPORT_CHARS']} characters or fewer.", 413)
        if fmt not in {"pdf", "docx"}:
            return error("Format must be pdf or docx.", 400)
        safe_title = secure_filename(title.replace(" ", "_")) or "generated_document"
        export_started = time.perf_counter()
        buffer = export_to_pdf(content, title) if fmt == "pdf" else export_to_docx(content, title)
        performance_logger.info("operation=export format=%s duration_ms=%.1f output_bytes=%d", fmt, (time.perf_counter() - export_started) * 1000, buffer.getbuffer().nbytes)
        mimetype = "application/pdf" if fmt == "pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        return send_file(buffer, mimetype=mimetype, as_attachment=True, download_name=f"{safe_title}.{fmt}")

    @app.errorhandler(413)
    def too_large(_error):
        if request.mimetype == "multipart/form-data":
            message = f"File exceeds the {app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)} MB upload limit."
        else:
            message = "Request body exceeds the configured size limit."
        return error(message, 413)

    @app.errorhandler(429)
    def rate_limited(_error):
        return error("Too many requests. Wait briefly, then try again.", 429)

    @app.errorhandler(Exception)
    def handle_unexpected_error(exc):
        if isinstance(exc, HTTPException):
            return error(exc.description, exc.code or 500)
        current_app.logger.exception("Unhandled API error")
        return error("The server could not complete the request.", 500)

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers["Cache-Control"] = "private, no-store"
        if app.config["APP_ENV"] == "production":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    if app.config["AUTO_CREATE_DB"] and app.config["APP_ENV"] == "development":
        with app.app_context():
            db.create_all()
    return app


app = create_app()

if __name__ == "__main__":
    if app.config["APP_ENV"] == "production":
        raise SystemExit("The Flask development server is disabled in production. Run python wsgi.py.")
    app.run(debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")
