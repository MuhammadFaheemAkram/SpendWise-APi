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

## Shell Gotchas Met Along The Way (Phase 1)

- zsh does not split `$cmd` into words: `alembic $cmd` with `cmd="upgrade head"` fails.
- `GID` is a read-only zsh variable (your group id). Don't use it as a variable name.
- In zsh, quote globs passed to tools: `grep --include='*.py'`.
- `pytest | tail` hides pytest's exit code: check `${pipestatus[1]}` (zsh) or run pytest on its own before committing. (Phase 2)
- macOS `sed` has no `\|` alternation in basic regex. Use `sed -E` or Python. (Phase 2)
