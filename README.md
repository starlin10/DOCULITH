# DocuMind — AI-Powered Document Intelligence Platform

### AI-powered document intelligence

Upload a document, find relevant passages, ask questions about its contents, and turn a brief into an editable draft.

[View the repository](https://github.com/starlin10/DOCULITH) · [Report an issue](https://github.com/starlin10/DOCULITH/issues)

<!-- Add the current, non-sensitive dashboard capture here after it is saved as screenshots/dashboard.png:
![DocuMind dashboard](screenshots/dashboard.png)
-->

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.14.6-3776AB?logo=python&logoColor=white">
  <img alt="Flask" src="https://img.shields.io/badge/Flask-3.1-000000?logo=flask&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=20232A">
  <img alt="Vite" src="https://img.shields.io/badge/Vite-8-646CFF?logo=vite&logoColor=white">
  <img alt="FAISS" src="https://img.shields.io/badge/Search-FAISS-0B6E99">
  <img alt="Google Gemini" src="https://img.shields.io/badge/LLM-Gemini-4285F4?logo=googlegemini&logoColor=white">
</p>

> **Production deployment is not yet complete.** This repository now has a production configuration and Windows WSGI entry point, but production still requires an operator-provided PostgreSQL database, Redis, HTTPS reverse proxy, persistent data volume, secret provisioning, migration review, browser acceptance, and security review. Do not expose the local development setup to the public internet.

## Overview

DocuMind is a React and Flask application for working with personal documents. Users can create an account, upload PDF, DOCX, or TXT files, keep private conversations, ask questions across selected owned documents, request summaries and key points, and generate drafts with an optional reference document. Drafts can be edited and exported as PDF or DOCX.

Local development stores user and chat records in SQLite, uploaded files in per-user directories, and search artifacts as FAISS indexes and serialized text chunks. Production configuration requires PostgreSQL, Redis-backed request limits, and persistent document storage. Gemini and Groq are supported as separately configured backend providers; no automatic fallback occurs.

## Application screenshots

Current screenshots are pending manual capture. The existing files in `screenshots/` show an older interface and are intentionally not embedded as screenshots of the current application. In VS Code, save current captures at `screenshots/dashboard.png`, `screenshots/ai-chat.png`, `screenshots/my-documents.png`, `screenshots/upload-documents.png`, and `screenshots/generate-document.png`, then uncomment the matching image lines below.

<!-- Uncomment each image only after its current screenshot exists.

### Dashboard
![DocuMind dashboard](screenshots/dashboard.png)

### AI Chat
![DocuMind AI Chat](screenshots/ai-chat.png)

### My Documents
![DocuMind document library](screenshots/my-documents.png)

### Upload Documents
![DocuMind upload workflow](screenshots/upload-documents.png)

### Generate Document
![DocuMind document studio](screenshots/generate-document.png)

-->

Use a non-sensitive test account and sample document for captures. Do not show real user names, private document titles, credentials, API keys, developer tools, or fabricated AI answers. Only include an AI response or generated draft if it was produced during the capture.

## Features

- **Accounts and sessions:** users can register; login returns a JWT used by protected API routes.
- **Private document library:** upload, list, inspect chunks from, and delete files belonging to the signed-in user.
- **Document processing:** extract text from PDF, DOCX, and TXT; split text into overlapping chunks; generate vectors and create a FAISS index.
- **Persistent AI chat:** conversations, message history, selected document context, source excerpts, and retry state are stored per account.
- **Multi-document retrieval:** search selected documents owned by the signed-in user, balance context across them, and attach the retrieved source passages to assistant messages. Real embedding and retrieval stages passed locally; Gemini answer generation remains blocked by provider capacity.
- **Document analysis:** request cached summaries and key points, with chunked analysis for long text.
- **Document Studio:** generate editable content from a brief, optionally retrieving relevant passages from an owned reference document.
- **Exports:** download generated content in PDF or DOCX format.
- **Language models:** Google Gemini or Groq, selected by `LLM_PROVIDER` and configured only in the backend environment.

## Technology stack

| Area | Technologies used |
|---|---|
| Frontend | React 19, React Router, Vite 8, Poppins via Fontsource |
| Backend | Python, Flask, Waitress, Flask-CORS, Flask-JWT-Extended, Flask-Limiter, bcrypt |
| Data | Flask-SQLAlchemy, Flask-Migrate/Alembic, SQLite (development), PostgreSQL (production), Redis (rate limits) |
| Document extraction | pdfplumber, python-docx |
| Embeddings and retrieval | sentence-transformers, NumPy, FAISS CPU |
| Language models | Google GenAI SDK (Gemini), official Groq Python SDK |
| Export | ReportLab (PDF), python-docx (DOCX) |

Backend dependencies, including both LLM SDKs, are pinned in [`backend/requirements.txt`](backend/requirements.txt); JavaScript dependencies are listed in [`frontend/package.json`](frontend/package.json). Avoid running a stale second virtual environment with different native package versions.

## System architecture

```mermaid
flowchart LR
    Browser[React + Vite]
    API[Flask REST API<br/>JWT-protected routes]
    DB[(SQLite development<br/>PostgreSQL production)]
    Files[Per-user document files]
    Extract[Text extraction + chunking]
    Embed[Sentence Transformers<br/>configured embedding model]
    FAISS[(FAISS index)]
    Chunks[(Saved text chunks)]
    LLM[Configured Gemini or Groq API]

    Browser -->|/api in Vite development| API
    API --> DB
    API --> Files
    Files --> Extract
    Extract --> Chunks
    Extract --> Embed
    Embed --> FAISS
    Chunks -->|matching passages| LLM
    FAISS -->|nearest-neighbor search| Chunks
    LLM -->|answer or draft| API
    API --> Browser
```

In development, Vite proxies `/api` requests to the backend URL configured by `VITE_API_URL` (default `http://127.0.0.1:5000`). The backend applies CORS to the configured local frontend origins. Production deployment has not been verified.

## How RAG works (intended workflow)

1. An authenticated user uploads a supported document.
2. The backend extracts readable text and splits it into overlapping chunks.
3. The configured sentence-transformers model converts chunks into normalized vectors.
4. FAISS indexes the vectors; the backend persists the index and corresponding chunks.
5. A document question is embedded and searched against that document's index.
6. Retrieved passages are sent to the configured LLM as answer context. The API returns the answer and retrieved source passages.

The extraction, chunking, real embedding, FAISS persistence/reload, and known-fact retrieval stages passed in an isolated local test. The final Gemini answer timed out, so end-to-end document-grounded question answering is not verified as working. Provider availability and production performance are not guaranteed.

## Installation and local setup

### Requirements

- Windows PowerShell, Git, Node.js/npm, and Python. Python 3.14.6 has been used for backend API work; recreate a virtual environment from the currently installed approved interpreter when its recorded base path no longer exists. Successful startup does not by itself verify the full embedding model.
- An API key for the provider selected in `LLM_PROVIDER`: Gemini or Groq.
- The embedding model is downloaded on first use if it is not already cached. Follow your organization's software and network policies when installing or loading native dependencies.

### Backend

From the repository root:

```powershell
Set-Location backend
py -3.14 -m venv .venv
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Edit `backend/.env` and set a unique, long `JWT_SECRET_KEY`. Keep `LLM_PROVIDER=gemini` and configure `GEMINI_API_KEY` plus `GEMINI_MODEL`, or set `LLM_PROVIDER=groq` and configure `GROQ_API_KEY` plus `GROQ_MODEL`. To switch, change `LLM_PROVIDER`, set the matching provider key and model, then restart Flask; incomplete or invalid configuration fails rather than silently falling back. Use a model ID currently listed in [Google Gemini model catalog](https://ai.google.dev/gemini-api/docs/models) or [Groq model catalog](https://console.groq.com/docs/models); account access and quotas still apply. The environment example model IDs are examples, not guarantees for every account.

Start Flask from the `backend/` directory:

```powershell
.\.venv\Scripts\python.exe app.py
```

The local API uses `http://127.0.0.1:5000`. In development, SQLite tables are auto-created by default. Production mode disables automatic schema creation and requires an explicit migration. Existing database records and files are local application data; back them up before changing environments.

### Frontend

Open a second PowerShell window from the repository root:

```powershell
Set-Location frontend
npm ci
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
npm run dev
```

Open the URL printed by Vite, usually `http://localhost:5173`. The frontend development server uses the `/api` proxy. If the backend address changes, update `VITE_API_URL` in `frontend/.env` and the allowed local frontend origins in `backend/.env` (`CORS_ORIGINS`), then restart the servers.

## Vercel and Render deployment preparation

Deployment is **not complete or production-approved**. The repository supports a staged deployment profile, but no hosted resources, DNS, migrations, backups, or restore drills have been provisioned or tested.

### Frontend on Vercel

- Set the Vercel project root to `frontend`, use the Vite framework preset, build command `npm run build`, and output directory `dist`.
- Set build-time `VITE_API_URL=https://api.example.com` to the deployed backend origin. It is a public URL, not a secret. Do not put provider keys in any `VITE_*` variable.
- Use custom domains such as `app.example.com` and `api.example.com` under a parent domain you control. Production auth uses HttpOnly JWT cookies and a readable CSRF cookie; the app config supports a shared `JWT_COOKIE_DOMAIN=.example.com` for sibling hosts. This makes the cookie available to covered subdomains, so use a parent domain whose subdomains you trust. Keep `CORS_ORIGINS` restricted to the exact frontend origin and list the exact frontend/API hostnames in `TRUSTED_HOSTS`.
- [`frontend/vercel.json`](frontend/vercel.json) contains the SPA fallback rewrite for client-side routes. Verify a direct route load and refresh after deployment; the local Vite dev server cannot validate Vercel routing.

### Backend on Render

- Set the Render service root directory to `backend`, build command `python -m pip install -r requirements.txt`, and start command `python wsgi.py`.
- The WSGI entry point uses `0.0.0.0` and Render's `PORT` when the platform's `RENDER=true` marker is present. On self-managed hosts, it continues to bind to loopback by default and rejects a production wildcard bind unless the platform marker is present. Render terminates inbound TLS at its edge; configure the app's trusted proxy count only after verifying the actual forwarded-header chain.
- Set `APP_ENV=production`, a strong `JWT_SECRET_KEY`, `DATABASE_URL=postgresql+psycopg://...`, `LLM_PROVIDER`, the matching provider key and model, `RATELIMIT_STORAGE_URI`, exact `CORS_ORIGINS`, exact `TRUSTED_HOSTS`, `JWT_COOKIE_DOMAIN`, and `DOCUMIND_DATA_DIR=/var/data/documind` in Render's secret/environment settings. Keep `JWT_COOKIE_SAMESITE=Lax` for sibling subdomains under the same site.
- Attach a persistent disk mounted at `/var/data` and verify the app's resolved `DOCUMIND_DATA_DIR` is beneath it. Render's default filesystem is ephemeral; its docs state persistent disks are available to paid web services, so the current file-backed upload/index layout cannot be treated as durable on a free ephemeral instance. [Render web service binding](https://render.com/docs/web-services), [Render persistent disks](https://render.com/docs/disks).
- Current document binaries, per-user upload directories, serialized chunks, FAISS index files, and staging files all live on the backend filesystem. There is no S3/Supabase object-storage adapter. The current single-instance design requires one persistent volume and is not ready for horizontal scaling. Object storage plus a coordinated/shared index strategy is a separate implementation.

### Database and data cutover

Production mode requires PostgreSQL and explicit Alembic migrations. For a new empty database, run `flask --app app db upgrade`. To mark an existing schema, first back up and inspect it, then follow the baseline-stamping instructions in the migration README; stamping does not copy SQLite data. No SQLite-to-PostgreSQL data importer is included.

Before a real cutover, back up the SQLite database and all upload/index/chunk directories together, then run a reviewed migration on a copy and verify user ownership and retrieval. Do not change `DOCUMIND_DATA_DIR` and assume existing files moved. Configure automated encrypted backups and complete a restore drill before storing user documents. These deployment steps are manual and have not been executed here.

## Environment variables

| Variable | Location | Purpose |
|---|---|---|
| `JWT_SECRET_KEY` | Backend | Signs access tokens. Replace the example value with a strong, private secret. |
| `DATABASE_URL` | Backend | SQLAlchemy connection string; defaults to the local SQLite database. |
| `LLM_PROVIDER` | Backend | `gemini` or `groq`; defaults to Gemini. Invalid values fail closed. |
| `GEMINI_API_KEY` | Backend | Gemini credential; required only when Gemini is selected. |
| `GEMINI_MODEL` | Backend | Gemini model ID available to the configured key. No source-code fallback is used. |
| `GROQ_API_KEY` | Backend | Groq credential; required only when Groq is selected. |
| `GROQ_MODEL` | Backend | Groq model ID available to the configured key, such as a currently listed production model. |
| `LLM_REQUEST_TIMEOUT_MS` | Backend | Per-attempt provider timeout; defaults to 30,000 ms, range 1,000–120,000. The legacy Gemini timeout name remains accepted. |
| `LLM_REQUEST_ATTEMPTS` | Backend | Maximum provider attempts including the initial request; defaults to 2, range 1–3. Groq's SDK receives retries as attempts minus one. |
| `EMBEDDING_MODEL` | Backend | Sentence Transformers model name; example/default is `all-MiniLM-L6-v2`. |
| `MAX_UPLOAD_BYTES` | Backend | Maximum upload size in bytes; default is 20 MiB. |
| `MAX_QUESTION_CHARS`, `MAX_GENERATION_PROMPT_CHARS`, `MAX_EXPORT_CHARS` | Backend | Upper bounds for text sent to retrieval, the selected LLM, and export; defaults are 4,000, 12,000, and 200,000 characters. |
| `CORS_ORIGINS` | Backend | Comma-separated allowed browser origins. Use exact origins for a deployment. |
| `APP_ENV` | Backend | `development`, `testing`, or fail-closed `production` configuration. |
| `DOCUMIND_DATA_DIR` | Backend | Persistent root for uploads, FAISS indexes, chunks, and staging; required outside the checkout in production. |
| `TRUSTED_HOSTS` | Backend | Comma-separated exact frontend/API hostnames; required in production. |
| `JWT_COOKIE_DOMAIN` | Backend | Optional exact shared parent domain for sibling frontend/API hosts; required when production frontend and API hosts differ. |
| `JWT_COOKIE_SAMESITE` | Backend | `Lax`, `Strict`, or `None`; defaults to `Lax`. Production cookies remain Secure. |
| `TRUSTED_PROXY_HOPS` | Backend | Number of trusted reverse-proxy hops whose forwarded headers are accepted; default `0`. |
| `RATELIMIT_STORAGE_URI` | Backend | Development defaults to memory; production requires shared `redis://` or `rediss://` storage. |
| `JWT_ACCESS_TOKEN_MINUTES` | Backend | Access token lifetime in minutes; default 60. |
| `AUTO_CREATE_DB` | Backend | Development-only convenience; production always requires explicit migrations. |
| `WAITRESS_HOST`, `WAITRESS_PORT`, `WAITRESS_THREADS` | Backend | WSGI bind address, port, and worker-thread count. Keep the bind private behind TLS termination. |
| `VITE_API_URL` | Frontend | Public backend origin used by the Vite development proxy and production API client. Vite development defaults to `http://127.0.0.1:5000`; production must set the deployed API origin. |

Use [`backend/.env.example`](backend/.env.example) and [`frontend/.env.example`](frontend/.env.example) as templates. Never put `GEMINI_API_KEY`, `GROQ_API_KEY`, `JWT_SECRET_KEY`, or other credentials in a `VITE_*` variable: frontend variables are exposed to browser code.

## API documentation

Protected routes use an `Authorization: Bearer <access_token>` header in development. Production uses a Secure, HttpOnly JWT cookie with a CSRF header; login returns the user profile and sets that cookie. The frontend stores only the non-secret user profile in local storage in production.

| Method | Route | Auth | Request / response summary |
|---|---|:---:|---|
| `GET` | `/` | No | Backend health response. |
| `GET` | `/health/live` | No | Process liveness for the hosting platform. |
| `GET` | `/health/ready` | No | Checks the database, data directories, and configured Redis rate-limit storage. |
| `POST` | `/register` | No | JSON: `username`, `email`, `password`; creates an account. |
| `POST` | `/login` | No | JSON: `email`, `password`; returns a user profile and, in production, sets an HttpOnly JWT cookie. |
| `POST` | `/logout` | Yes | Clears the production JWT cookies. |
| `POST` | `/upload` | Yes | Multipart form field `file`; accepts PDF, DOCX, or TXT and processes it. |
| `GET` | `/documents` | Yes | Lists the signed-in user's documents and index status. |
| `DELETE` | `/documents/<filename>` | Yes | Deletes an owned document and its search artifacts. |
| `GET` | `/chunks/<filename>` | Yes | Returns extracted chunks for an owned document. |
| `POST` | `/ask/<filename>` | Yes | JSON: `question`; returns a document answer and retrieved source passages. The question is sent in the body to keep it out of URL/access logs. |
| `GET` | `/chat-history` | Yes | Returns recent chat history for the signed-in user. |
| `GET`, `POST` | `/conversations` | Yes | Lists or creates persistent conversations; creation can include a title and selected document names. |
| `GET`, `PATCH`, `DELETE` | `/conversations/<id>` | Yes | Reads, renames, updates selected documents, or deletes an owned conversation and its messages. |
| `POST` | `/conversations/<id>/messages` | Yes | Persists a user message, retrieves passages from selected owned documents, and saves grounded assistant answers or failure status. |
| `POST` | `/conversations/<id>/messages/<message_id>/retry` | Yes | Retries a failed assistant response for an owned conversation. |
| `POST` | `/documents/<filename>/summary` | Yes | Generates or reuses a content-hash-scoped summary for an owned document. |
| `POST` | `/documents/<filename>/key-points` | Yes | Generates or reuses key points for an owned document. |
| `POST` | `/generate` | Yes | JSON: `prompt`, optional `source_document`; returns draft and retrieved passages. |
| `POST` | `/export` | Yes | JSON: `content`, `format` (`pdf` or `docx`), optional `title`; returns a file. |

## Project structure

```text
.
├── backend/
│   ├── app.py                 # Flask factory, routes, auth, upload, generation, export
│   ├── wsgi.py                # Waitress production entry point
│   ├── migrations/            # Explicit database schema changes
│   ├── config.py              # Provider, security, storage, and runtime configuration
│   ├── document_processor.py  # Extraction, chunking, embeddings, FAISS
│   ├── rag_service.py         # Retrieval and document-grounded answers
│   ├── models.py              # Users, legacy history, conversations, messages, analysis cache
│   ├── document_exporter.py   # PDF and DOCX output
│   ├── performance.py         # Duration-only structured timing logs
│   ├── llm/                   # Provider interface plus Gemini and Groq adapters
│   └── .env.example
├── frontend/
│   ├── src/pages/             # Login, dashboard, library, chat, upload, studio
│   ├── src/components/        # Shared layout, safe Markdown rendering, reusable UI
│   ├── src/lib/api.js         # Shared API client
│   ├── vite.config.js         # Local backend proxy
│   └── .env.example
├── screenshots/               # Existing legacy captures; current captures pending
└── README.md
```

## Testing and verification

Run the backend checks from `backend/`. The test fixtures use a temporary SQLite database and temporary artifact directories; they do not use the local user database or uploaded files. API tests mock embedding generation and Gemini responses, so they verify HTTP behavior and ownership boundaries but do not establish real model quality or provider availability.

```powershell
Set-Location backend
python -m pip install -r requirements-dev.txt
python -m pytest tests --cov=app --cov=config --cov=models --cov-report=term-missing
```

Run the frontend checks from `frontend/`:

```powershell
npm run lint
npm run build
```

Check backend syntax from `backend/`:

```powershell
.\.venv\Scripts\python.exe -m compileall app.py config.py document_exporter.py document_processor.py models.py rag_service.py llm
```

### Current verification record

The automated backend suite passed locally on Python 3.14.6: **31 passed, 1 warning**. It covers configuration, migration checks, authentication, cookie/CSRF behavior, ownership isolation, conversations, mocked provider/vector operations, generation, limits, and PDF/DOCX exports. The warning is from the installed Google GenAI SDK using a deprecated Python typing alias. Frontend lint, production build, and Python syntax compilation pass. The WSGI bind test stubs Waitress because it is pinned in `requirements.txt` but is not installed in the existing virtualenv. Groq provider tests use a mocked SDK-shaped client; this environment has neither the Groq SDK installed nor a configured Groq credential, so no live Groq request was tested. These checks do not prove provisioned PostgreSQL/Redis or production reverse-proxy behavior.

- **Real retrieval workflow:** the existing Python 3.14.6 environment reported SQLAlchemy 2.0.51, sentence-transformers 6.1.0, Torch 2.14.1, SciPy 1.18.1, FAISS CPU 1.15.1, and NumPy 2.5.3. In an offline run using the already-cached `all-MiniLM-L6-v2`, the SciPy extension and sentence-transformers imported, and the model generated finite, normalized 384-dimensional vectors. An isolated known-facts TXT upload passed extraction, chunking, real embeddings, FAISS index creation, persistence and reload, and retrieval of the expected `1.2 million dollars` fact. This validates retrieval, not a completed RAG answer. A fresh online model lookup could not resolve Hugging Face from this environment; no security control was bypassed and no packages were reinstalled.
- **Gemini:** Google lists `gemini-3.8-flash` as a stable model in its [Gemini API model documentation](https://ai.google.dev/gemini-api/docs/models/gemini-3.8-flash); the configured key also successfully looked up that model earlier, and a standalone real generation succeeded in a separate earlier run. Subsequent calls returned provider 503/504 errors; the current isolated document-question call retrieved relevant context but could not resolve the provider host because DNS was unavailable, and the browser Studio attempt returned a temporary capacity error. The model identifier is supported, but availability is intermittent and no successful real RAG answer has been verified.
- **Windows Application Control:** the earlier SciPy block did not reproduce in the latest offline model run; no policy was bypassed and no packages were reinstalled. The Code Integrity event log could not be read without administrator rights. If the block returns, an administrator should inspect `Microsoft-Windows-CodeIntegrity/Operational` (App Control audit event 3076 or enforced block event 3077) and the relevant AppLocker log, then review the exact module path, signer, and hash under the approved policy before creating any allow rule. See [Microsoft App Control troubleshooting](https://learn.microsoft.com/en-us/windows/security/application-security/application-control/app-control-for-business/operations/appcontrol-debugging-and-troubleshooting).
- **Browser:** registration, login, dashboard, upload, library, AI Chat, and Document Studio routes were navigated in the local browser with a synthetic test account/document from the earlier smoke test. During the current read-only check, a generic synthetic Document Studio prompt reached the backend, which returned a temporary provider-capacity error; no browser console warnings or errors were present on the inspected page. A successful browser-generated answer or browser export was not completed. The browser was already signed in to an account containing private documents, so no additional upload, deletion, or private-document prompt was performed.
- **Local timing sample:** the isolated TXT upload took about 91.7 seconds end to end, including roughly 79.5 seconds of cold embedding-model initialization. Encoding two short chunks took about 78 ms after initialization; FAISS creation took about 146 ms; persistence about 6.5 ms; warm retrieval took about 29–34 ms. These are single local samples, not a before/after comparison or production latency guarantee.

Do not treat mocked LLM responses, a successful provider-only request, or synthetic vectors as proof that real document-grounded RAG works.

## Known limitations

- Real embedding and retrieval succeeded locally from the cached model, but no real LLM answer was returned in the current isolated API/browser checks. End-to-end RAG is therefore not verified as working.
- Gemini may reject or throttle requests. The new 30-second default per attempt and two-attempt limit reduce the observed multi-minute wait, but provider availability remains external to the application.
- Upload extraction and indexing still run synchronously in the request. The sentence-transformer model is reused after first initialization in a backend process, but its cold load and CPU indexing can make the first upload slow. Performance timing logs help isolate the actual stage; no background worker is configured.
- Scanned PDFs without an OCR text layer are not searchable. OCR is not implemented.
- The production profile requires PostgreSQL, Redis, persistent storage, and a TLS proxy that have not been provisioned or tested in this environment. Backups/restores and deployment operations remain unverified.
- Local browser navigation and route checks passed; a successful provider-backed answer and browser-side export remain unverified.

## Future improvements

- Add repeatable browser-based end-to-end coverage for the full authenticated user journey.
- Move document processing to a background job queue and report indexing progress if deployment needs uploads to return before indexing completes.
- Add OCR for scanned PDFs, malware scanning, email verification and account recovery, and production observability/alerting.
- Evaluate secure hosted database, object storage, and deployment configuration before serving multiple users.

## Security considerations

- JWT-protected document endpoints derive the user identity from the token and restrict file operations to that user's directory.
- Keep `.env` files, databases, uploads, serialized chunks, indexes, and model caches out of Git. The existing `backend/instance/database.db` is already tracked by Git, so `.gitignore` alone does not prevent it from entering future commits. Before publishing reviewed changes, remove that path from the index while retaining the local file, and review repository history for any real user data or credentials. Do not rewrite history without a separate backup and review.
- Keep provider keys and JWT secrets in the backend environment. Never expose them through frontend variables or screenshots.
- Production auth uses an HttpOnly, Secure JWT cookie and CSRF protection. The development build still stores its bearer token in local storage. Review CSP, upload scanning, account recovery, logging, secret management, and backup controls before public use.
- This repository is prepared for deployment review, but is not approved for public production use until the infrastructure checklist above, the tracked database issue, migration rollout, operational testing, and a security review are complete.

## Author and repository

**Nikhil Mettu** · [GitHub profile](https://github.com/nx997k) · [DOCULITH repository](https://github.com/starlin10/DOCULITH)

---

*DocuMind is a project name used by this application; the repository is currently named `AI-Document-Platform`.*
