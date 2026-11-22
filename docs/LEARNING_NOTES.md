# Learning Notes

Concepts collected across all phases. Each section says which phase introduced it.

## Sync vs Async in FastAPI (Phase 1)

SpendWise uses **sync** endpoints (`def` + `Session`). Async is planned for a later project.

| | `def` endpoint + `Session` (this project) | `async def` endpoint + `AsyncSession` (later) |
| --- | --- | --- |
| Where it runs | A thread from FastAPI's thread pool (40 threads) | The event loop |
| While waiting for the database | That thread sits blocked | The coroutine is suspended; the loop serves other requests |
| Concurrency limit | Number of threads | Number of database connections in the pool |
| Pitfalls | Pool must be sized to the thread count (see below) | Every DB call needs `await`; no lazy loading (`MissingGreenlet`); one blocking call freezes everyone |

Common misconception: sync FastAPI endpoints are **not** handled one user at a time. They run in parallel threads. Async scales further with less overhead, and it is the standard for calling external services (LLM APIs, HTTP, vector databases) concurrently.

Kotlin comparison: `async def` ≈ `suspend fun`, `await` ≈ the point where it suspends.

What changes when converting sync → async (done once in Phase 1, then reverted):

| Sync | Async |
| --- | --- |
| `create_engine`, `sessionmaker`, `Session` | `create_async_engine`, `async_sessionmaker`, `AsyncSession` |
| `db.execute(...)`, `db.commit()` | `await db.execute(...)`, `await db.commit()` |
| `with SessionLocal() as db:` | `async with SessionLocal() as db:` |
| `def endpoint(...)` | `async def endpoint(...)` |
| `TestClient(app)` | `httpx.AsyncClient(transport=ASGITransport(app=app))` + pytest-asyncio |
| Alembic default template | `alembic init -t async` (uses `connection.run_sync`) |

## Connection Pool Sizing (Phase 1)

SQLAlchemy keeps a pool of open database connections that requests borrow. The default is `pool_size=5` plus `max_overflow=10`, so 15 connections.

FastAPI runs sync endpoints on **40** threads. With only 15 connections, a burst of requests deadlocked in our load test:

1. 40 threads start requests; 15 get a connection, 25 wait for one.
2. A connection goes back to the pool when `get_db()` closes the session, and that cleanup also needs a free worker thread.
3. All 40 threads are busy waiting, so nothing is freed until `pool_timeout` (30 s) fails the waiting requests.

**Rule:** `pool_size + max_overflow >= worker threads`. We use 20 + 20 = 40 (`DB_POOL_SIZE`, `DB_MAX_OVERFLOW` in `.env`) and `pool_timeout=10` to fail fast. PostgreSQL allows 100 connections by default, so keep the total across all running app processes below that.

## Session Rules (Phase 1)

1. One `Session` per request, opened and closed by `get_db()` (`with SessionLocal() as session`).
2. Repositories `add` / `flush` / `delete`; services `commit` (one commit per use case).
3. `expire_on_commit=False`: committed objects keep their values.
4. After commit, `db.refresh(obj)` reloads server-generated columns (`created_at`, `updated_at`).

## UUID Primary Keys (Phase 1)

`id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)`

- Unguessable, and safe to generate on the client (offline creation, idempotent retries).
- PostgreSQL stores them natively in 16 bytes.
- In routes, `item_id: uuid.UUID` makes FastAPI reject malformed IDs with 422.

## Money (Phase 1)

- Database: `NUMERIC(12, 2)`. Python: `Decimal`. JSON: a string, `"3700.00"`.
- Build Decimals from strings: `Decimal("0.10")`, never `Decimal(0.1)`.
- Pydantic: `Annotated[Decimal, Field(max_digits=12, decimal_places=2)]`.

## PostgreSQL Enums and Check Constraints (Phase 1)

- `Enum(CategoryType, name="category_type")` creates a real PostgreSQL type, and the database rejects other values.
- Adding a value later needs a migration: `ALTER TYPE category_type ADD VALUE 'X'`.
- `CheckConstraint("currency ~ '^[A-Z]{3}$'")`: `~` is PostgreSQL's regex match.
- Alembic autogenerate does **not** drop enum types in `downgrade()`, so add the drops by hand.

## Reusable Pydantic Types (Phase 1)

```python
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
CurrencyCode = Annotated[str, BeforeValidator(normalize_code), StringConstraints(pattern=r"^[A-Z]{3}$")]
```

- `StringConstraints(pattern=...)` checks the original input. To normalize first, use a `BeforeValidator`.
- `model_config = ConfigDict(extra="forbid")` rejects unknown fields with 422. A child model's config is merged with its parent's.

## Password Hashing (Phase 2)

- Never store passwords, only a **one-way, salted, slow** hash. Argon2id via `pwdlib`: `$argon2id$v=19$m=65536,t=3,p=4$<salt>$<hash>`.
- Hashing ≠ encryption: encryption can be reversed with a key, hashing can't.
- About 50 ms per hash on purpose, so guessing billions of passwords from a stolen database is impractical.
- Cap the password length (128). A huge "password" would make the slow hasher burn CPU.

## JWT Access Tokens (Phase 2)

- `header.payload.signature`, each part base64url-encoded. The payload is **readable by anyone**; the signature (HMAC-SHA256 with `JWT_SECRET_KEY`) makes it tamper-proof.
- Our claims: `sub` (user id), `type` ("access"), `iat` (issued at), `exp` (expiry).
- Always pass `algorithms=[...]` to `jwt.decode`, or a forged `{"alg": "none"}` token might be accepted.
- Stateless: no session table. A token can't be revoked before `exp`, so keep lifetimes short (refresh tokens in Phase 8).

## OAuth2 Password Flow in FastAPI (Phase 2)

- Login takes **form data** `username=<email>&password=...` (`OAuth2PasswordRequestForm`) and returns **snake_case** `access_token` / `token_type`, both required by the standard (RFC 6749), and both relied on by Swagger's Authorize button.
- Requests send `Authorization: Bearer <token>`. `OAuth2PasswordBearer(tokenUrl=...)` reads it.
- Put the user dependency inside the service dependencies, and every endpoint using a service is protected automatically.

## Why Login Uses Form Data, Not JSON (Phase 2)

**Form data is NOT encryption.** These two request bodies are equally readable by anyone who can see the traffic:

```text
Content-Type: application/x-www-form-urlencoded
username=ali%40example.com&password=a-long-secret-phrase

Content-Type: application/json
{"username": "ali@example.com", "password": "a-long-secret-phrase"}
```

Form encoding only escapes special characters (`@` → `%40`). The password is still plain text inside the request.

**What actually protects the password is HTTPS (TLS).** It encrypts the whole request (URL path, headers, body) between the phone and the server, whatever the body format. Rules:

- Production: HTTPS only. Never plain `http://` for anything carrying a password or token.
- Local development (`http://10.0.2.2:8001`) is fine, because the traffic never leaves your machine.
- The server receives the plain password over TLS, hashes it, and compares hashes. The password is never stored.

**So why form data at all?** It's a convention from the **OAuth2 standard** (RFC 6749, "Resource Owner Password Credentials" grant). The standard's token endpoint takes `application/x-www-form-urlencoded` with fields `username` and `password`, and returns `access_token` / `token_type`. Following it gets us:

| Benefit | Why it matters |
| --- | --- |
| FastAPI built-ins | `OAuth2PasswordRequestForm` and `OAuth2PasswordBearer` work with no custom code |
| Swagger "Authorize" button | It speaks OAuth2: it POSTs form data and reads `access_token` |
| Standard clients | OAuth2 libraries (and future third-party clients) already know this format |

**JSON login is also perfectly normal.** Many APIs you've consumed as a mobile developer use `{"email": ..., "password": ...}`. It is **not less secure**; it's just not the OAuth2 standard format. Switching to JSON would mean:

| Impact | Detail |
| --- | --- |
| Security | None, either way (HTTPS is what matters) |
| Swagger | The "Authorize" password form stops working. You'd switch to `HTTPBearer`, which means log in first, then paste the token into Authorize |
| Standards | No longer OAuth2-compliant (only matters if external OAuth2 clients use the API) |
| Code | A JSON schema (`LoginRequest`) instead of `OAuth2PasswordRequestForm` |
| Android | `@Body LoginRequest` instead of `@FormUrlEncoded` + `@Field` |

Calling the form endpoint from Android is one annotation:

```kotlin
@FormUrlEncoded
@POST("auth/login")
suspend fun login(
    @Field("username") email: String,
    @Field("password") password: String,
): TokenResponseDto   // fields: access_token, token_type, expires_in (use @SerialName)
```

iOS (`URLSession` with an `application/x-www-form-urlencoded` body) and Flutter (`http.post(url, body: {...})` sends form data by default) are equally simple.

If a client team strongly prefers JSON, a common compromise is to keep the standard form endpoint **and** add a JSON one (for example `POST /auth/login/json`) that calls the same `AuthService.login()`.

## 401 vs 403 vs 404 (Phase 2)

| Code | Meaning | SpendWise examples |
| --- | --- | --- |
| 401 | Not authenticated: who are you? | No token, bad signature, expired, deleted user, wrong password |
| 403 | Authenticated but not allowed | Disabled account |
| 404 | Not found, **or not yours** | Another user's category id (a 403 would confirm it exists) |

A 401 must include `WWW-Authenticate: Bearer`.

## User Enumeration and Timing (Phase 2)

- Same message for "unknown email" and "wrong password": `Incorrect email or password.`
- Same **time** too: for an unknown email, still run one password hash check (`waste_time_like_a_password_check`), so response times don't reveal which emails exist.

## Ownership / Multi-Tenancy (Phase 2)

- Every owned table: `user_id` FK → `users.id`, `ON DELETE CASCADE`, **indexed** (it's in almost every WHERE).
- Uniqueness becomes per user: `UNIQUE (user_id, name)`.
- Repositories have no "get by id" without a `user_id`, and services are built for one user, so forgetting the filter is hard.

## Migrating a Table That Already Has Data (Phase 2)

Autogenerate wrote `add_column(user_id, nullable=False)`, which fails with `NotNullViolation` when rows exist. Use **expand → backfill → contract**:

1. Add the column as nullable.
2. `UPDATE` every existing row with a value (here: a demo owner).
3. `ALTER COLUMN ... SET NOT NULL`, then add constraints and the foreign key.

Use raw SQL (`op.execute`) for data steps; migrations shouldn't import app code that will change later. PostgreSQL runs DDL inside a transaction, so a failed migration rolls back completely.

## Server-Side Filtering, Search, Sort and Pagination (Phase 3)

- Filter in SQL, not in the app: the client downloads one page, PostgreSQL uses indexes, and all clients get identical rules.
- Build the WHERE conditions **once** (`_conditions()`) and reuse them for the page query and the `count` query, so `total` always matches.
- Query parameters can be a Pydantic model: `filters: Annotated[TransactionFilters, Query()]`. camelCase aliases become the URL names, and a `@model_validator(mode="after")` can compare fields (`dateFrom < dateTo`).
- **Sort whitelist:** accept an enum (`NEWEST`, `OLDEST`, ...) and map it to ORDER BY. Never pass a client string into ORDER BY.
- **Stable order:** always end ORDER BY with a unique column (`id`), or pages can repeat or skip rows.
- **Half-open ranges** `[dateFrom, dateTo)`: from included, to excluded. "November" = `2026-11-01T00:00Z` to `2026-12-01T00:00Z`, with no gaps and no `23:59:59.999`.
- **Escape LIKE wildcards:** `%` and `_` in user input must be escaped (`50%` → `50\%`), then `ilike(pattern, escape="\\")`.

## Indexes (Phase 3)

- PostgreSQL indexes primary keys and UNIQUE constraints automatically, but **not foreign keys**. Index them yourself (`index=True`), or "is this category used?" and deletes become slow full scans.
- A **composite index** `(user_id, occurred_at)` serves `WHERE user_id = ? ORDER BY occurred_at DESC LIMIT 20` directly from the index, with no sort over all rows.

## Foreign Key Delete Rules (Phase 3)

| Rule | Effect | When checked | Used for |
| --- | --- | --- | --- |
| `CASCADE` | Delete the children too | n/a | `transactions.user_id`, `categories.user_id` |
| `NO ACTION` (default) | Refuse while referenced | **End** of the statement | `transactions.category_id`, `.account_id` |
| `RESTRICT` | Refuse while referenced | **Immediately** | Not used: it breaks deleting a user, because the user's categories are deleted before their transactions in the same cascade |

The service checks first to give a readable 409 ("used by 3 transactions"); the foreign key is the safety net.

## Validating IDs From the Client (Phase 3)

Every id in a request body (`categoryId`, `accountId`) must be checked against the logged-in user, not only the id in the URL. Otherwise a user could attach their data to someone else's category. Not found or not yours in the body → **422**; in the URL → **404**. Valid but conflicting with current data → **409**.

## Time Zones (Phase 3)

- Store moments as `TIMESTAMPTZ` and require time zones in the API (`AwareDatetime`): a naive `2026-11-05T14:30:00` is ambiguous, so it gets 422.
- PostgreSQL shows TIMESTAMPTZ in the **connection's** time zone, which defaults to the server machine's. Set `connect_args={"options": "-c timezone=UTC"}` so the API always answers in UTC (`...Z`); the app converts to local time for display.
- In URLs, a `+` in an offset must be encoded as `%2B` (a raw `+` means a space), or just use `Z`.

## Pydantic Gotcha: Optional Constrained Types (Phase 3)

`Annotated[str | None, StringConstraints(max_length=500)]` applies the constraint to `None` too, and crashes. Constrain the `str` first, then make it optional: `Annotated[str, StringConstraints(...)] | None`.

## Stored vs Derived Values (Phase 4)

- **Store** what the user decides (opening balance, budget limit). **Derive** whatever can be calculated from other data (current balance, amount spent).
- A stored copy of derived data must be updated on *every* change to the data it comes from: add, edit, delete, and moving a transaction to another account or category. Miss one path and it's wrong forever. The Android `BudgetEntity.spentAmount` is exactly that bug: nothing updates it.
- Deriving costs a query per read, but PostgreSQL sums thousands of rows in milliseconds with the right index. Store a derived value only when measurements show the query is too slow, and then keep it correct with a database trigger or a single code path.

## Aggregation: SUM + LEFT JOIN + GROUP BY (Phase 4)

```sql
SELECT accounts.*,
       COALESCE(SUM(t.amount) FILTER (WHERE t.type = 'INCOME'),  0.00) AS income,
       COALESCE(SUM(t.amount) FILTER (WHERE t.type = 'EXPENSE'), 0.00) AS expenses
FROM accounts LEFT OUTER JOIN transactions t ON t.account_id = accounts.id
WHERE accounts.user_id = ?
GROUP BY accounts.id
```

| Piece | Why |
| --- | --- |
| `LEFT OUTER JOIN` | Keeps rows with no matches (a new account with no transactions). An inner `JOIN` would drop them. |
| `GROUP BY accounts.id` | One result row per account. Grouping by the primary key lets you select all of that table's columns. |
| `SUM(...) FILTER (WHERE ...)` | Several conditional sums in one pass (PostgreSQL). Elsewhere: `SUM(CASE WHEN ... THEN amount END)`. |
| `COALESCE(x, 0.00)` | `SUM` over zero rows is `NULL`, not 0. Use `0.00`, not `0`, so the JSON says `"0.00"`. |

SQLAlchemy: `func.coalesce(func.sum(Transaction.amount).filter(Transaction.type == ...), Decimal("0.00"))` and `.outerjoin(...)`, `.group_by(...)`.

**Subquery first, then join** (budgets): sum the spending per category in a subquery (`.subquery()`), then `LEFT JOIN` the budgets to it. Each step answers one question and can be tested on its own in psql.

## Multi-Currency Rule (Phase 4)

Never add amounts in different currencies: 40 EUR + 100 USD is not 140 of anything. A budget has a currency, and only EXPENSE transactions in accounts with **that** currency count as spent. (Converting with exchange rates is a separate feature, with its own rate table and dates.)

## Composite Unique Constraints and Column Order (Phase 4)

`UniqueConstraint("user_id", "month", "category_id")` means "one budget per category per month, per user". PostgreSQL enforces it with an index, and an index can serve any query that filters on its **leading** columns:

- `(user_id, month, category_id)` serves `WHERE user_id = ? AND month = ?` (the budget list) ✅
- `(user_id, category_id, month)` would not, because `month` comes after `category_id` ❌

Same uniqueness either way, so pick the order that also speeds up your most common query.

## Months as Dates, and Custom Pydantic Types (Phase 4)

- Store a month as a `DATE` (the first day) plus `CHECK (EXTRACT(DAY FROM month) = 1)`, not as text `"2026-11"`. Dates sort, compare and do arithmetic correctly.
- The API still speaks `"2026-11"`. One `Annotated` type does the translation: `BeforeValidator` (text → date on input), `PlainSerializer(..., when_used="json")` (date → text in JSON output), `WithJsonSchema` (Swagger shows a `YYYY-MM` string).
- **Gotcha:** without `when_used="json"`, `model_dump()` also returns the string, and SQL then compares a `DATE` with text: `operator does not exist: date = character varying`.
- Month ranges reuse Phase 3's half-open rule: `[Nov 1 00:00, Dec 1 00:00)`. December rolls over to January (`next_month()`, tested).
- Phase 4 used UTC midnight, so a user in Karachi (UTC+5) spending at 01:00 on Dec 1 was still "November". **Fixed in Phase 5** with the user's time zone (next sections).

## CASCADE or NO ACTION? Decide Per Relationship (Phase 4)

| Child → parent | Rule | Reason |
| --- | --- | --- |
| `transactions.category_id` | NO ACTION → 409 | Financial **history** must never vanish as a side effect |
| `budgets.category_id` | CASCADE | A budget is a **plan** for its category; without the category it means nothing |

Ask: "If the parent is deleted, is the child worthless (CASCADE), or valuable and needs a decision from the user (block it, 409)?"

## SQLAlchemy Gotcha: The Identity Map (Phase 4)

A session keeps **one Python object per row**. When a later query returns that row, you get the same object back, with its in-memory values, not the database's. So after `limit_amount = Decimal("200")` and `commit()`, a query still returned `Decimal("200")` and the JSON said `"200"`, not the stored `NUMERIC(12,2)` value `"200.00"`.

Fix: `db.refresh(obj)` after `commit()` re-reads the row (stored values, new `updated_at`). With `expire_on_commit=False` (our setting), SQLAlchemy never does this for you.

## Circular Imports and `TYPE_CHECKING` (Phase 4)

`app.repositories` imports `app.schemas` (for `TransactionFilters`), so `app.schemas` can't import `app.repositories` back, or one package is half-loaded when the other needs it. When a schema only needs a class for a **type hint**:

```python
from typing import TYPE_CHECKING
if TYPE_CHECKING:            # True for the editor / type checker, False when the app runs
    from app.repositories import BudgetProgress

def from_progress(cls, item: "BudgetProgress"): ...   # hint in quotes
```

Kotlin has no such problem, because its compiler sees all files at once. Python runs imports top to bottom, at runtime.

## The User's Time Zone (Phase 5)

- A month is a **local** idea: November starts at `2026-10-31 19:00Z` for a Karachi user and at `2026-11-01 04:00Z` for a New York user. Stored moments stay in UTC; only the **boundaries** move.
- Store the zone **on the user** (`users.time_zone`, an IANA name like `Asia/Karachi`), not per request: background jobs (Phase 6) need it with no request around. Android sends `TimeZone.getDefault().id` (`PATCH /auth/me`).
- Use zone **names**, not offsets: `+05:00` can't know about daylight saving time; `America/New_York` is UTC-4 in summer and UTC-5 in winter. Python's `zoneinfo` handles it: `datetime(2026, 11, 1, tzinfo=ZoneInfo("America/New_York"))`.
- "Current month" depends on the zone too: at 23:30 UTC on Nov 30 it's already December in Karachi.
- Adding a NOT NULL column with the **same** value for every existing row needs no expand/backfill: `server_default='UTC'` fills existing rows in one step (compare with Phase 2, where every row needed a different owner).

## GROUP BY Month in a Time Zone (Phase 5)

```sql
SELECT date_trunc('month', timezone('Asia/Karachi', occurred_at)) AS month, SUM(...)
FROM transactions ... GROUP BY month ORDER BY month
```

- `date_trunc('month', occurred_at)` alone cuts months in the **connection's** zone (UTC for us). That's a silent bug for every non-UTC user.
- `timezone(zone, ts)` (= `ts AT TIME ZONE zone`) turns a moment into local wall-clock time **first**; then `date_trunc` cuts the local month.
- `GROUP BY` returns only months that **have** rows. A chart needs every month, so fill the gaps: either in Python (what we do: walk month by month, zero when missing) or in SQL with `generate_series()` + `LEFT JOIN`.

## One Query Instead of N (Phase 5)

| Question | N-query way | One-query way |
| --- | --- | --- |
| Spending per category | one `SUM` per category (8 queries) | `GROUP BY category_id` |
| Income/expense for 6 months | one query per month (6 queries) | `GROUP BY date_trunc('month', ...)` |
| Totals for a month | one query per type | `SUM(...) FILTER (WHERE type = ...)` |

Each query is a network round trip, so 1 beats N even when each of the N is fast. Watch for it with `SQL_ECHO=true`: a burst of near-identical SELECTs means an N+1.

## Background Jobs (Phase 6)

- Work that must happen **without a request** (create this month's rent, send reminders) needs a background job. The phone can't do it reliably: the Android worker never runs while the phone is off, and its `doWork()` here was empty.
- Our scheduler is a plain thread started in FastAPI's **lifespan** (startup/shutdown hook). It runs once at startup (to catch up after downtime), then every hour. `threading.Event().wait(timeout)` sleeps but wakes instantly on `stop()`.
- A failing run is **logged, not raised**, or one bad run would kill the thread forever.
- Production alternatives: cron or a Kubernetes CronJob running `python -m scripts.run_recurring`, APScheduler, Celery beat. Keep the job logic in a plain function (`generate_due`) so any of them can call it.

## Idempotency: Safe to Run Twice (Phase 6)

A job WILL run twice sometimes (a retry after a crash, two servers, a manual "sync now"). Make the second run harmless:

1. **A unique constraint on the natural key**: `UNIQUE (recurring_transaction_id, occurrence_date)`, so one rule can create one transaction per date, ever.
2. **`INSERT ... ON CONFLICT DO NOTHING RETURNING id`**: a duplicate is skipped silently, and `RETURNING` tells you whether a row was inserted. SQLAlchemy: `postgresql.insert(Model).values(...).on_conflict_do_nothing(constraint=...)`.
3. **Commit the side effect and the bookkeeping together**: the new transaction and the rule's new `next_run_date` are in one commit, so a crash can't save one without the other.

## Job Queues in PostgreSQL: FOR UPDATE SKIP LOCKED (Phase 6)

```sql
SELECT ... FROM recurring_transactions WHERE <due> ORDER BY next_run_date LIMIT 1
FOR UPDATE OF recurring_transactions SKIP LOCKED
```

- `FOR UPDATE` locks the row until COMMIT: no other worker can process it meanwhile.
- `SKIP LOCKED` makes other workers **skip** locked rows instead of waiting, so N workers share the work without blocking each other.
- Claim **one** row, process it, commit, repeat. The lock is held only briefly.
- After locking, use the values you just read (`populate_existing=True`), not a cached copy from the session's identity map.
- This is how many production job queues on PostgreSQL work (e.g. `pg-boss`, `good_job`, Oban).

## Recurring Dates: Compute From the Anchor (Phase 6)

- Calculate the n-th occurrence from the **start date**: `start + n months`, never "previous + 1 month". Stepping from the previous date drifts: Jan 31 → Feb 28 → Mar 28 → ... forever.
- Clamp to the month's last day: Jan 31 + 1 month = Feb 28 (29 in leap years); Feb 29 + 1 year = Feb 28.
- A schedule date is a **local calendar date** (`DATE`), not a moment. "Due" = `next_run_date <= the user's local today`, computed in SQL with `timezone(users.time_zone, now)`.
- Give generated transactions a time far from midnight (**noon** local) so a time-zone conversion never moves them to another day.
- Product decisions are part of the design: re-enabling a paused rule **skips** missed occurrences, and catch-up after downtime **creates** them.

## Testing Time: Inject a Clock (Phase 6)

- Code that calls `datetime.now()` directly can only be tested on the right day. Ask a `Clock` object instead; tests pass a `FixedClock` and move it with `clock.set(...)`.
- In FastAPI, the clock is a dependency (`get_clock`), so tests swap it with `app.dependency_overrides`, like `get_db`.
- Android equivalent: inject `java.time.Clock` and use `Clock.fixed(...)` in tests.

## Migrations: Enum Types Shared by Two Tables (Phase 6)

- `recurring_transactions.type` reuses the existing `transaction_type` enum. Autogenerate tried to `CREATE TYPE` it again → `type "transaction_type" already exists`. Use `postgresql.ENUM(..., create_type=False)` in the migration.
- Autogenerate doesn't detect CHECK constraints added to **existing** tables; add them by hand (`op.create_check_constraint`).
- PostgreSQL DDL is transactional: the failed half-migration was rolled back completely, with nothing to clean up.
- **Never edit a migration that has already been applied.** If it's only on your machine, `alembic downgrade` *first*, then edit, then upgrade. Edited afterwards, the downgrade can't find what it expects (we hit this and fixed the dev DB by hand).

## CHECK Constraints Must Survive Your Delete Rules (Phase 6)

The first constraint said "`recurring_transaction_id` and `occurrence_date` are both set or both empty". But `ON DELETE SET NULL` empties only the foreign key column, so deleting a rule produced "id empty, date set" and PostgreSQL refused the delete. A test caught it. When you add a CHECK, walk through every `ON DELETE` path that touches those columns.

## Which Settings Belong on the Server? (Phase 7)

| Setting | Where | Why |
| --- | --- | --- |
| currency, budget start day, time zone | server | the server's calculations depend on them |
| notifications on/off | server | the server will send the reminders |
| dark mode | phone | a display choice; can differ between your phone and tablet |
| "demo data initialized" | phone | describes that device's local database |

Rule: store it on the server when the **server's behaviour** depends on it, or when it must **follow the user** to every device. Server defaults (`currency or self.user.currency`) mean clients can leave fields out.

## Budget Start Day: Shifting Instead of Special Cases (Phase 7)

- A "month" starting on the 25th is `[Nov 25, Dec 25)`, labelled "2026-11" (the month it starts in).
- Allow 1-28 only: day 29-31 doesn't exist in every month, and "starts on Feb 30" has no good answer.
- One trick handles both "which cycle is today?" and "GROUP BY cycle": **shift back by (start_day - 1) days, then take the month**. In SQL: `date_trunc('month', local_time - make_interval(days => start_day - 1))`.

## Streaming Responses (Phase 7)

- `StreamingResponse(generator)` sends each `yield`ed chunk as soon as it's produced. The client starts receiving before the server has finished, and the server never holds the whole file in memory.
- Pair it with a **server-side cursor** (`execution_options(yield_per=500)`): PostgreSQL sends rows in batches instead of all at once. Constant memory for 50 or 500,000 rows.
- Yield in **chunks** (here 200 rows), not per row (too many tiny writes) or all at once (that's not streaming).
- The DB session must stay open until the stream ends. In FastAPI 0.163, a `yield` dependency closes **after** a streaming response finishes. This has changed between versions, so we checked it with an experiment.
- Route order matters: `/transactions/export.csv` must be declared before `/transactions/{transaction_id}`, or the UUID route catches it (422).

## CSV for Humans (Phase 7)

- **CSV injection** (OWASP): a cell starting with `=`, `+`, `-`, `@`, tab or CR is run as a formula by Excel/Sheets. A transaction titled `=HYPERLINK(...)` could leak data or trick the user. Prefix such cells with `'`.
- Start the file with a UTF-8 **BOM** (`\ufeff`), or Excel shows "CafÃ©" instead of "Café".
- Dates in the user's time zone, money as plain decimal text; `Content-Disposition: attachment; filename="..."` makes it a download.

## One Error Format (Phase 7)

```json
{"detail": "Budget ... was not found.", "code": "NOT_FOUND", "requestId": "5f2c...",
 "errors": [{"field": "limitAmount", "location": "body", "message": "..."}]}
```

- `detail` for people, `code` for code (stable, unlike message text), `requestId` for support, `errors` only for validation.
- Override **every** source of errors: your own (`AppError`), validation (`RequestValidationError`), the framework (`StarletteHTTPException`: unknown URL, wrong method), the database (`IntegrityError`), and crashes (`Exception`).
- **Never echo input in errors**: FastAPI's default 422 includes the submitted value, so a failed register would send the password back.
- **Never leak internals in a 500**: no traceback, SQL or paths for the client; the full traceback goes to the log, linked by the request id.

## Logging and Request IDs (Phase 7)

- Configure the **root** logger once (`setup_logging`); modules just use `logging.getLogger(__name__)`.
- Middleware gives every request an id (or keeps the client's, if it looks like an id), puts it in a **ContextVar**, returns it in `X-Request-ID`, and logs one line: method, path, status, duration.
- A `logging.Filter` copies the ContextVar onto every record, so **every** log line of that request carries the id, even from deep in a service.
- Text logs locally, **JSON logs** in production: one object per line, searchable by field (`status=500`, `request_id=...`).
- Don't log secrets or personal data: no Authorization header, no bodies, no query strings.
- Validate client-supplied ids (`[A-Za-z0-9._-]{1,64}`), or someone can write fake lines into your logs ("log injection").

## Docker and Compose (Phase 7)

- **Image** = your app + Python + dependencies, built once (`Dockerfile`). **Container** = a running copy. **Compose** = several containers that work together (`docker-compose.yml`).
- Copy `requirements.txt` and `pip install` **before** copying the code: Docker caches that slow layer until requirements change.
- Run as a **non-root** user; keep secrets out of the image (`.dockerignore` excludes `.env`); configure with environment variables.
- One image, several **roles**: `migrate` (runs once), `api` (HTTP), `worker` (background job). `depends_on` with `service_healthy` / `service_completed_successfully` orders the startup.
- Inside Compose, other services are reached by **service name** (`db:5432`), not `localhost`.
- Separate runtime and dev requirements, so the production image has no test tools.
- The worker handles **SIGTERM** (what `docker stop` sends) to stop cleanly.

## Refresh Tokens and Rotation (Phase 8A)

| | Access token | Refresh token |
| --- | --- | --- |
| Lifetime | 60 minutes | 30 days |
| Format | JWT (signed, self-contained) | random string (`secrets.token_urlsafe(48)`) |
| Stored on the server? | No: the signature is checked | Yes, as a SHA-256 **hash**, so it can be revoked |
| Sent | On every request (`Authorization: Bearer`) | Only to `/auth/refresh` and `/auth/logout` |

- **Rotation:** every refresh returns a NEW refresh token and revokes the old one.
- **Reuse detection:** a revoked token used again means a replay, either theft or a client bug. Revoke the whole **family** (that login, that device) and answer 401. The thief's copy dies too.
- **Family** = all tokens descended from one login. Logging out on the phone doesn't log out the tablet.
- **SHA-256, not Argon2:** a refresh token has 384 random bits, so no one can guess it, and a fast hash allows an indexed lookup on every refresh. Passwords are guessable, so they need slow hashes.
- **Row lock** (`SELECT ... FOR UPDATE`) on the token row, so two simultaneous refreshes can't both succeed.
- Logout can't kill an access token (stateless JWT): it stays valid until it expires (max 60 min). That's why access tokens are short.

## The Mobile Client Side (Phase 8A, in the SpendWise Android app)

- **OkHttp Authenticator:** called automatically on a 401; refresh, then return the request with the new token (or null to give up). Every API call gets refresh-and-retry for free. Give it its own HTTP client (without the authenticator), or a 401 from `/auth/refresh` would recurse.
- **The refresh race:** several requests fail at once → `synchronized`; the first refreshes, the others see the new token and just retry. Without it, the server sees the same refresh token twice = "theft" = logged out. (Verified on the emulator: 3 parallel 401s → 1 refresh.)
- **Token storage:** DataStore, value encrypted with an AES key that lives in the **Android Keystore** (it can't be extracted).
- **Money:** `BigDecimal` from JSON string to screen; `BigDecimal.equals` compares scale ("1.0" ≠ "1.00"), so normalize to 2 decimals.
- **Room's new role:** a cache of the server, not the source of truth. That means no foreign keys, destructive migrations are fine, refresh = replace all, and it's wiped on login/logout (privacy between users).
- **Never log secrets:** debug HTTP logs redact passwords and tokens.

## Server-Calculated Screens on a Phone (Phase 8B)

- **Move the maths, keep the screen:** the app's dashboard, report, budget progress and balances now come from `GET /dashboard`, `/reports/monthly`, `/budgets`, `/accounts`. The phone no longer downloads every transaction to add them up.
- **Cache the answer, not the inputs:** the last response per month is stored as JSON (`api_snapshots`, key `dashboard:2026-11`), so the screen still works offline, like an HTTP cache. Re-creating the server's SQL in SQLite would mean two implementations of every rule.
- **Invalidate on write:** server-calculated numbers go stale when data changes elsewhere. Every successful write bumps a version counter; screens refresh on `combine(month, version)`. (Alternatives: push notifications or WebSockets from the server, or ETags plus conditional requests.)
- **PATCH only what the user changed:** the app's recurring-rule edit no longer sends dates, so the server keeps the schedule. The old app recomputed `nextRunDate` on every edit.

## Contract Tests With Recorded Responses (Phase 8B)

Record real responses from the API (`src/test/resources/api/*.json` in the app) and decode them in the client's unit tests with the client's real JSON settings. If the API renames `netBalance`, a fast unit test fails, instead of a screen showing $0.00. Re-record when the API changes on purpose. (A step further: consumer-driven contract testing tools such as Pact.)

## Shell Gotchas Met Along The Way (Phase 1)

- zsh does not split `$cmd` into words: `alembic $cmd` with `cmd="upgrade head"` fails.
- `GID` is a read-only zsh variable (your group id). Don't use it as a variable name.
- In zsh, quote globs passed to tools: `grep --include='*.py'`.
- `pytest | tail` hides pytest's exit code: check `${pipestatus[1]}` (zsh) or run pytest on its own before committing. (Phase 2)
- macOS `sed` has no `\|` alternation in basic regex. Use `sed -E` or Python. (Phase 2)
- In zsh, `path` is tied to `$PATH`: `for ...; do path=...` wipes the command search path, and `curl`, `wc` etc. "disappear". Same family as `GID`. Use another name (`endpoint`). (Phase 8B)
