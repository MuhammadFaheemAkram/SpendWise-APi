# Phase 1 — Foundation, Categories, and Accounts

## Phase Goal

Create the SpendWise backend project (synchronous FastAPI + SQLAlchemy, like movie-explorer-api) and expose the two reference-data resources every other feature depends on: categories and accounts. Introduce exact money handling, UUID keys, and PostgreSQL enums from day one.

## What Was Implemented

- New project `spendwise-api` with git, a virtual environment, pinned `requirements.txt`, `.env` / `.env.example`
- Dedicated PostgreSQL role `spendwise_api_user` with databases `spendwise_db` and `spendwise_test_db`
- Database layer: `create_engine` with a connection pool sized for FastAPI's 40 worker threads, `sessionmaker`, `get_db()`
- Models `Category` and `Account` with UUID primary keys, timestamps, PostgreSQL ENUM types, `NUMERIC(12,2)` money, unique and check constraints
- Reusable Pydantic types: `Name`, `Money`, `HexColor`, `CurrencyCode`
- Repositories, services, and routes for full CRUD on `/api/v1/categories` and `/api/v1/accounts`
- Errors: 404 for unknown IDs, 409 for duplicate names (case-insensitive), 422 for invalid input, and a database-constraint safety net
- Category `type` is fixed after creation; unknown fields in the update body are rejected (`extra="forbid"`)
- Alembic setup and the first migration (with a hand-fixed `downgrade()` for enum types)
- Seed script with the Android app's 8 default categories and 3 demo accounts
- 21 tests (pytest + `TestClient`)
- A load test: 200 concurrent requests, all 200 OK in ~0.35 s (after fixing the pool deadlock below)

## Backend Concepts Demonstrated

- Sync vs async in FastAPI, and why sync `def` endpoints still serve users in parallel (thread pool)
- Connection-pool sizing: `pool_size + max_overflow` must cover the worker threads
- UUID primary keys vs auto-increment integers
- Exact money: `Decimal` + `NUMERIC(12,2)`, serialized as JSON strings
- PostgreSQL native ENUM types and CHECK constraints (including a regex check)
- Pydantic `Annotated` reusable types, `BeforeValidator`, `extra="forbid"`
- A reversible Alembic migration

## Data Flow

```text
POST /api/v1/accounts  {"name":"Bank","type":"BANK","openingBalance":"3700"}
  -> FastAPI validates AccountCreate (Name, AccountType, Money >= 0, CurrencyCode)
  -> a worker thread runs the endpoint (FastAPI thread pool, 40 threads)
  -> get_db() opens a Session (with) - borrows a pooled connection on first query
  -> AccountService.create_account()
       -> repository.get_by_name("Bank")            SELECT ... WHERE lower(name) = 'bank'
       -> repository.add(account) + flush()         INSERT ... (id = new UUID)
       -> db.commit()                               COMMIT
       -> db.refresh(account)                       SELECT created_at, updated_at
  -> AccountResponse  {"id":"aa47...","openingBalance":"3700.00", ...}
  -> session closed, connection returned to the pool
```

## Important Files

- `app/core/database.py` — engine (pool sizing explained), session factory, `get_db()`
- `app/core/exceptions.py` — `NotFoundError`, `ConflictError`, handlers
- `app/models/base.py` — `Base`, naming convention, `UUIDPrimaryKeyMixin`, `TimestampMixin`
- `app/models/enums.py` — `CategoryType`, `AccountType`
- `app/models/category.py`, `app/models/account.py` — tables and constraints
- `app/schemas/common.py` — `CamelModel` and the reusable `Name` / `Money` / `HexColor` / `CurrencyCode` types
- `app/repositories/`, `app/services/`, `app/api/routes/` — the three layers
- `alembic/env.py` — Alembic environment
- `alembic/versions/*_create_categories_and_accounts.py` — first migration (read the notes at the top)
- `scripts/seed_defaults.py` — seed script
- `tests/conftest.py` — test database fixtures

## Important Classes

- `Session` — one per request, closed by `get_db()`
- `CategoryService` / `AccountService` — duplicate checks, commit, refresh
- `CamelModel` — snake_case in Python, camelCase in JSON
- `UUIDPrimaryKeyMixin` / `TimestampMixin` — reused by every future table

## API Added

| Method | Path | Result |
| --- | --- | --- |
| GET | `/health` | `{"status":"ok","database":"ok"}` |
| GET | `/api/v1/categories?type=` | list (sorted by type, then name) |
| POST | `/api/v1/categories` | 201, 409 duplicate, 422 invalid |
| GET / PATCH / DELETE | `/api/v1/categories/{id}` | 200 / 200 / 204, 404 unknown, 422 bad UUID |
| GET | `/api/v1/accounts` | list (sorted by name) |
| POST | `/api/v1/accounts` | 201, 409 duplicate, 422 invalid money/currency |
| GET / PATCH / DELETE | `/api/v1/accounts/{id}` | 200 / 200 / 204, 404 unknown |

## Problems Found And Fixed During This Phase

1. **Enum types survived `downgrade`.** Autogenerate dropped the tables but not `category_type` / `account_type`, so a downgrade followed by an upgrade failed. The migration now drops them explicitly.
2. **`" eur "` was rejected as a currency.** In `StringConstraints` the `pattern` check runs on the original input, before stripping and upper-casing. A `BeforeValidator` now normalizes first.
3. **A category `type` change was silently ignored.** The update schema now forbids unknown fields, so the client gets a clear 422.
4. **Sync deadlock under load.** After switching from async to sync, 200 simultaneous requests stalled for 30 s and 40 failed with `QueuePool limit of size 5 overflow 10 reached`. FastAPI runs sync endpoints on 40 threads, but SQLAlchemy's default pool has only 15 connections. Threads waited for connections, and a connection is only returned when the session closes, which itself needs a free thread. The pool is now 20 + 20 = 40 (settings `DB_POOL_SIZE`, `DB_MAX_OVERFLOW`) with a 10 s timeout, and the same test passes in ~0.35 s.

## Interview Notes

- *"Do sync endpoints in FastAPI block other users?"* No. Plain `def` endpoints run in a thread pool, so requests are still served concurrently. Async removes the one-thread-per-waiting-request cost, which matters with many slow I/O calls (databases, external APIs, LLMs).
- *"Why not float for money?"* Binary floats cannot represent most decimal fractions exactly (`0.1 + 0.2 != 0.3`). Use `NUMERIC` + `Decimal`, and send amounts as strings in JSON.
- *"Why can a sync FastAPI app deadlock under load?"* Worker threads (40) outnumber pooled database connections (default 15). Threads block waiting for connections while the cleanup that would free one also needs a thread. Size the pool to at least the thread count.
- *"UUID vs integer IDs?"* UUIDs are unguessable and can be generated by clients (offline creation, idempotent retries); integers are smaller and ordered.

## Learning Checklist

- [ ] Explain the difference between `def` and `async def` endpoints in FastAPI
- [ ] Explain the connection-pool deadlock and its fix
- [ ] Explain `NUMERIC(12,2)` and why amounts are JSON strings
- [ ] Read the first migration and explain the hand-edited `downgrade()`
- [ ] Add a new reusable `Annotated` type and use it on a field
- [ ] Run `pytest -v` and read one test from top to bottom

## Future Improvements

- Phase 2: users, login, and per-user data (the unique constraints become "unique per user")
- Phase 3: block deleting categories/accounts that transactions use (409)
