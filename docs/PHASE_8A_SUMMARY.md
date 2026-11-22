# Phase 8A: Refresh Tokens and the Android App on the Real API

## Phase Goal

Connect the SpendWise Android app (`~/AndroidStudioProjects/SpendWise`) to this API, in two steps:
- **8A (this phase):** the foundation, then categories, accounts and transactions.
- **8B:** budgets, recurring transactions, dashboard, reports and settings.

The app must stay logged in without the user noticing token expiry, and money must stay exact from PostgreSQL to the screen.

Decisions made with the developer before starting:
- split the phase into 8A and 8B;
- **read offline, write online**;
- **add refresh tokens**;
- commit the developer's own pending build upgrades separately first.

## What Was Implemented

**API**
- `refresh_tokens` table:
  - `token_hash` (SHA-256, unique);
  - `family_id` (one per login);
  - `expires_at`, `revoked_at`;
  - `replaced_by_id` (self-referencing FK, SET NULL).
- Login now also returns `refresh_token` + `refresh_expires_in` (30 days, `REFRESH_TOKEN_EXPIRE_DAYS`).
- `POST /auth/refresh` **rotates**: it returns new access + refresh tokens and revokes the old refresh token.
- **Reuse detection:** a revoked or used token presented again revokes its whole family → 401.
- `POST /auth/logout` revokes the login's family; it always answers 204.
- Disabled users get 403 on refresh; every other failure is the same 401 message.
- A row lock (`FOR UPDATE`) stops two simultaneous refreshes from both succeeding.
- **Tests:** 209 (12 new).

**Android app** (details in the app's `docs/BACKEND_INTEGRATION.md`)
- **Network:** Retrofit 3 + OkHttp 4 + kotlinx.serialization (same stack as MovieExplorer). `BuildConfig.API_BASE_URL` points at `10.0.2.2:8001` and can be overridden with `-PspendWiseApiBaseUrl`. The INTERNET permission and a cleartext rule (dev hosts only) were added.
- **Auth:**
  - login/register screen;
  - `SpendWiseSessionGate` (spinner / login / app);
  - Settings "Reset demo data" replaced by "Log out".
- **Tokens:**
  - `EncryptedTokenStore` (DataStore + Android Keystore AES/GCM);
  - `AuthInterceptor`;
  - `TokenAuthenticator` (synchronized refresh-and-retry);
  - a separate token-free client for `AuthApi`.
- **Errors:** `ApiException(code, message, requestId, fieldErrors)` parsed from the API's error shape; `NetworkException` when the server can't be reached.
- **Money:** `Money` is now `BigDecimal` with exactly 2 decimals. It's a hand-written class, because of the `BigDecimal.equals` scale gotcha. Form parsing rejects a third decimal.
- **Room as a cache:**
  - money stored as TEXT (TypeConverter);
  - no foreign keys, so the old `REPLACE` + `RESTRICT` crash is gone;
  - destructive migration;
  - `replaceAll` on refresh;
  - wiped on login and logout.
- **Server-backed repositories:** categories, accounts and transactions write to the server first and cache the server's answer, with its real id. The transaction refresh walks all pages.
- **Removed:** the fake API, the demo seeder and the demo-data reset.
- **Other:** debug HTTP logs redact passwords and tokens; `java.time` via core library desugaring.
- **App tests:** 36 unit tests (18 new: Money, mappers, API errors, log redaction, TokenAuthenticator with MockWebServer including the parallel-401 race) and 9 instrumented tests on the emulator.

## Backend Concepts Demonstrated

- Short-lived access tokens + long-lived, revocable refresh tokens
- Refresh token rotation, token families, reuse (theft) detection
- Storing tokens as fast hashes vs passwords as slow hashes
- Row locks against a double refresh
- What a mobile client needs from an auth API (and from its error format)

## Data Flow

```text
App start (tokens on disk, access token expired)
  EncryptedTokenStore: DataStore -> Keystore decrypt -> LoggedIn(tokens)
  Dashboard refresh: GET /categories, GET /accounts, GET /transactions   (in parallel)
     -> 401, 401, 401
  TokenAuthenticator (synchronized):
     thread 1: POST /auth/refresh {refresh_token: R1}
               server: lock row R1, not revoked, not expired
                       -> new access A2 + refresh R2 (same family), R1.revoked_at = now
               save A2/R2 -> retry its GET with A2 -> 200
     threads 2, 3: see A2 != the token they sent -> retry with A2 -> 200
  Room.replaceAll(...) -> Flows -> dashboard

Later, R1 is replayed (stolen copy):
  POST /auth/refresh {R1} -> R1 already revoked -> revoke the family (R2 too) -> 401
  -> the app's next refresh with R2 fails -> tokens cleared -> login screen
```

## Important Files

API:
- `app/core/security.py`: `new_refresh_token`, `hash_refresh_token`
- `app/models/refresh_token.py`, `alembic/versions/*_add_refresh_tokens.py`
- `app/repositories/refresh_token_repository.py`: the locked lookup, `revoke_family`
- `app/services/auth_service.py`: `login`, `refresh`, `logout`
- `app/api/routes/auth.py`, `tests/test_refresh_tokens.py`

Android (`app/src/main/java/co/bitfuse/spendwise/`):
- `core/network/` (`SpendWiseApi`, `AuthApi`, `ApiErrors`, `RedactingHttpLogger`, dto)
- `core/auth/` (`TokenStore`, `EncryptedTokenStore`, `TokenCipher`, `AuthInterceptor`, `TokenAuthenticator`)
- `di/NetworkModule.kt`, `domain/model/Money.kt`, `core/database/Converters.kt`
- `data/repository/{Category,Account,Transaction}RepositoryImpl.kt`, `data/auth/AuthRepositoryImpl.kt`
- `feature/auth/`, `core/navigation/SpendWiseSessionGate.kt`

## API Added / Changed

| Method | Path | Result |
| --- | --- | --- |
| POST | `/api/v1/auth/login` | now also `refresh_token`, `refresh_expires_in` |
| POST | `/api/v1/auth/refresh` | `{"refresh_token"}` → new tokens · 401 unknown/expired/revoked/reused · 403 disabled |
| POST | `/api/v1/auth/logout` | `{"refresh_token"}` → 204 always |

## Problems Found And Fixed During This Phase

1. **The dashboard was empty after login.** Its refresh used to only seed demo data; making it a no-op left the cache empty. The emulator run caught it. It now downloads categories, accounts and transactions (in parallel).
2. **A probable crash in the old app, fixed by design.** `REPLACE` on a category deletes and re-inserts the row, which a `RESTRICT` foreign key refuses. The cache has no foreign keys now.
3. **The old app ignored the server's answer on create**, so the phone and the "server" had different ids. Repositories now cache the server's response.
4. **The login test on the emulator first failed (401)** because the input tool dropped characters. The app correctly showed the server's message. The retry typed slowly and checked the fields first.
5. **Copying MovieExplorer's network setup as-is would have logged passwords and tokens** in debug builds. SpendWise redacts them.

## Interview Notes

- *"Why both an access and a refresh token?"* A short-lived access token limits the damage if it leaks and needs no database lookup; a revocable refresh token gives long sessions and real logout.
- *"What is refresh token rotation?"* Every use returns a new refresh token and invalidates the old one, so a replayed old token reveals theft and kills the session.
- *"How do you handle many 401s at once on Android?"* Synchronize the Authenticator; compare the failed request's token with the current one; only one thread refreshes.
- *"Where do you store tokens on Android?"* Encrypted with a key in the Android Keystore (not plain SharedPreferences), and never in logs.
- *"Offline strategy?"* Here: read from a local cache, write online. Full offline-first needs a write queue, idempotency keys and conflict resolution.
- *"BigDecimal in Kotlin pitfalls?"* `equals` vs `compareTo` (scale), division needs a scale and rounding mode, and never construct from a Double.

## Learning Checklist

- [ ] Log in with curl, refresh twice, then replay the first refresh token and watch the second one die too
- [ ] Explain why `hash_refresh_token` uses SHA-256 while passwords use Argon2
- [ ] Read `TokenAuthenticator` and explain each early `return`
- [ ] Run the app with `ACCESS_TOKEN_EXPIRE_MINUTES=1` on the API and find the `/auth/refresh` line in the server log
- [ ] Explain why Room no longer has foreign keys, and why `fallbackToDestructiveMigration` is now acceptable
- [ ] Explain why `Money(BigDecimal("1.0"), "USD") == Money(BigDecimal("1.00"), "USD")` is true

## Future Improvements

- **8B:** budgets, recurring transactions, dashboard/reports and settings from the server; remove `FinanceAggregation` and the local calculation use cases
- Clean up expired refresh tokens (a job in the worker)
- Rate-limit `/auth/login` and `/auth/refresh`
- Offline writes with a queue and idempotency keys
