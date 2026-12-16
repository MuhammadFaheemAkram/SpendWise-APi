# ☁️ Deploying SpendWise on AWS EC2

> Before this: [DEPLOYMENT.md](DEPLOYMENT.md) (Render + Neon). Render was a **PaaS**: you push code and it does the rest.
> **EC2 is a bare Linux server (IaaS).** Everything Render did silently (HTTPS, restarts, logs, deploys, OS updates) is now yours, and that's exactly what makes it a good learning step.

---

## 🎯 Phase Goal

1. Create a small EC2 instance on the AWS Free plan, the right way (region, firewall, fixed IP, keys).
2. Understand **all the ways** code can get onto an EC2 instance, and what fits in **1 GB of RAM**.
3. Deploy SpendWise with the most fundamental one: **git pull + Python venv + systemd + Nginx + HTTPS**, automated by two scripts.
4. Leave the door open for the next steps (auto-deploy from GitHub, then Docker), and for the other APIs later.

The database stays on **Neon** (the same database the Render deployment uses), so this phase is only about the server.

---

## 💳 The AWS Free plan (accounts created since 15 July 2025)

- **Credits, not "free hours".** New accounts get **$100 of credits at sign-up, plus up to $100 more** for trying core services. Everything you run spends credits: instance hours, the public IPv4 address, disk, traffic.
- **It ends after 6 months, or when the credits run out**, whichever comes first. Then you either upgrade to a paid plan or the account is closed.
- **Free-plan EC2 types:** `t3.micro`, `t3.small`, `t4g.micro`, `t4g.small`, `c7i-flex.large`, `m7i-flex.large`. (Older accounts had `t2.micro`/`t3.micro` for 12 months.)
- **Rough monthly cost** (Frankfurt, always on): `t3.micro` (2 vCPU burst, **1 GB**) ≈ $9, `t3.small` (**2 GB**) ≈ twice that, public IPv4 ≈ $3.60, 20 GB gp3 disk ≈ $2. So a `t3.micro` setup uses about **$15 of credits a month**. Prices change, so check the console.
- **Set a budget alert on day one:** Billing → **Budgets** → Create budget → "Monthly cost budget", for example $10, with your email. AWS then warns you before money (or credits) disappears.

`t4g` = ARM (Graviton), about 20% cheaper. The scripts here work on both, and they were tested on ARM (aarch64).

### ⚠️ Your current instance is in Sydney

Your SSH history shows a host in **ap-southeast-2 (Sydney)**. The Neon database (and Render) are in **Frankfurt**. Every SQL query would travel Sydney ↔ Frankfurt (~300 ms), and one API call makes several queries: **seconds per request**. Rule: **put the server next to its database.**

→ Create the real instance in **Europe (Frankfurt) eu-central-1**, which is also closer to Pakistan than Sydney. Then **terminate** the Sydney test instance (and release its Elastic IP if you made one), so it stops spending credits.

---

## 🖥 Step 1: Create the instance (console, click by click)

1. Sign in to the AWS console. Top right, pick the region **Europe (Frankfurt)**.
2. **EC2** → **Instances** → **Launch instances**.
3. **Name:** `spendwise-api`.
4. **AMI (the OS image):** **Ubuntu Server 24.04 LTS**, 64-bit (x86). It's marked "Free tier eligible". (26.04 LTS works too.)
5. **Instance type:** `t3.micro`.
6. **Key pair:** *Create new key pair*: name `spendwise-ec2`, type **ED25519**, format **.pem**. The browser downloads it. **AWS never shows it again.** Move it and lock it down on your Mac:

   ```bash
   mv ~/Downloads/spendwise-ec2.pem ~/.ssh/ && chmod 400 ~/.ssh/spendwise-ec2.pem
   ```

7. **Network settings → Edit:**
   - Auto-assign public IP: **Enable**.
   - Create security group `spendwise-web` with three inbound rules:

     | Type | Port | Source | Why |
     |---|---|---|---|
     | SSH | 22 | **My IP** | only *you* can log in |
     | HTTP | 80 | Anywhere (0.0.0.0/0, ::/0) | Let's Encrypt check + redirect to HTTPS |
     | HTTPS | 443 | Anywhere | the apps |

     **Never open port 8000.** The API listens only on `127.0.0.1`, behind Nginx.
8. **Storage:** **20 GiB gp3**. The default 8 GiB fills up quickly with logs, packages and later Docker images.
9. **Advanced details:**
   - **Credit specification: Standard.** T3 defaults to "Unlimited", which bills extra CPU when you burst for long. With Standard, the CPU just slows down instead.
   - **Metadata version: V2 only (token required)**, the secure instance-metadata mode (usually already the default).
10. **Launch instance.**
11. **Fixed IP:** EC2 → **Elastic IPs** → *Allocate Elastic IP address* → *Associate* it with `spendwise-api`. A normal public IP changes on every stop/start, and your HTTPS name depends on it. (An Elastic IP costs the same as any public IPv4 while attached. **Release it** if you delete the instance.)
12. **SSH shortcut:** add this to `~/.ssh/config` on your Mac (with your Elastic IP):

    ```
    Host spendwise-ec2
        HostName 3.120.45.6
        User ubuntu
        IdentityFile ~/.ssh/spendwise-ec2.pem
    ```

    Then:

    ```bash
    ssh spendwise-ec2
    ```

---

## 🧭 All the ways to deploy code to EC2

| # | Way | How it works | Extra RAM on the server | You learn | Effort |
|---|---|---|---|---|---|
| 1 | **By hand over SSH** | `ssh` in, `git pull`, install packages, migrate, restart | none | the raw steps | low, but error-prone |
| 2 | **Scripts over SSH** ✅ *this phase* | the same steps in `setup_server.sh` (once) + `deploy.sh` (every deploy), started with one command from your Mac | none | Linux servers: systemd, Nginx, users, permissions, logs, TLS | low |
| 3 | **CI/CD: push to deploy** | GitHub Actions runs the tests, then runs `deploy.sh` on the server (over SSH or AWS Systems Manager) | none | pipelines, secrets in CI | medium |
| 4 | **Docker, built on the server** | `git pull && docker compose up -d --build` | Docker engine ≈ 170 MB, plus a big spike while building | containers on a real host | medium |
| 5 | **Docker, built in CI, pulled from a registry** | GitHub Actions builds the image → pushes to GHCR or Amazon ECR → the server only does `docker pull` + restart | Docker engine ≈ 170 MB | registries, image tags, rollbacks | medium |
| 6 | **AWS CodeDeploy** | an AWS agent on the instance runs hooks from `appspec.yml` (stop / install / start / validate) | agent ≈ 50–100 MB | the AWS-native pipeline (IAM roles, S3) | high |
| 7 | **Elastic Beanstalk** | a PaaS *on top of* EC2: upload a zip or a Docker image, and AWS sets up Nginx, health checks and scaling | managed for you | AWS's "Render" | medium; hides the internals |
| 8 | Not plain EC2 | ECS/Fargate (containers without servers), Lightsail (simple fixed-price VPS), Lambda (serverless) | — | other models | — |

### 1 GB of RAM: does Docker "cause problems"?

Measured on the simulated server (Ubuntu 24.04, the real scripts):

| Process | Memory |
|---|---|
| Ubuntu itself (systemd, sshd, SSM agent, ...) | ~200–250 MB |
| Nginx | ~5–10 MB |
| **SpendWise API** (1 process, idle) | **131 MB** |
| **SpendWise worker** | **96 MB** |
| **Native total** | **≈ 450–500 MB → about half the RAM free** |
| + Docker engine (dockerd 109 MB + containerd 60 MB) | + ~170 MB (+ ~10 MB per container) |

So the truth about Docker on 1 GB:
- **Running** containers is fine. Python in a container uses the same memory as Python outside it, and the engine adds ~170 MB.
- **Building** images on the 1 GB box is the real problem: `pip install` plus the build layers spike memory, and the kernel's OOM killer may kill the build (or your running API). That's why option 5 (build in CI, only pull on the server) is the right Docker setup for small instances.
- **Image size (407 MB) is disk, not RAM.** Old images pile up on disk, so a 20 GB disk and `docker image prune` matter more than RAM.
- **PostgreSQL on the same box** (instead of Neon) would add another 100–200 MB. It works with swap, but it's a good reason to keep Neon (or use RDS later).
- **Swap (2 GB)** is the safety net on all of these. `setup_server.sh` creates it.

### What to choose (it's a learning project, so try several)

1. **Now: option 2 (scripts + systemd + Nginx).** Every other option is built on these basics: Docker and Beanstalk still run Nginx, systemd, Linux users and TLS underneath.
2. **Next: option 3**: GitHub Actions runs the tests and then `deploy.sh` on every push, so you get Render's auto-deploy back on your own server.
3. **Then: option 5**: the same instance runs the Docker image from GHCR with Compose (API + worker containers). Compare memory, deploy speed and rollbacks with option 2.
4. **Optional tour:** CodeDeploy / Elastic Beanstalk, to know what the AWS-native tools look like (interview value), and RDS instead of Neon.

---

## 🏗 What this phase built

```
 phone ──HTTPS──► Security group (80/443 open, 22 = your IP only)
                     │
                     ▼
              ┌──────────── EC2 t3.micro (Ubuntu) ────────────┐
              │ Nginx :80/:443  (Let's Encrypt certificate)   │
              │    │ proxy_pass                               │
              │    ▼                                          │
              │ spendwise-api.service   127.0.0.1:8000        │──┐
              │   (fastapi run, 1 process, user `spendwise`)  │  │  SQL (TLS)
              │ spendwise-worker.service (hourly recurring)   │──┼──────────► Neon (Frankfurt)
              │ /etc/spendwise/spendwise.env (secrets, 640)   │  │            same DB as Render
              └───────────────────────────────────────────────┘  │
```

| File | Role |
|---|---|
| `deploy/ec2/setup_server.sh` | **Once per server:** updates, git/Nginx/certbot, 2 GB swap, uv + Python 3.15, the `spendwise` user, clone + venv, secrets file, systemd units, Nginx site, first deploy. Safe to run again |
| `deploy/ec2/deploy.sh` | **Every deploy:** `git pull --ff-only` → `uv pip install` → `alembic upgrade head` → restart both services → wait for `/health` (shows the logs and fails if unhealthy) |
| `deploy/ec2/spendwise-api.service` | systemd unit: the API on `127.0.0.1:8000`, restart on crash, start at boot, sandboxed |
| `deploy/ec2/spendwise-worker.service` | systemd unit: `python -m scripts.run_worker` (the hourly job as its own process again) |
| `deploy/ec2/nginx-apis.conf` | The ONE Nginx site shared by every API on the server (`/etc/nginx/sites-available/apis`); certbot adds HTTPS to it |
| `deploy/ec2/nginx-location-spendwise.conf` | SpendWise's path in that site: `/spendwise/` → `127.0.0.1:8000` + forwarded headers (`/etc/nginx/apis.d/spendwise.conf`) |
| `deploy/ec2/spendwise.env.example` | Template for the secrets file on the server |
| `scripts/start_production.sh` | Now also reads `HOST` (EC2: `127.0.0.1`) and `ROOT_PATH` (EC2: `/spendwise`) — still the one start command for Docker, Render and EC2 |

### Verified locally (a systemd Ubuntu 24.04 container standing in for EC2)

- `setup_server.sh` ran from scratch: uv installed **Python 3.15.3** (no compiling), all packages went in, the user, secrets file (`root:spendwise 640`), units and site were created. **Running it again changed nothing.**
- `deploy.sh`: all 8 migrations ran, both services restarted, and `/health` reported the database `ok`.
- Through Nginx: register (time zone `Asia/Calcutta`) → 201, login → dashboard 200.
- The API listens **only on 127.0.0.1:8000**. Nginx is the only thing on port 80. Both apps run as `spendwise`, not root.
- `kill -9` the API → systemd restarted it within seconds. Container "reboot" → nginx, API and worker all came back.
- A new commit + `deploy.sh` → `0f88050 -> df7c330`, healthy.
- Another user can't read the secrets file. The service sandbox blocks writing to the code.
- Two bugs found and fixed during the test: Nginx wasn't started if apt hadn't started it (`systemctl enable --now nginx`), and a test-only git ownership quirk.

---

## 🛠 Step 2: Deploy SpendWise (once)

**0. The code must be on GitHub** (the server clones the public `SpendWise-APi` repository).

**1. Log in:**

```bash
ssh spendwise-ec2
```

**2. Download and run the setup script (about 3–5 minutes):**

```bash
curl -fsSLO https://raw.githubusercontent.com/MuhammadFaheemAkram/SpendWise-APi/main/deploy/ec2/setup_server.sh
```

```bash
sudo bash setup_server.sh
```

It ends by printing your domain, something like `3-120-45-6.sslip.io`. **sslip.io** is a free DNS service: any name with an IP inside it points to that IP, so you get an HTTPS-able name without buying a domain. (With your own domain: point an A record at the Elastic IP and run the script with `sudo DOMAIN=api.yourdomain.com bash setup_server.sh`.)

**3. Fill in the secrets:**

```bash
sudo nano /etc/spendwise/spendwise.env
```

- `DATABASE_URL`: Neon's **direct** URL, the same one Render uses (Render → Environment).
- `JWT_SECRET_KEY`: copy Render's value to keep users logged in on both servers, or generate a new one with the command in the file.

Save with Ctrl+O, Enter, Ctrl+X.

**4. First deploy:**

```bash
sudo bash /opt/spendwise/spendwise-api/deploy/ec2/deploy.sh
```

→ `Healthy: {"status":"ok","database":"ok"}`. Try it from your Mac: `http://3-120-45-6.sslip.io/spendwise/docs`.

**5. HTTPS (Let's Encrypt, free, renews itself):**

```bash
sudo certbot --nginx -d 3-120-45-6.sslip.io
```

Certbot asks for your email and for you to accept Let's Encrypt's terms (answer those yourself). It proves you control the name over port 80, then adds `listen 443 ssl` and an HTTP→HTTPS redirect to the Nginx site. The `certbot.timer` renews the certificate automatically. Android blocks plain HTTP and iOS requires HTTPS (ATS), so this step is **required** for the apps.

**6. Check from your Mac:**

```bash
curl https://3-120-45-6.sslip.io/spendwise/health
```

---

## 🔁 Every deploy after that

Push to GitHub, then:

```bash
ssh spendwise-ec2 'sudo bash /opt/spendwise/spendwise-api/deploy/ec2/deploy.sh'
```

Day-to-day commands on the server:

| Task | Command |
|---|---|
| Status | `sudo systemctl status spendwise-api spendwise-worker` |
| Live API logs | `sudo journalctl -u spendwise-api -f` |
| Only the JSON lines, readable | `sudo journalctl -u spendwise-api -o cat \| grep '^{' \| jq .` |
| Worker logs | `sudo journalctl -u spendwise-worker -n 50` |
| Restart without deploying | `sudo systemctl restart spendwise-api` |
| Memory / swap | `free -h` |
| Disk | `df -h /` |
| Nginx config test + reload | `sudo nginx -t && sudo systemctl reload nginx` |
| OS updates (security updates also install automatically) | `sudo apt update && sudo apt upgrade -y`, then reboot if `/var/run/reboot-required` exists |

---

## 🧩 Several APIs on one server

One instance, one domain, one HTTPS certificate, **one path per API**:

```
https://3-120-45-6.sslip.io/spendwise/...      ──► spendwise-api      127.0.0.1:8000
https://3-120-45-6.sslip.io/movieexplorer/...  ──► movieexplorer-api  127.0.0.1:8001
```

| Piece | Shared or per API | Where |
|---|---|---|
| Nginx site + HTTPS certificate | shared | `/etc/nginx/sites-available/apis` (from `nginx-apis.conf`, in every API's repo; the first setup creates it) |
| The path → port rule | per API | `/etc/nginx/apis.d/<api>.conf` (from `nginx-location-<api>.conf`, replaced on every setup run) |
| System user, code folder, venv, secrets file, systemd unit(s), port | per API | `spendwise` · `/opt/spendwise/...` · `/etc/spendwise/...` · 8000 |
| uv + Python 3.15, swap, Nginx, certbot | shared | installed once, skipped after |

**How the path works.** Nginx strips the prefix (`proxy_pass http://127.0.0.1:8000/;`, the trailing `/` does it), so the API still sees `/health`, `/docs`, `/api/v1/...` and no route changes. The unit sets `ROOT_PATH=/spendwise` (`fastapi run --root-path`), so the URLs the app builds itself include the prefix: Swagger loads `/spendwise/openapi.json`, and redirects go to `/spendwise/...`.

**Why paths and not one subdomain per API?** With sslip.io there's one name per IP, and one certificate covers it. Subdomains (`spendwise.example.com`, `movies.example.com`) need your own domain and a certificate per name (or a wildcard); switch later by giving each API its own `server { }` block.

**Ports:** SpendWise 8000, MovieExplorer 8001, the next API 8002. (On your Mac it's the other way round, see `app/main.py`; that doesn't matter on the server.)

**Memory:** one API process is about 150 MB (see `spendwise-api.service`). Two APIs plus the SpendWise worker should fit in the 1 GB `t3.micro` with the 2 GB swap as a safety net; check `free -h` after adding one, and before adding a third.

### Upgrading this server from the single-API setup

Before, SpendWise answered on `/` through its own site `/etc/nginx/sites-available/spendwise`. Once this change is on `main`:

```bash
ssh spendwise-ec2
curl -fsSLO https://raw.githubusercontent.com/MuhammadFaheemAkram/SpendWise-APi/main/deploy/ec2/setup_server.sh
sudo bash setup_server.sh
```

It updates the code first (so the new unit and Nginx files are used), creates the shared site with the **same domain**, moves the old site to `/etc/nginx/spendwise-single-site.bak`, puts the existing HTTPS certificate back in (`certbot --reinstall`, no new certificate, no questions) and redeploys. Then:

- `https://<domain>/spendwise/health` → `{"status":"ok","database":"ok"}`
- **The apps' base URL changes** from `https://<domain>/` to `https://<domain>/spendwise/` (Android release build, iOS Release config). The old URLs now return 404.

To undo: `sudo rm /etc/nginx/sites-enabled/apis && sudo mv /etc/nginx/spendwise-single-site.bak /etc/nginx/sites-available/spendwise && sudo ln -s /etc/nginx/sites-available/spendwise /etc/nginx/sites-enabled/ && sudo systemctl reload nginx`, then remove the `ROOT_PATH` line from `/etc/systemd/system/spendwise-api.service` and `sudo systemctl daemon-reload && sudo systemctl restart spendwise-api`.

### Adding the next API

MovieExplorer-APi's `deploy/ec2/` is the template: copy `setup_server.sh`, `deploy.sh`, `nginx-apis.conf`, and adapt the location file, unit and secrets template (name, user, port, path). Its setup refuses to run while the old single-API SpendWise site is still enabled, so the order is always: SpendWise upgrade first, then the others.

---

## 🧠 Backend Concepts Demonstrated

### 1. PaaS vs IaaS: who does what

| Job | Render (PaaS) | EC2 (IaaS): now you, with... |
|---|---|---|
| HTTPS certificate | automatic | Nginx + certbot |
| Start, restart on crash, start at boot | automatic | systemd (`Restart=always`, `enable`) |
| Logs | dashboard | journald (`journalctl`) |
| Deploy on push | automatic | `deploy.sh` (CI next phase) |
| Firewall | nothing to do | security group |
| OS security updates | their problem | Ubuntu `unattended-upgrades` + occasional reboots |
| Sleeping when idle | yes (free plan) | **no**: always on, no cold starts |

### 2. Security group = AWS's firewall, outside the server

It's checked **before** traffic reaches the instance. It's stateful (replies to allowed traffic are allowed automatically) and allow-only (there are no "deny" rules: whatever isn't listed is blocked). Opening only 22 (your IP), 80 and 443 means the API port 8000 is unreachable from outside even if it listened on 0.0.0.0. It still listens on 127.0.0.1 as a second wall (**defense in depth**).

### 3. Reverse proxy

Nginx terminates TLS and forwards plain HTTP to `127.0.0.1:8000`, with `X-Forwarded-For` / `X-Forwarded-Proto` so the app knows the real client and scheme. It also hosts **several APIs on one instance**, one path each: see [Several APIs on one server](#-several-apis-on-one-server).

### 4. systemd: the server's process manager

A unit file declares *what* runs (`ExecStart`), *as whom* (`User=`), *with what config* (`EnvironmentFile=`, `Environment=`), *when* (`WantedBy=multi-user.target` = at boot, `After=network-online.target`) and *what happens on failure* (`Restart=always`). It's like Android's foreground Service with `START_STICKY`, except systemd really keeps the promise. `systemctl stop` sends SIGTERM, and our app shuts down gracefully (`TimeoutStopSec=20`).

### 5. Least privilege, three layers

1. **A system user** `spendwise`: no password, no shell, no sudo. A bug in the API can't become root.
2. **Secrets file** `root:spendwise 640`: only root can change it, only the app can read it, and nobody else sees it.
3. **Sandbox** (`ProtectSystem=strict`, `ProtectHome`, `NoNewPrivileges`, `PrivateTmp`): even the app user can't modify the code or the system while running as the service. (Verified: writing to the code folder fails inside the sandbox.)

### 6. Migrations as a deploy step (not at startup)

On Render's free plan the container migrated itself at startup (no pre-deploy step). Here there are **two** processes (API + worker), so exactly **one** place migrates: `deploy.sh`, **before** the restart. The new code never runs against an old schema, and the API and worker never race each other.

### 7. One API process, swap, and the OOM killer

With 1 GB, `WEB_CONCURRENCY=1` (≈130 MB, 40 threads, up to 40 Neon connections) is plenty for a personal-finance app. If RAM runs out, Linux's **OOM killer** picks a process to kill (often the biggest: your API). Swap gives the kernel somewhere to put rarely used memory first. `swappiness=10` means "use it only when really needed".

### 8. Two servers, one database

EC2 and Render now share the Neon database:
- **Data is the same** whichever URL the app uses. With the same `JWT_SECRET_KEY`, tokens are valid on both.
- **Connections:** Render ≤ 40 + EC2 API ≤ 40 + worker (1 thread ≈ 1–2) ≈ 82, under Neon's ~100.
- **The recurring job now runs in two places** (Render's in-API scheduler + the EC2 worker). That's safe *by design*: `FOR UPDATE SKIP LOCKED` + `UNIQUE(rule, occurrence_date)` (Phase 6) mean nothing is ever created twice. This is the scenario that design was built for.

### 9. Instance metadata (IMDSv2)

`setup_server.sh` asks `169.254.169.254` (reachable only from inside the instance) for its public IP: first a `PUT` for a short-lived token, then a `GET` with it. The token step (IMDSv2) blocks a classic attack where a server is tricked into fetching that URL for an attacker (SSRF).

### 10. TLS with Let's Encrypt (HTTP-01)

Certbot asks Let's Encrypt for a certificate. Let's Encrypt asks for a random file at `http://<your-name>/.well-known/acme-challenge/...`, and certbot serves it through Nginx. That proves you control the name, so port 80 must stay open. Certificates last 90 days, and the timer renews them automatically.

---

## 🧯 Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ssh: ... Permission denied (publickey)` | wrong key, user or key permissions | `chmod 400` the .pem; user is `ubuntu` on Ubuntu (`ec2-user` on Amazon Linux) |
| setup: `failed to open file /home/ubuntu/uv.toml: Permission denied` | the script ran uv as `spendwise` inside your private home folder (fixed: the scripts now `cd /` first) | download the latest `setup_server.sh` and run it again; it continues where it stopped |
| `ssh: ... Operation timed out` | security group SSH rule is for an old IP (your home IP changed) | EC2 → Security groups → edit the SSH rule → **My IP** |
| Browser/curl can't connect at all | port 80/443 not open, or the wrong IP | check the security group and the Elastic IP association |
| `502 Bad Gateway` | Nginx is up, the API isn't | `sudo journalctl -u spendwise-api -n 50` (usually a bad `DATABASE_URL` or `JWT_SECRET_KEY`) |
| deploy.sh: `Not possible to fast-forward` | someone edited files on the server | `sudo -u spendwise git -C /opt/spendwise/spendwise-api status`, then discard with `sudo -u spendwise git -C /opt/spendwise/spendwise-api checkout -- .` (never edit code on the server) |
| deploy.sh step 3: `database_url Field required` although the file has it | an older `deploy.sh` loaded the file with bash, and the `&` in Neon's URL (`&channel_binding=require`) made bash set it in a background process only | fixed: migrations now run through `systemd-run` with the same env file as the services. Pull the fix (`git pull` in step 1 of the next deploy) |
| deploy.sh: placeholder values | secrets not filled in | `sudo nano /etc/spendwise/spendwise.env` |
| certbot: `Timeout during connect` / `unauthorized` | port 80 closed, or the name doesn't point at this IP | open 80. The sslip name must contain the **Elastic IP** |
| certbot: `Could not automatically find a matching server block` | the name in `-d` isn't in the site's `server_name` (e.g. `3.25.166.217.sslip.io` with dots vs the site's `3-25-166-217.sslip.io`) | put that name in `server_name` in `/etc/nginx/sites-available/apis`, `sudo nginx -t && sudo systemctl reload nginx`, then `sudo certbot install --cert-name <name> --redirect` (new servers: setup now adds both spellings) |
| certbot: `too many certificates already issued` | Let's Encrypt rate limit on the shared sslip.io name | try `nip.io` instead (same idea), or use your own domain |
| Every request is slow (> 1 s) | server and database in different regions | both in Frankfurt (see "Your current instance is in Sydney") |
| Process killed, `Out of memory` in `dmesg` | RAM exhausted | check swap (`free -h`) and keep `WEB_CONCURRENCY=1`. Don't build Docker images on the box |
| Credits dropping faster than expected | a forgotten instance, an unattached Elastic IP, a big volume or snapshot | Billing → Bills / Free plan credits. Terminate what you don't use |

## 🧹 Cleaning up (when you stop using it)

1. EC2 → Instances → **Terminate** the instance (its volume is deleted with it by default).
2. EC2 → Elastic IPs → **Release** the address (an unattached one is still billed).
3. EC2 → Volumes / Snapshots: delete leftovers.

---

## 🎤 Interview Notes

- **"How would you deploy a Python API to a VM?"** Reverse proxy (Nginx) with TLS → app server (uvicorn) on localhost, managed by systemd, running as an unprivileged user, secrets in an env file with tight permissions, migrations as a deploy step, a health check after the restart, firewall at the cloud level.
- **"Security group vs NACL vs OS firewall?"** A security group is per instance, stateful and allow-only. NACLs are per subnet and stateless, with allow and deny rules. ufw/iptables run inside the OS. Use security groups first.
- **"Why not run uvicorn on port 80 directly?"** Low ports need root, there's no TLS management, and it's worse with slow clients. One app per server also wastes it.
- **"How do you deploy without downtime?"** Two app instances behind the proxy (or a load balancer) with a rolling restart, or blue/green on two ports with Nginx switching over. Containers make both easier.
- **"Docker on a 1 GB instance?"** Running is fine (the engine is about 170 MB). Building isn't. Build in CI, push to a registry, pull on the server.
- **"What's IMDSv2?"** The token-protected instance metadata service. It defends against SSRF stealing instance credentials.

## 📋 Learning Checklist

- [ ] My instance is in Frankfurt, `t3.micro`, Ubuntu, credit spec Standard, 20 GB, with an Elastic IP, and the Sydney test instance is gone.
- [ ] My security group allows only 22 (my IP), 80 and 443.
- [ ] I ran `setup_server.sh` and `deploy.sh`, and `/health` says the database is `ok`.
- [ ] I have HTTPS with certbot and can open `/spendwise/docs` over https.
- [ ] I can read logs with `journalctl` and restart a service with `systemctl`.
- [ ] I can explain why the API listens on 127.0.0.1 and runs as `spendwise`.
- [ ] I set a Budget alert and know where to see my remaining credits.
- [ ] I can list the 7 deployment options and say which fits a 1 GB box and why.

## 🔮 Future Improvements

1. **GitHub Actions auto-deploy (next):** tests → `deploy.sh` on push to `main`. Decide how CI reaches the box: SSH with the key as a GitHub secret (SSH must then be open wider), or **AWS Systems Manager Run Command** (no inbound SSH at all).
2. **Docker on EC2:** build in CI → GHCR/ECR → `docker compose pull && up -d` with the API + worker containers. Compare it with this setup.
3. **Zero-downtime deploys:** two API processes on two ports, with Nginx `upstream` + restarting them one after the other.
4. **More APIs on the same instance:** done with paths (see [Several APIs on one server](#-several-apis-on-one-server)); MovieExplorer is the second one. The async APIs with arq workers also need Redis (≈ 10–30 MB).
5. **RDS (PostgreSQL)** instead of Neon, in the same region, inside the VPC.
6. **Apps → this URL:** the Android release build and iOS Release config point at the HTTPS name (on `feature/api-binding`).
7. **Monitoring:** CloudWatch agent (memory/disk metrics + alarms), plus an uptime check on `/health`.
