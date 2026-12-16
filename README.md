# SpendWise API

**FastAPI + SQLAlchemy 2 + PostgreSQL** backend for the SpendWise personal-finance Android app (`~/AndroidStudioProjects/SpendWise`).

It is a learning project, built phase by phase:

| Document | What's inside |
| --- | --- |
| [docs/ROADMAP.md](docs/ROADMAP.md) | The 8-phase plan, technical decisions, progress |
| [docs/PHASE_1_SUMMARY.md](docs/PHASE_1_SUMMARY.md) | What Phase 1 built and taught |
| [docs/PHASE_2_SUMMARY.md](docs/PHASE_2_SUMMARY.md) | Users, login (JWT), ownership, the expand/backfill/contract migration |
| [docs/PHASE_3_SUMMARY.md](docs/PHASE_3_SUMMARY.md) | Transactions, filters/search/sort/pagination, foreign key delete rules, UTC times |
| [docs/PHASE_4_SUMMARY.md](docs/PHASE_4_SUMMARY.md) | Budgets and live account balances: derived values, SUM + LEFT JOIN + GROUP BY |
| [docs/PHASE_5_SUMMARY.md](docs/PHASE_5_SUMMARY.md) | Dashboard, monthly report, trend: GROUP BY, months in the user's time zone |
| [docs/PHASE_6_SUMMARY.md](docs/PHASE_6_SUMMARY.md) | Recurring transactions: background job, idempotency, SKIP LOCKED, date edge cases, fake clock |
| [docs/PHASE_7_SUMMARY.md](docs/PHASE_7_SUMMARY.md) | Production basics: settings, streaming CSV export, one error format, logging + request IDs, Docker |
| [docs/PHASE_8A_SUMMARY.md](docs/PHASE_8A_SUMMARY.md) | Refresh tokens + the Android app on the real API (login, silent refresh, BigDecimal, Room as a cache) |
| [docs/PHASE_8B_SUMMARY.md](docs/PHASE_8B_SUMMARY.md) | The app's dashboard, reports, budgets, balances, recurring rules and settings now come from this API |
| [docs/DEPLOY_EC2.md](docs/DEPLOY_EC2.md) | AWS EC2: creating the instance, all deployment options, systemd + Nginx + HTTPS, the 1 GB memory budget |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Production: Render (Docker) + Neon, the job on a sleeping server, the `tzdata` bug |
| [docs/LEARNING_NOTES.md](docs/LEARNING_NOTES.md) | All concepts so far (sync vs async, pool sizing, money, UUIDs, enums, ...) |

**Current state: all 8 phases done.** Users register and log in (JWT) and record income/expense transactions, with server-side filtering, search, sorting and pagination. Accounts show live balances, and monthly budgets per category show how much is spent. Both are calculated from transactions, never stored. A dashboard, a monthly report and an income-vs-expense trend are aggregated in SQL, with months in each user's own time zone. Recurring rules (rent, subscriptions) create real transactions on schedule through a background job. The Android app now runs entirely on this API (login with refresh tokens; all its data; the dashboard, reports, budgets and balances calculated here). Production basics: per-user settings (currency, budget start day, time zone), a streaming CSV export, one consistent error format, request-ID logging, and Docker Compose. Everything belongs to a user, and each user only sees their own data.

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
│   ├── core/                   ← config, database, errors, security, months + time zones, clock, recurrence dates, scheduler, logging, middleware
│   ├── models/                 ← tables: base (UUID + timestamps), enums, user, category, account, transaction, budget
│   ├── schemas/                ← JSON shapes + reusable types (Name, Money, CurrencyCode, MonthKey ...)
│   ├── repositories/           ← SQL queries
│   ├── services/               ← business rules, commit
│   └── api/                    ← deps (DI) + routes
├── alembic/                    ← migrations
├── scripts/seed_demo_user.py   ← demo user + categories, accounts, 5 transactions, 4 budgets, 2 recurring rules
├── scripts/run_recurring.py    ← create due recurring transactions once (the "cron job" way)
├── scripts/run_worker.py       ← the scheduler as its own process (the Docker `worker` service)
├── scripts/start_production.sh ← container start: migrations, then `fastapi run` on $PORT
├── Dockerfile, docker-compose.yml, .dockerignore
├── render.yaml                 ← Render Blueprint: the production server as code
├── deploy/ec2/                 ← AWS EC2: setup_server.sh, deploy.sh, systemd units, shared Nginx site + /spendwise path, secrets template
├── requirements.txt            ← runtime packages; requirements-dev.txt adds the test tools
├── tests/                      ← tests
└── docs/                       ← roadmap, phase summaries, learning notes
```

Layers: **route → service → repository → model**, like ViewModel → UseCase → DAO.

## First-time setup

```bash
cd ~/BitFuse/Python/spendwise-api
```

```bash
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements-dev.txt
```

`requirements-dev.txt` = the runtime packages (`requirements.txt`, what the Docker image installs) + the testing tools.

Create the database user and databases in `psql -h localhost -d postgres`:

```sql
CREATE ROLE spendwise_api_user WITH LOGIN PASSWORD 'choose-a-password';
CREATE DATABASE spendwise_db OWNER spendwise_api_user;
CREATE DATABASE spendwise_test_db OWNER spendwise_api_user;
```

Then copy `.env.example` to `.env`, put your database password in both URLs, generate a `JWT_SECRET_KEY` (command in the file), choose a `DEMO_USER_PASSWORD`, and run:

```bash
alembic upgrade head
```

```bash
python -m scripts.seed_demo_user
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
| Demo user + starter data (safe to repeat) | `python -m scripts.seed_demo_user` |
| Create due recurring transactions now | `python -m scripts.run_recurring` (the API also does it every hour; turn that off with `RECURRING_SCHEDULER_ENABLED=false`) |
| JSON logs instead of text | `LOG_JSON=true fastapi dev app/main.py --port 8001` |
| Everything in Docker (API on 8002, DB on 5433) | `docker compose up --build` (needs Docker running, e.g. `colima start`, plus `POSTGRES_PASSWORD` and `JWT_SECRET_KEY` in `.env`) |

Postgres.app may not start automatically after a reboot. If `/health` reports `"database": "unavailable"`, open Postgres.app.

Swagger UI: http://127.0.0.1:8001/docs. Port 8001 so it can run next to movie-explorer-api on 8000.

## API (Phase 8)

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/health` | API + database status (no login) |
| POST | `/api/v1/auth/register` | 201 · 409 email taken · 422 invalid (no login) |
| POST | `/api/v1/auth/login` | **form data** `username=<email>&password=...` → `access_token` + `refresh_token` (no login) |
| POST | `/api/v1/auth/refresh` | `{"refresh_token": "..."}` → NEW access + refresh token (the old one stops working) · 401 → log in again |
| POST | `/api/v1/auth/logout` | `{"refresh_token": "..."}` → 204, revokes this login's refresh tokens |
| GET | `/api/v1/auth/me` | The logged-in user |
| PATCH | `/api/v1/auth/me` | Change `fullName` / `timeZone` (IANA name, e.g. `Asia/Karachi`) |
| GET | `/api/v1/categories?type=INCOME\|EXPENSE` | Sorted by type, then name |
| POST | `/api/v1/categories` | 201 · 409 duplicate name for that type · 422 invalid |
| GET · PATCH · DELETE | `/api/v1/categories/{id}` | `type` cannot be changed · DELETE 409 while used by transactions (its budgets are deleted with it) |
| GET | `/api/v1/accounts` | Sorted by name; each with live `income`, `expenses`, `balance` |
| POST | `/api/v1/accounts` | 201 · 409 duplicate name · 422 negative/invalid money |
| GET · PATCH · DELETE | `/api/v1/accounts/{id}` | DELETE 409 while used · currency locked once used |
| GET | `/api/v1/transactions` | `?type=&categoryId=&accountId=&dateFrom=&dateTo=&search=&sort=&limit=&offset=` → `{items, total, limit, offset}` |
| POST | `/api/v1/transactions` | 201 · 422 if the category/account isn't yours or the type doesn't match the category |
| GET · PATCH · DELETE | `/api/v1/transactions/{id}` | |
| GET | `/api/v1/budgets?month=2026-11` | That month's budgets, most used first, with live `spent`, `remaining`, `progress`, `isOverBudget` |
| POST | `/api/v1/budgets` | 201 · 409 category already has a budget that month · 422 not your / not an EXPENSE category |
| GET · PATCH · DELETE | `/api/v1/budgets/{id}` | |
| GET | `/api/v1/dashboard?month=&currency=` | Month totals, budget totals, spending per category, 5 latest transactions (default: this month) |
| GET | `/api/v1/reports/monthly?month=&currency=` | Totals, spending per category with percentages, top category, largest transaction |
| GET | `/api/v1/reports/trend?months=6&endMonth=&currency=` | Income / expenses / net per month, oldest first, empty months as zeros |
| GET · POST | `/api/v1/recurring-transactions` | WEEKLY / MONTHLY / YEARLY rules; a past `startDate` (≤ 1 year) creates missed occurrences at once |
| POST | `/api/v1/recurring-transactions/run` | Create your due transactions now ("sync now"); safe to repeat |
| GET · PATCH · DELETE | `/api/v1/recurring-transactions/{id}` | Pausing/resuming skips missed dates · DELETE keeps generated transactions |
| GET · PATCH | `/api/v1/settings` | `timeZone`, `currency` (default for accounts, budgets, reports), `budgetStartDay` (1-28), `notificationsEnabled` |
| GET | `/api/v1/transactions/export.csv` | Same filters as the list, every matching row, streamed as a CSV download |

Everything except `/health`, `register`, `login`, `refresh` and `logout` needs `Authorization: Bearer <access_token>` (401 without it). You only ever see your own data; another user's item answers 404.

Money is always a **string** in JSON: `"openingBalance": "3700.00"`. IDs are UUIDs. Times are ISO 8601 with a time zone; the API always answers in UTC (`2026-11-05T12:00:00Z`). Months are `"YYYY-MM"` (`"2026-11"`) and start at midnight in **your** time zone (set at register or with `PATCH /auth/me`; default `UTC`). Reports cover one currency at a time (default `USD`).

**Errors** always look like `{"detail": "...", "code": "NOT_FOUND", "requestId": "..."}`, plus `errors: [{field, location, message}]` for validation errors (422). Every response has an `X-Request-ID` header; the same id is in the server logs. Codes: `VALIDATION_ERROR`, `BUSINESS_RULE`, `UNAUTHORIZED`, `FORBIDDEN`, `NOT_FOUND`, `METHOD_NOT_ALLOWED`, `CONFLICT`, `INTERNAL_ERROR`.

Why is login form data and not JSON (and is that less or more secure)? See [Why Login Uses Form Data](docs/LEARNING_NOTES.md#why-login-uses-form-data-not-json-phase-2). Short answer: it's the OAuth2 standard; security comes from HTTPS, not the body format.

In Swagger (`/docs`): register, then click **Authorize**, enter your email as *username* and your password. The demo user is `demo@spendwise.app` with `DEMO_USER_PASSWORD` from `.env`.

```bash
curl -X POST http://127.0.0.1:8001/api/v1/auth/login \
  -d "username=demo@spendwise.app&password=<DEMO_USER_PASSWORD>"
```

```bash
curl -X POST http://127.0.0.1:8001/api/v1/accounts \
  -H "Authorization: Bearer <access_token>" \
  -H "Content-Type: application/json" \
  -d '{"name": "Savings", "type": "BANK", "openingBalance": "1500.50", "currency": "usd"}'
```

## Suggested reading order (all phases)

1. `app/core/database.py`: engine, session, and the connection-pool sizing lesson
2. `app/models/base.py`, `enums.py`, `category.py`, `account.py`
3. `alembic/versions/*_create_categories_and_accounts.py`: read the notes at the top
4. `app/schemas/common.py`, then `category.py` and `account.py`
5. `app/repositories/category_repository.py` → `app/services/category_service.py` → `app/api/routes/categories.py`
6. `tests/conftest.py` → `tests/test_accounts.py`
7. Phase 2: `app/core/security.py` → `app/api/deps.py` (`get_current_user`) → `app/services/auth_service.py` → `app/api/routes/auth.py`
8. `alembic/versions/*_add_users_and_ownership.py`: the expand / backfill / contract migration
9. `tests/test_auth.py` and `tests/test_ownership.py`
10. Phase 3: `app/models/transaction.py` → `app/schemas/transaction.py` (`TransactionFilters`) → `app/repositories/transaction_repository.py` → `app/services/transaction_service.py`
11. `tests/test_transactions.py`
12. Phase 4: `app/repositories/account_repository.py` (`list_balances`, the SQL is in the docstring) → `tests/test_balances.py`
13. `app/models/budget.py` → `app/core/months.py` → `MonthKey` in `app/schemas/common.py` → `app/repositories/budget_repository.py` → `app/services/budget_service.py`
14. `tests/test_budgets.py`
15. Phase 5: `app/core/months.py` (time zones) → `app/repositories/report_repository.py` (every query has its SQL in the docstring) → `app/services/report_service.py` (`trend` fills the gaps)
16. `tests/test_time_zones.py` → `tests/test_reports.py`
17. Phase 6: `app/core/recurrence.py` (anchor rule) → `app/models/recurring_transaction.py` → `app/repositories/recurring_repository.py` (SKIP LOCKED, ON CONFLICT) → `app/services/recurring_generator.py` → `app/core/scheduler.py` → `app/main.py` (lifespan) → `app/core/clock.py`
18. `tests/test_recurrence_dates.py` → `tests/test_recurring.py` (fake clock, idempotency, locking)
19. Phase 7: `app/core/exceptions.py` (one error shape) → `app/core/logging.py` → `app/core/middleware.py` (request id) → `app/schemas/settings.py` → `app/core/months.py` (budget start day) → `TransactionService.export_csv` → `Dockerfile` → `docker-compose.yml`
20. `tests/test_errors_and_logging.py`, `tests/test_settings.py`, `tests/test_export.py`
21. Phase 8A: `app/core/security.py` (refresh token helpers) → `app/models/refresh_token.py` → `AuthService.refresh` → `tests/test_refresh_tokens.py`; then the Android side: `docs/BACKEND_INTEGRATION.md` in the SpendWise app
22. `docs/PHASE_2_SUMMARY.md` … `docs/PHASE_8A_SUMMARY.md` and `docs/LEARNING_NOTES.md`

## Deployment (Render + Neon)

The API runs for free on **Render** (from the `Dockerfile`) with **Neon** PostgreSQL. `render.yaml` describes the server. On the free plan, Compose's 4 containers become one web service: migrations run in the start script, and the recurring job runs inside the API and catches up after the service sleeps. Steps, concepts and the production-only `tzdata` bug: **[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)**.

## Deployment (AWS EC2)

The same API on an EC2 instance (Ubuntu, `t3.micro`): Nginx with HTTPS in front of the API, the API and the worker as systemd services, and the Neon database shared with Render. Several APIs share the instance, one path each: SpendWise is at **`https://<domain>/spendwise/`** (MovieExplorer at `/movieexplorer/`). One-time setup is `deploy/ec2/setup_server.sh`. After that every deploy is one command from your Mac:

```bash
ssh spendwise-ec2 'sudo bash /opt/spendwise/spendwise-api/deploy/ec2/deploy.sh'
```

How to create the instance, the 7 ways to deploy to EC2 (and which fit in 1 GB), and the concepts are in **[docs/DEPLOY_EC2.md](docs/DEPLOY_EC2.md)**.
