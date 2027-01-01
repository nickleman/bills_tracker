# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

**Run the app:**
```bash
uv run main.py
```
Starts uvicorn on `127.0.0.1:8080` with hot-reload.

**Run tests:**
```bash
pytest
```

**Run a single test file:**
```bash
pytest tests/test_bills.py
```

**Run tests with coverage:**
```bash
pytest --cov=app --cov-report=term-missing
```

**Lint / format:**
```bash
ruff check .
ruff format .
```

**Type check:**
```bash
ty check
```

**Pre-commit hooks** (ruff format, ruff check, ty, Tailwind rebuild of `app/static/css/site.css`, and `node --test` for the JS unit tests in `tests/js/`; requires node), installed once per clone:
```bash
uv run pre-commit install
uv run pre-commit run --all-files   # what CI runs
```
CI (`.github/workflows/ci.yml`) runs the same hooks plus pytest against a MongoDB service on Python 3.11 and 3.14.

**Production (a single Uvicorn process behind nginx):**
```bash
uvicorn app.main:app --uds /run/bills_tracker/uvicorn.sock --proxy-headers --forwarded-allow-ips='*'
```
Runs under supervisord; nginx proxies to the Unix socket. See `docs/deployment.md`.

**Package management** uses `uv`. To add/remove dependencies, use `uv add` / `uv remove`.

## Environment Setup

Copy `.env.example` to `.env` and configure:
- `MONGO_URI` — connection string (including auth credentials)
  - or `tinymongo:///<folder>?backend=sqlite` to store data locally via [TinyMongo](https://github.com/schapman1974/tinymongo) instead of a MongoDB server (needs `uv sync --extra tinymongo`; `backend` defaults to `sqlite`). Avoid `$setOnInsert` and `collation`: TinyMongo rejects the first and silently ignores the second.
- `MONGO_DB` — database name (default: `bills_tracker`)
- `APP_NAME`, `DEBUG`

Requires Python 3.11+ (deployed target); local dev uses 3.14 (see `.python-version`).

## Architecture

Classic layered FastAPI app with Jinja2 server-side rendering plus a JSON REST API.

**Layer flow:** `routes/` → `services/` → `database.py` → MongoDB

- **`app/config.py`** — pydantic-settings; reads `.env`
- **`app/database.py`** — singleton async MongoDB client, opened/closed in FastAPI lifespan
- **`app/views.py`** — Jinja2 environment setup with custom `currency` and `date` filters
- **`app/models/`** — Pydantic schemas; `base.py` defines `PyObjectId` for MongoDB `_id` ↔ `str` conversion
- **`app/services/`** — all DB queries live here; `bill_service.py` also computes dashboard stats
- **`app/routes/`** — each router exposes both web (HTML form) endpoints and `/api/v1/` JSON endpoints in the same file

**Collections:** `bills`, `payments`. Indexes on `bills(due_date, status)` and `payments(bill_id, paid_date)` are created at startup.

**Key relationship:** creating a `Payment` updates the parent `Bill`. A one-time bill becomes `paid`. A recurring bill moves its `due_date` forward one period and becomes `upcoming`, but only if the payment was made after the previous due date; older payments are just recorded.

## Testing

Tests in `tests/` use `pytest-asyncio` (auto mode) and `httpx` `AsyncClient`. `conftest.py` sets up a test MongoDB database and tears it down after each test — no mocking of the DB layer.

## Documentation

`README.md` links to `docs/usage.md`, `docs/deployment.md` and `docs/development.md`. Update them in the same change as the behaviour they describe. The repository is public: keep real bills, providers, hostnames and credentials out of docs, tests, commits and pull requests.
