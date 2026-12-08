# Contributing

## Local setup

Follow the backend and frontend setup instructions in [README.md](README.md). Keep `.env` files, API keys, databases, uploaded documents, embedding caches, and generated indexes out of commits.

## Before opening a pull request

Run the backend tests and frontend checks:

```powershell
Set-Location backend
python -m pip install -r requirements-dev.txt
python -m pytest tests --cov=app --cov=config --cov=models --cov-report=term-missing

Set-Location ../frontend
npm ci
npm run lint
npm run build
```

The automated API tests use temporary storage and mock embeddings/model responses. Describe any separate real-provider or browser checks explicitly; never report a mocked result as an end-to-end RAG result.

## Database and API changes

- Add an Alembic migration for schema changes and review it against a disposable database before applying it to user data.
- Preserve authenticated document ownership checks and add a regression test for any new document route.
- Keep provider credentials on the backend. Never expose secrets through `VITE_*` variables, logs, screenshots, or test fixtures.
- Include the user-visible impact, validation performed, and known deployment constraints in the pull request description.
