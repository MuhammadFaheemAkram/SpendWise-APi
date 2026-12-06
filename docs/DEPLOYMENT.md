# 🚀 Deployment: SpendWise API on Render (Docker) + Neon

> Second deployment, after `movie-explorer-api` (see its `docs/DEPLOYMENT.md` and `docs/DOCKER.md`).
> New this time: **a system with several parts** (API + background job + migrations) squeezed onto **free** hosting, and a bug that only existed inside Docker.

---

## 🎯 Phase Goal

Run SpendWise on the internet for free, so the Android and iOS apps can use it from anywhere:

- **Render** runs the API from our **Docker image** (the same image Docker Compose runs locally).
- **Neon** runs PostgreSQL.
- The recurring-transaction job, the migrations, logging and secrets all have to work **without** the paid extras (background workers, pre-deploy commands) that a bigger setup would use.

### From 4 containers to 1 service

Locally, `docker-compose.yml` runs four containers. On Render's free plan each one has to go somewhere:

| Local (Compose) | Production (free) | Why |
|---|---|---|
| `db` (postgres:18) | **Neon** project | Managed PostgreSQL: backups, updates and SSL are their job |
| `migrate` (`alembic upgrade head`) | **Start script**, before the server starts | Render's free plan has no pre-deploy command or one-off jobs |
| `api` (2 processes) | **Web service**, 1 process | Free = 0.1 CPU / 512 MB; more processes would only compete for it |
| `worker` (scheduler) | **Scheduler thread inside the API** | Render has no free background workers |

The code needed no changes for this. `RECURRING_SCHEDULER_ENABLED` and the idempotent job (Phase 6) were designed so the job can run in its own process **or** inside the API. Deployment is just flipping the switch.

---

## ✅ What Was Implemented

| File | Change |
|---|---|
| `app/core/config.py` | `use_psycopg_driver`: paste Neon's `postgresql://...` URL as is, and `+psycopg` is added (same fix as movie-explorer). `hide_input_in_errors=True`: a bad setting never prints the DB password or JWT secret into logs |
| `requirements.txt` | **`tzdata`** added. This fixes a production-only bug (below) |
| `scripts/start_production.sh` (new) | Migrations (unless `RUN_MIGRATIONS=false`), then `exec fastapi run` on `0.0.0.0:$PORT` with `$WEB_CONCURRENCY` processes and Render's proxy headers trusted |
| `Dockerfile` | `CMD` is now the start script. The `HEALTHCHECK` uses `$PORT` (Render uses 10000) |
| `docker-compose.yml` | `api`: `RUN_MIGRATIONS=false` (the `migrate` service already did it) and `WEB_CONCURRENCY=2` (same as before). `worker`: health check switched off (bug below) |
| `render.yaml` (new) | The Render Blueprint: Docker runtime, free plan, Frankfurt, `/health`, env vars (`DATABASE_URL` secret, `JWT_SECRET_KEY` generated, 1 process, scheduler on, JSON logs) |
| `.env.example` | Note that cloud URLs work as pasted |
| `tests/test_production_config.py` (new) | 12 tests: URL fixing, secrets hidden in errors, old and new time zone names accepted |

### 🐞 Bugs found while testing (none of them showed up on the Mac)

1. **Time zones: "works on my machine", 422 in production.**
   The Docker image is Debian *trixie* slim, and trixie no longer installs the old time zone names (`Asia/Calcutta`, `US/Eastern`, `Asia/Saigon`, ...). Your Mac has all 598 names, but the image had 485. Android's `ZoneId.systemDefault().id` still returns `Asia/Calcutta` on many Indian phones, so **registration would have failed with 422 only on the server**. Fix: the `tzdata` package from PyPI. Python's `zoneinfo` falls back to it automatically when the OS has no file for a zone. Verified in the container: no `/usr/share/zoneinfo/Asia/Calcutta`, yet registering with `"timeZone": "Asia/Calcutta"` returns 201. (PostgreSQL has its own complete time zone list, so the SQL side was always fine.)
2. **Compose's `worker` would be reported "unhealthy" forever.** It inherited the image's `HEALTHCHECK` (call `/health`), but the worker serves no HTTP. It is now switched off for that service.
3. **Docker Compose had never actually run** (Phase 7 noted Docker wasn't installed). It has now: `db` healthy → `migrate` exits 0 → `api` (2 processes, healthy) + `worker` running.

### Verified locally

- The image builds (407 MB), runs Render-style (`PORT=10000`, a plain `postgresql://` URL, 1 process), runs all 8 migrations, starts the scheduler, and `/health` answers `{"status":"ok","database":"ok"}`.
- Without `JWT_SECRET_KEY` the container refuses to start. Register (with `Asia/Calcutta`) → login → `/auth/me` → `/dashboard` all work. A restart skips the migrations that already ran. `docker stop` is graceful (0.4 s, the scheduler stops cleanly).
- 221 tests pass (209 before + 12 new).

---

## 🧠 Backend Concepts Demonstrated

### 1. Dev/prod parity, and why we test the real image

"It passed the tests" meant "it works with **macOS's** time zone files". Production runs **Debian's**. The only way to catch that kind of difference is to run the **exact production artifact** (the image) before deploying. That's the main promise of Docker: the image you test is the image that runs.

### 2. Background jobs on a host that sleeps

A free Render service **sleeps after 15 minutes** without requests, and a sleeping service runs no threads, so the hourly job pauses too. That's acceptable here because the job was built to **catch up**:

- At every start (wake-up), the scheduler runs `generate_due()` **immediately**, then every hour.
- `generate_due()` creates **every** occurrence whose date has passed (a `while next_run_date <= today` loop), not just "this hour's".
- `UNIQUE(recurring_transaction_id, occurrence_date)` + `ON CONFLICT DO NOTHING` make a second run (or two processes at once) harmless: **idempotency**.

So rent due on the 1st is created when the first request of the 1st or later wakes the server. The user always sees it, because seeing it needs a request, and that request wakes the server. (A paid setup would use a Render background worker = our `worker` service, or a Render cron job running `scripts/run_recurring.py`.)

### 3. Connection math on a managed database

Each API **process** has 40 threads and a pool of 20 + 20 connections (the deadlock lesson from Phase 1). So:

```
connections ≈ processes × 40     →  Render: 1 × 40 = 40
```

Neon's **direct** connection string allows about 100 connections on the free compute, so 40 fits comfortably. Neon's `-pooler` URL is for apps with many instances or serverless functions. With one long-running process and its own pool, the direct URL is simpler (and keeps `options=-c timezone=UTC`, which a pooler may not pass through).

**Use a separate Neon project for SpendWise** (not a second database inside the Movie Explorer project). Each Neon project has its own compute, so you get its own connection limit and its own free compute hours, and one app's traffic or outage can't affect the other.

### 4. Migrations at startup: fine for one instance

Running `alembic upgrade head` in the start script is simple and safe **while there's one instance**. With several instances starting together, they would all try to migrate at the same moment. That's why bigger setups use a pre-deploy step (Render paid) or a separate job (our Compose `migrate` service). Same image, different command: the Dockerfile supports both.

### 5. Secrets: generated, never written down

- `JWT_SECRET_KEY` uses `generateValue: true`: Render creates a random 256-bit value once, and it never appears in git, chat or your clipboard.
- **Rotating it logs every user out**, because all existing tokens stop verifying. That's useful after a leak, and surprising if done by accident.
- `DATABASE_URL` uses `sync: false`: Render asks for it once and stores it encrypted.
- `hide_input_in_errors=True`: if a value is wrong, the error names the **setting**, never its **value**.

### 6. Configuration by environment, one image

The same image behaves differently depending only on environment variables:

| Variable | Compose `api` | Render |
|---|---|---|
| `RUN_MIGRATIONS` | `false` (the `migrate` service did it) | `true` (default) |
| `WEB_CONCURRENCY` | `2` | `1` |
| `RECURRING_SCHEDULER_ENABLED` | `false` (the `worker` does it) | `true` |
| `PORT` | 8000 (default) | 10000 (set by Render) |

This is the 12-factor idea from Movie Explorer, applied to a multi-part system.

### 7. Proxy headers

Render terminates HTTPS and forwards plain HTTP with `X-Forwarded-Proto: https` / `X-Forwarded-For`. `--forwarded-allow-ips "*"` lets the server trust those headers (safe because only Render's router can reach the container), so the app knows the real scheme and client address.

---

## 🔄 Data Flow (one deploy)

```
git push origin main
   │
   ▼
Render (Blueprint: render.yaml)
   ├─ docker build  → python:3.15-slim + requirements.txt (incl. tzdata) + code
   ├─ docker run    (DATABASE_URL, JWT_SECRET_KEY, WEB_CONCURRENCY=1, RECURRING_SCHEDULER_ENABLED=true, LOG_JSON=true, PORT=10000)
   │     bash scripts/start_production.sh
   │       ├─ alembic upgrade head          ──► Neon (only new migrations)
   │       └─ exec fastapi run :10000 (PID 1)
   │             └─ lifespan → scheduler thread → generate_due() now, then hourly
   ├─ GET /health → 200 → switch traffic, stop the old container (SIGTERM → graceful)
   ▼
https://spendwise-api-xxxx.onrender.com
```

---

## 🛠 Deploy it: step by step

You create the accounts and projects yourself; both are free, with no card needed.

### Step 1: Create the Neon project

1. https://console.neon.tech → **New Project**.
2. Name `spendwise`, Postgres **18** (same as your Mac), region **AWS Europe Central 1 (Frankfurt)**, the same place as Render.
3. **Connect** → choose the **direct** connection (turn "Connection pooling" **off**; the host must **not** contain `-pooler`) → copy the URL. It looks like:
   `postgresql://neondb_owner:••••@ep-xxxx.eu-central-1.aws.neon.tech/neondb?sslmode=require`
   Paste it as is: `config.py` adds `+psycopg`.

### Step 2: Push the code

Render deploys from GitHub (`SpendWise-APi`, branch `main`), so the commit with `render.yaml` must be pushed first.

### Step 3: Create the service from the Blueprint

1. https://dashboard.render.com → **New** → **Blueprint** → pick the `SpendWise-APi` repository.
2. Render reads `render.yaml` and shows **one web service, `spendwise-api`**.
3. It asks for **`DATABASE_URL`**: paste Neon's direct URL. (`JWT_SECRET_KEY` is generated for you.)
4. **Apply**. The first deploy takes a few minutes (Docker build). The log should show the migrations, then `Starting the API on port 10000 with 1 worker(s)...`, then `Recurring scheduler started`.

### Step 4: Check it works

```bash
curl https://YOUR-SERVICE.onrender.com/health
```

→ `{"status":"ok","database":"ok"}`. Then open `https://YOUR-SERVICE.onrender.com/docs`: register a user with `POST /api/v1/auth/register`, click **Authorize**, log in and call `GET /api/v1/dashboard`.

### Step 5 (optional): A demo user with starter data

The Phase 2 migration already created `demo@spendwise.app` with an **unusable** password: nobody can log in as it, so leaving it alone is safe. To use it, run the seed script **from your Mac against Neon**. The variables below win over `.env`, and `read -s` keeps the secrets out of your screen and shell history:

```bash
read -s "DATABASE_URL?Neon direct URL: " && export DATABASE_URL
```

```bash
read -s "DEMO_USER_PASSWORD?Demo password: " && export DEMO_USER_PASSWORD
```

```bash
python -m scripts.seed_demo_user
```

Then close that terminal tab, so the exported variables don't point your next local command at Neon.

---

## 🧯 Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Deploy fails: `jwt_secret_key ... Field required` | The service wasn't created from the Blueprint, so nothing generated the key | Environment tab → add `JWT_SECRET_KEY` (`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`) |
| `/health` → `"database":"unavailable"` | Wrong `DATABASE_URL`, or the `-pooler` URL | Use Neon's **direct** URL. Check the Logs tab for the real error |
| `QueuePool limit ... reached` / `too many connections` | More processes than planned (`WEB_CONCURRENCY` > 1) or a pooler URL | `WEB_CONCURRENCY=1` and the direct URL (concept 3) |
| Register → 422 `Unknown time zone` | `tzdata` missing from the image | Make sure `requirements.txt` has `tzdata` and the deploy rebuilt the image |
| First request takes 30–60 s | The free service was asleep (cold start), plus Neon waking up | Expected on free. The apps need longer timeouts (next phase) |
| A recurring transaction "appears late" | The service slept through its date | Expected: it's created at the next wake-up (concept 2) |
| Everyone was logged out | `JWT_SECRET_KEY` changed | Expected after a rotation. Change it only on purpose |
| `docker compose up`: `set POSTGRES_PASSWORD in .env` | Compose needs both values in `.env` | See `.env.example` |

---

## 📂 Important Files

| File | Role |
|---|---|
| `render.yaml` | The production server as code |
| `Dockerfile` | The image Render builds (and Compose runs) |
| `scripts/start_production.sh` | Container start: migrations → `exec fastapi run` |
| `docker-compose.yml` | The 4-container local version of the same system |
| `app/core/config.py` | `use_psycopg_driver`, `hide_input_in_errors`, required `jwt_secret_key` |
| `app/core/scheduler.py` + `app/services/recurring_generator.py` | The job that runs inside the API on Render |
| `tests/test_production_config.py` | Guards for the production settings and time zones |

## 🧩 Important Classes / Functions

- `Settings.use_psycopg_driver`: rewrites `postgres://` and `postgresql://` to `postgresql+psycopg://`.
- `check_time_zone()` (`app/core/months.py`): validates IANA names against `zoneinfo.available_timezones()`, which now includes the `tzdata` package's names.
- `RecurringScheduler` + `generate_due()`: the catch-up job (concept 2).

---

## 🎤 Interview Notes

- **"How do you run background jobs on a platform with no workers?"** In-process, with an idempotent catch-up design. Explain the trade-off (pauses while asleep, duplicates prevented by a UNIQUE constraint) and the upgrade path (a dedicated worker or a cron job).
- **"Why did it work locally and fail in the container?"** OS differences (here, time zone data). The answer is to test the real image and add the dependency in the app, not the OS (`tzdata` via pip, so it's pinned like every other package).
- **"Where do migrations run?"** At startup for one instance. A pre-deploy job or one-off task once you have several instances.
- **"How many DB connections does your app need?"** Processes × threads (pool ≥ threads). Know your provider's limit, and know when a pooler (PgBouncer) is needed.
- **"What happens if your JWT secret leaks?"** Rotate it. Every token becomes invalid, so everyone has to log in again. Refresh tokens stored in the DB can also be revoked.

## 📋 Learning Checklist

- [ ] I can explain where each of Compose's 4 containers went on the free plan, and why.
- [ ] I understand why the recurring job still works on a sleeping server.
- [ ] I can calculate the DB connections for N processes and pick direct vs pooled.
- [ ] I can explain the `tzdata` bug and why only the image test caught it.
- [ ] I created the Neon project and the Render Blueprint, and `/health` reports the database `ok`.
- [ ] I registered, logged in and called an authenticated endpoint on the live URL.

## 🔮 Future Improvements

1. **Apps → production URL** (next): the Android `release` build type and iOS Release config point at the Render URL, with longer timeouts for cold starts (on `feature/api-binding`). HTTPS means no cleartext exception is needed.
2. **CI**: GitHub Actions runs `pytest` + `docker build` on every push, so a broken commit never deploys.
3. **Login rate limiting** and a **refresh-token cleanup job**, since the API is now reachable by anyone.
4. **Paid upgrade path**: a background worker (`python -m scripts.run_worker`), a pre-deploy command (`alembic upgrade head`), and 2+ instances with Neon's pooler and a smaller pool.
5. **Monitoring**: an uptime check on `/health`, and log alerts on `"level": "ERROR"`.
