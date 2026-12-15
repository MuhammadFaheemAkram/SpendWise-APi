# SpendWise API Roadmap

Backend for the SpendWise Android app (`~/AndroidStudioProjects/SpendWise`), built phase by phase.
Each phase ends with: passing tests, a `docs/PHASE_N_SUMMARY.md`, updated README / LEARNING_NOTES, a review, then a commit.

## Why SpendWise

Chosen over DevJourney, Momentum and Evently because it has the cleanest data model (5 tables) while teaching the most widely used backend skills: authentication and per-user data, aggregation/report queries, exact money handling, server-side filtering, and background jobs. It also fixes real gaps in the Android app (Double money, a stored `spentAmount`, recurring items that never create transactions, an unused budget start day, no category/transaction type check).

Suggested order afterwards: Evently (transactions, concurrency, roles) → Momentum (time zones, recurrence, streaks) → DevJourney (shared content vs user state) → ConnectHub.

## Technical Decisions

| Decision | Choice | Why |
| --- | --- | --- |
| Concurrency model | **Sync** FastAPI (`def` endpoints) + SQLAlchemy 2 `Session` + psycopg 3, connection pool sized to the 40 worker threads | Simpler while learning new backend concepts; FastAPI still serves requests in parallel on a thread pool. Async (`AsyncSession`) is planned for a later project |
| IDs | UUID | Not guessable; the offline-first app already creates UUIDs on the device |
| Money | `NUMERIC(12,2)` ↔ `Decimal`, JSON **string** | Exact arithmetic; no float rounding |
| Enums | Native PostgreSQL ENUM types | Database rejects invalid values too |
| JSON keys | camelCase | Matches the Android DTOs |
| Migrations | Alembic | Versioned schema changes |
| Tests | pytest + FastAPI `TestClient` | Separate test database, emptied after each test |
| Auth | OAuth2 password flow, JWT access tokens (HS256, 60 min), Argon2id hashes | Industry standard; Swagger's Authorize button works out of the box |
| Times | `TIMESTAMPTZ`, aware datetimes required, every connection in UTC, half-open `[from, to)` ranges | One exact moment per value; output doesn't depend on the server's time zone |
| Data isolation | `user_id` on every owned table; services built per user; others' items → 404 | Can't forget the owner filter; doesn't reveal what exists |
| Derived values | Balances and budget `spent` calculated by SQL on every read, never stored | Always correct; the Android stored `spentAmount` goes stale |
| Months | `DATE` (first day) in the database, `"YYYY-MM"` in JSON, boundaries in the user's time zone (`users.time_zone`, IANA name) | Sortable, comparable, matches the Android month key; a month starts at the user's local midnight |
| Background jobs | In-process scheduler thread + cron script, both calling one idempotent `generate_due()` | Simple to read; safe with several servers (SKIP LOCKED + unique constraint) |
| Errors | One JSON shape `{detail, code, requestId, errors?}` for every error, including framework errors and crashes | One parser in the app; `code` to switch on; `requestId` links a user report to the logs |
| Logging | Root logger, request id from a ContextVar on every line, text locally / JSON in Docker | Readable while developing, searchable in production |
| Sessions | 60-min access JWT + 30-day opaque refresh token, rotated on every use, stored hashed, reuse revokes the login | Silent re-login on the phone; stolen tokens die; real logout |
| Deployment | One Docker image, run as `api`, `worker` and `migrate` services | Same build everywhere; web and background work scale and restart independently |
| Reports | Aggregated in SQL (`GROUP BY`), one currency per report, empty months filled with zeros | One query instead of N; never mixes currencies; charts have no gaps |
| Currencies | Never summed across currencies; a budget only counts spending in its own currency | 40 EUR + 100 USD is not 140 of anything |

## Phases

| # | Phase | Main new concepts | Status |
| --- | --- | --- | --- |
| 1 | Foundation + categories and accounts | UUID keys, Decimal money, PostgreSQL enums, reusable `Annotated` types, connection-pool sizing | ✅ Done |
| 2 | Users and authentication | Password hashing, JWT, `current_user` dependency, per-user scoping, 401/403/404, migration adding `user_id` to existing rows | ✅ Done |
| 3 | Transactions | Cross-entity rules (category type must match), ownership checks, server-side filters/search/sort + pagination, indexes, "in use" → 409 (FK `NO ACTION`, not `RESTRICT`), UTC times | ✅ Done |
| 4 | Budgets and account balances | Derived vs stored values, `SUM` + `LEFT JOIN` + `GROUP BY`, composite unique (user, month, category) and column order, CASCADE vs NO ACTION per relationship, months as `DATE` | ✅ Done |
| 5 | Dashboard and reports | `GROUP BY` (category and calculated month), month bucketing in the user's time zone, one query instead of N, filling gaps, user time zone setting | ✅ Done |
| 6 | Recurring transactions | Background scheduler (lifespan thread), idempotent generation (UNIQUE + ON CONFLICT DO NOTHING), FOR UPDATE SKIP LOCKED, anchor-based date maths, injected clock, SET NULL delete rule, partial index | ✅ Done |
| 7 | Production basics | Per-user settings (which belong on the server), budget start day, streaming CSV + CSV injection, one error format, request IDs + JSON logs, Docker image + Compose (api / worker / migrate / db) | ✅ Done |
| 8A | Android integration, part 1 | Refresh tokens (rotation, reuse detection, logout); in the app: Retrofit, login, encrypted token storage, silent refresh with an OkHttp Authenticator, the API's error format, BigDecimal money, Room as a cache; categories, accounts, transactions from the server | ✅ Done |
| 8B | Android integration, part 2 | Budgets, recurring transactions, dashboard and reports from the server; settings sync; remove the app's local maths; cached server answers for offline reading; a data version for refreshing; contract tests | ✅ Done |
| 9 | Deployment (Render + Neon) | Docker image on Render's free plan, Neon direct connection + connection math, migrations at startup, the scheduler inside a sleeping API (catch-up + idempotency), generated secrets, `tzdata` for the slim image (docs/DEPLOYMENT.md) | ✅ Built, deploy pending |
| 10 | Deployment on AWS EC2 | IaaS vs PaaS, security groups, Elastic IP, systemd units (API + worker), Nginx reverse proxy + Let's Encrypt, least privilege + sandboxing, swap/OOM on 1 GB, migrations as a deploy step, IMDSv2, the 7 ways to deploy to EC2 (docs/DEPLOY_EC2.md) | ✅ Built, deploy pending |

### Adjustments made during Phase 1

**Sync instead of async.** Phase 1 was first built fully async, then switched to sync at the developer's request to keep the focus on backend concepts. Async will be used in a later project. A load test after the switch exposed the default-pool deadlock (see PHASE_1_SUMMARY.md), which is now fixed.

**"In use" delete rule moved.**

The plan listed "refuse to delete a category/account that is in use (409)" under Phase 1. There is nothing that can use them until transactions exist, so that rule moves to **Phase 3**, where it can be tested for real. Phase 1 covers 409 for duplicate names instead.

## The plan is complete

All 8 phases are done: the SpendWise Android app now runs on this API. Possible next steps:
- **Here:** refresh-token cleanup job, login rate limiting, an "offline / last updated" hint in the app, CI (tests + Docker build). (Deployment: built in Phase 9, see docs/DEPLOYMENT.md.)
- **Next project** (as planned in "Why SpendWise"): Evently, with **async** FastAPI (`async def` + `AsyncSession`), as decided in Phase 1.

