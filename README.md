# SpendWise API

**FastAPI + SQLAlchemy 2 + PostgreSQL** backend for the SpendWise personal-finance Android app (`~/AndroidStudioProjects/SpendWise`).

It is a learning project, built phase by phase:

| Document | What's inside |
| --- | --- |
| [docs/ROADMAP.md](docs/ROADMAP.md) | The 8-phase plan, technical decisions, progress |
| [docs/PHASE_1_SUMMARY.md](docs/PHASE_1_SUMMARY.md) | What Phase 1 built and taught |
| [docs/LEARNING_NOTES.md](docs/LEARNING_NOTES.md) | All concepts so far (sync vs async, pool sizing, money, UUIDs, enums, ...) |

**Current state: Phase 1.** Categories and accounts with full CRUD. Single-user for now; authentication arrives in Phase 2.

---

## Tech stack

| Library | Role | Android equivalent |
| --- | --- | --- |
| FastAPI (`def` endpoints on a 40-thread pool) | Web framework | Retrofit, server side |
| SQLAlchemy 2 `Session` | ORM | Room DAO |
| psycopg 3 | PostgreSQL driver | SQLite driver under Room |
| Alembic | Migrations | Room `Migration` |
| Pydantic v2 | Validation + JSON | kotlinx.serialization + validation |
| pytest + `TestClient` | Tests | JUnit |

This project is **synchronous** on purpose (simpler while learning). Sync endpoints still serve users in parallel; see [LEARNING_NOTES](docs/LEARNING_NOTES.md#sync-vs-async-in-fastapi-phase-1). Async comes in a later project.

## Project structure

```
spendwise-api/
├── app/
│   ├── main.py                 ← FastAPI app (start here)
│   ├── core/                   ← config, database setup (pool sizing), errors
│   ├── models/                 ← tables: base (UUID + timestamps), enums, category, account
│   ├── schemas/                ← JSON shapes + reusable types (Name, Money, CurrencyCode ...)
│   ├── repositories/           ← SQL queries
│   ├── services/               ← business rules, commit
│   └── api/                    ← deps (DI) + routes
├── alembic/                    ← migrations
├── scripts/seed_defaults.py    ← default categories + demo accounts
├── tests/                      ← tests
└── docs/                       ← roadmap, phase summaries, learning notes
```

Layers: **route → service → repository → model**, like ViewModel → UseCase → DAO.

## First-time setup

```bash
cd ~/BitFuse/Python/spendwise-api
```

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
```

Create the database user and databases in `psql -h localhost -d postgres`:

```sql
CREATE ROLE spendwise_api_user WITH LOGIN PASSWORD 'choose-a-password';
CREATE DATABASE spendwise_db OWNER spendwise_api_user;
CREATE DATABASE spendwise_test_db OWNER spendwise_api_user;
```

Then copy `.env.example` to `.env`, put your password in both URLs, and run:

```bash
alembic upgrade head
```

```bash
python -m scripts.seed_defaults
```

## Daily commands

```bash
source .venv/bin/activate
```

| Task | Command |
| --- | --- |
| Run the API (auto-reload) | `fastapi dev app/main.py --port 8001` |
| Run tests | `pytest -v` |
| New migration after model changes | `alembic revision --autogenerate -m "describe change"` |
| Apply migrations | `alembic upgrade head` |
| Undo last migration | `alembic downgrade -1` |
| Models and DB in sync? | `alembic check` |
| Seed defaults (safe to repeat) | `python -m scripts.seed_defaults` |

Postgres.app may not start automatically after a reboot. If `/health` reports `"database": "unavailable"`, open Postgres.app.

Swagger UI: http://127.0.0.1:8001/docs. Port 8001 so it can run next to movie-explorer-api on 8000.

## API (Phase 1)

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/health` | API + database status |
| GET | `/api/v1/categories?type=INCOME\|EXPENSE` | Sorted by type, then name |
| POST | `/api/v1/categories` | 201 · 409 duplicate name for that type · 422 invalid |
| GET · PATCH · DELETE | `/api/v1/categories/{id}` | `type` cannot be changed |
| GET | `/api/v1/accounts` | Sorted by name |
| POST | `/api/v1/accounts` | 201 · 409 duplicate name · 422 negative/invalid money |
| GET · PATCH · DELETE | `/api/v1/accounts/{id}` | |

Money is always a **string** in JSON: `"openingBalance": "3700.00"`. IDs are UUIDs.

```bash
curl -X POST http://127.0.0.1:8001/api/v1/accounts \
  -H "Content-Type: application/json" \
  -d '{"name": "Savings", "type": "BANK", "openingBalance": "1500.50", "currency": "usd"}'
```

## Suggested reading order (Phase 1)

1. `app/core/database.py`: engine, session, and the connection-pool sizing lesson
2. `app/models/base.py`, `enums.py`, `category.py`, `account.py`
3. `alembic/versions/*_create_categories_and_accounts.py`: read the notes at the top
4. `app/schemas/common.py`, then `category.py` and `account.py`
5. `app/repositories/category_repository.py` → `app/services/category_service.py` → `app/api/routes/categories.py`
6. `tests/conftest.py` → `tests/test_accounts.py`
7. `docs/PHASE_1_SUMMARY.md` and `docs/LEARNING_NOTES.md`
