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

## Shell Gotchas Met Along The Way (Phase 1)

- zsh does not split `$cmd` into words: `alembic $cmd` with `cmd="upgrade head"` fails.
- `GID` is a read-only zsh variable (your group id). Don't use it as a variable name.
- In zsh, quote globs passed to tools: `grep --include='*.py'`.
