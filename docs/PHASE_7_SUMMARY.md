# Phase 7: Production Basics

## Phase Goal

Make the API ready to run somewhere other than this Mac, and ready for a real client:
- settings that follow the user;
- a real export;
- errors one parser can handle;
- logs you can actually use;
- a repeatable way to run the whole system (Docker).

## What Was Implemented

**Per-user settings (`GET` / `PATCH /settings`)**
- New user settings: `currency`, `budgetStartDay` (1–28) and `notificationsEnabled`, next to Phase 5's `timeZone`.
- Migration with `server_default`s, plus two CHECK constraints added by hand.
- The **currency** setting is now the default for new accounts, new budgets and every report (`?currency=` still overrides).
- The **budget start day**, which the Android app stored but never used, now moves the start of budget, dashboard and report months:
  - with start day 25, "2026-11" is Nov 25 → Dec 25;
  - this applies to the `GROUP BY` of the trend too.
- Dark mode and the demo flag deliberately stay on the phone.

**CSV export (`GET /transactions/export.csv`)**
- Same filters as the list (shared `TransactionMatchFilters`), every matching row, oldest first.
- **Streamed**: a server-side cursor (`yield_per=500`) feeds a generator that writes 200-row chunks into a `StreamingResponse`.
- Dates in the user's time zone, a UTF-8 BOM for Excel, a download file name, and **CSV-injection** protection.

**One error format**
- `{detail, code, requestId, errors?}` for our errors, validation errors, framework errors (404 unknown URL, 405), database conflicts, and crashes (500).
- Validation errors list `{field, location, message}` and never echo the submitted input.
- A 500 sends no internals; the traceback goes to the log instead.

**Logging and request IDs**
- `setup_logging()`: text or JSON (`LOG_JSON`), on the root logger.
- Middleware:
  - gives every request an id (keeps a valid client `X-Request-ID`);
  - returns the id in `X-Request-ID` and in every error body;
  - logs one line per request (method, path, status, ms).
- A ContextVar + `logging.Filter` put the id on **every** log line of that request.

**Docker**
- `Dockerfile`: Python 3.15-slim, cached dependency layer, non-root user, healthcheck, `fastapi run --workers 2`.
- `docker-compose.yml`: `db` (postgres:18, volume, healthcheck) → `migrate` (`alembic upgrade head`) → `api` + `worker`.
- `scripts/run_worker.py`: the scheduler as its own process, stopped cleanly by SIGTERM.
- `requirements.txt` (runtime) and `requirements-dev.txt` (+ pytest, httpx); `.dockerignore`.

**Tests:** 197 (36 new); 6 existing tests updated on purpose for the new error shape.

## Backend Concepts Demonstrated

- Deciding which settings live on the server; server-side defaults
- Business-cycle months (start day) via one shift trick, in Python and SQL
- Streaming responses, server-side cursors, chunking; route-order pitfalls
- CSV injection, BOMs, `Content-Disposition`
- A single error contract with machine-readable codes; not echoing input; not leaking internals
- Structured logging, correlation (request) IDs, ContextVars, log injection
- Middleware
- Containers: images, layers, non-root, healthchecks, Compose service roles, startup ordering, service-name networking
- Runtime vs dev dependencies; graceful shutdown with signals

## Data Flow

```text
GET /api/v1/transactions/export.csv?type=EXPENSE
  middleware: request_id = header (if valid) or new uuid -> ContextVar
  -> get_current_user, TransactionMatchFilters (422 -> {detail, code: VALIDATION_ERROR, errors, requestId})
  -> StreamingResponse(service.export_csv(filters))
       yield BOM, header
       for row in repository.stream_for_export()        server-side cursor, 500 rows per fetch
           writer.writerow(local date, safe_cell(title), ..., "84.20", ...)
           every 200 rows: yield chunk                  -> sent to the client immediately
       yield last chunk
  middleware: X-Request-ID header, log "GET /api/v1/transactions/export.csv 200 18.2ms" [request_id]
  get_db closes the session after the last chunk

Any error anywhere
  -> exception handler -> error_response(status, code, detail) -> same JSON shape + X-Request-ID
  -> 500 only: logger.exception(...) with the traceback, tagged with the same request id
```

## Important Files

- `app/models/user.py` (settings columns), `alembic/versions/*_add_user_settings.py`
- `app/schemas/settings.py`, `app/services/settings_service.py`, `app/api/routes/settings.py`
- `app/core/months.py`: `month_range` / `current_month` with `start_day`
- `app/repositories/report_repository.py`: `monthly_buckets` with the shift
- `app/repositories/transaction_repository.py` (`stream_for_export`), `app/services/transaction_service.py` (`export_csv`, `safe_cell`)
- `app/core/exceptions.py`, `app/core/logging.py`, `app/core/middleware.py`, `app/main.py`
- `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `scripts/run_worker.py`, `requirements-dev.txt`
- `tests/test_settings.py`, `tests/test_export.py`, `tests/test_errors_and_logging.py`

## Important Classes

- `SettingsService`, `SettingsResponse`, `SettingsUpdate`
- `TransactionMatchFilters`: the shared "which rows" part of the filters
- `error_response()`, `describe_validation_errors()`: the one error shape
- `RequestIdFilter`, `JsonFormatter`, `request_id_var`
- `request_context_middleware`

## API Added / Changed

| Method | Path | Result |
| --- | --- | --- |
| GET · PATCH | `/api/v1/settings` | settings · 422 bad value or a non-server setting (`darkModeEnabled`) |
| GET | `/api/v1/transactions/export.csv` | CSV download, same filters as the list |
| POST | `/api/v1/accounts`, `/api/v1/budgets` | `currency` now defaults to your setting |
| GET | `/api/v1/dashboard`, `/reports/*` | `currency` defaults to your setting; months follow your budget start day |
| (all) | every error | `{detail, code, requestId, errors?}` and an `X-Request-ID` header on every response |

## Problems Found And Fixed During This Phase

1. **Validation errors had a different shape, and echoed the input.** FastAPI's default 422 is a list that includes the submitted values, so a failed register sent the password back. Replaced with `errors: [{field, location, message}]`. Six tests that read the old list were updated on purpose.
2. **The login enumeration test would have broken silently.** It compared the two 401 bodies for equality; each body now has its own `requestId`. The test now compares `detail` and `code`, the parts that matter.
3. **Verified instead of assumed:**
   - that FastAPI 0.163 keeps a `yield` dependency open during a streaming response (it does; the session closes after the last row);
   - that the app runs with runtime-only requirements (a fresh venv without pytest);
   - that the worker stops cleanly on SIGTERM (exit code 0).
4. ~~**Not verified: Docker.**~~ **Verified on 2026-12-06** (deployment phase, docs/DEPLOYMENT.md): the image builds and `docker compose up --build` runs db → migrate → api + worker. Two fixes came out of it: `tzdata` for the slim image's missing old time zone names, and no health check for the `worker` service.

## Interview Notes

- *"What goes in an error response?"* A human message, a stable machine code, a correlation id, and field details for validation. Never stack traces, SQL or the submitted secrets.
- *"How do you trace one request through the logs?"* A request/correlation id: generated or accepted at the edge, stored in context, attached to every log line, and returned to the client.
- *"How do you export a million rows?"* Stream it: a server-side cursor plus a streaming response, written in chunks. Constant memory, and the first bytes go out immediately.
- *"What's CSV injection?"* Spreadsheet formula execution from user-controlled cells. Prefix cells starting with `= + - @` (and tab/CR) with `'`.
- *"Why separate API and worker containers?"* They scale and deploy independently, and background work can't slow down requests. Our job is idempotent, so running it in both would be safe, just wasteful.
- *"Why a non-root user in the container?"* To limit what an attacker can do if the app is compromised.
- *"Settings on the server or the device?"* The server, if its behaviour depends on the setting or it must sync across devices; the device for display preferences.

## Learning Checklist

- [ ] Call a few failing endpoints (bad body, unknown URL, wrong method, someone else's id) and compare the error bodies
- [ ] Find a request in the server log by its `X-Request-ID`; then run with `LOG_JSON=true` and compare
- [ ] Explain why the 422 response must not include the submitted input
- [ ] Set `budgetStartDay` to 25 and explain which transactions the "2026-11" budget now counts
- [ ] Download `/transactions/export.csv` in Swagger, open it in a spreadsheet, and add a transaction titled `=1+1` first
- [ ] Explain the start order in `docker-compose.yml` and why the API uses `db`, not `localhost`
- [ ] Install Docker Desktop and run `docker compose up --build`; then `docker compose logs -f worker`

## Future Improvements

- Phase 8: the Android app talks to this API (login, token storage, the error format, settings sync)
- Refresh tokens and logout; rate limiting on login
- Metrics (request counts, latency, job runs) and error tracking (e.g. Sentry), both keyed by request id
- CI: run the tests and build the Docker image on every push
- Export as XLSX; import from CSV
