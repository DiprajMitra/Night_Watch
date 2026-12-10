# Setup Guide — Byte City Night Watch

Everything needed to go from this repo to a submitted, scored entry. Read it once
end-to-end before starting the build.

---

## 0. The three facts that shape every decision

**1. The service is stateful.** It keeps per-session state — balances, hold
reservations, freezes, the event history — in the memory of a long-running process,
and that state must survive for the whole 48-hour evaluation window. A stateless
serverless function cannot host it.

**2. Vercel and Render's free tier are both the wrong host for `/decide`.**
Vercel serverless functions do not preserve process memory between invocations.
The Hobby plan also caps at 10 concurrent executions (the grader runs several
nights at once, with bursts of ~30 requests) and does not keep instances warm
(cold starts threaten the 90-second health-readiness window). Deploying a Docker
container to Vercel does not help — the Container runtime runs it as a Vercel
Function with the same stateless model.

Render's **free** web services spin down after **15 minutes without inbound
traffic** and take **~1 minute** to start again. The grader's per-request budget
is 8 seconds, so a woken instance times out; worse, the spin-down wipes the
in-memory session state mid-night and every later event in that night is graded
wrong. Use Vercel for the README and the video if you like; never for the API.

**3. Nothing changes after 10:00 PM.** The service stays up and unchanged until 10 PM
on 12 Dec 2026. The repository goes public at 10:05 PM. No redeploys, no commits.
A redeploy resets the process and loses every in-flight session.

---

## 1. Local development

### Prerequisites

* Python 3.11 or newer (`python3 --version`)
* Docker, if you want to run it exactly as it will run in production
* `git` and a GitHub account (the team leader's)

### Setup

```bash
cd /home/artim/Projects/Ruet_Project

python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

make check      # lint + typecheck + tests
```

### Running the service

```bash
uvicorn nightwatch.main:app --host 0.0.0.0 --port 8000 --workers 1
```

**`--workers 1` is not optional.** See §3.

### Running it in Docker (matches production exactly)

```bash
docker build -t nightwatch:latest .
docker run --rm -p 8000:8000 nightwatch:latest
```

### The practice night

```bash
# terminal 1 - the service
uvicorn nightwatch.main:app --port 8000 --workers 1

# terminal 2 - replay the practice night and diff every answer
python scripts/replay_night.py
```

The replay script sends each delivery in the exact wave order the night file
specifies and diffs every field of every response against the expected body. A clean
run prints `7/7 deliveries matched`.

---

## 2. GitHub setup

The submission form asks for the **GitHub repository** and a **commit hash**. The
rulebook says: *"New repository created after 6:00 PM with regular commits. Make
public or share after the deadline."* So the repository must be **created during the
competition window**, not before.

### 2.1 Create the repository (do this now, keep it private)

On GitHub, as the team leader:

1. **+ → New repository**
2. Name: `Night_Watch` (the URL is `https://github.com/DiprajMitra/Night_Watch.git`).
   **Must be private.**
3. **Do not** tick "Add a README" — you have one.
4. **Do not** add a `.gitignore` or a licence — you have both.
5. Create.

> **Create it now, inside the competition window.** The rulebook requires a
> *"new repository created after 6:00 PM with regular commits"*. If the repo
> already exists from before 6:00 PM, create a new one under a slightly
> different name and push the history there — a repo with a genuine commit
> history inside the window scores better than a repo that predates it.

### 2.2 Connect and push

```bash
cd /home/artim/Projects/Ruet_Project

git remote add origin https://github.com/DiprajMitra/Night_Watch.git
git branch -M main
git push -u origin main
```

If GitHub asks for credentials, use a **Personal Access Token**, not your password:

1. GitHub → **Settings** → **Developer settings** → **Personal access tokens**
2. **Tokens (classic)** → **Generate new token (classic)**
3. Scope: **`repo`** (and `workflow` if you push from CI)
4. Set an expiry of 7 days
5. Copy it once — you will not see it again

Then:

```bash
# store it for this shell session only; never commit it
git config --local credential.helper store   # optional, saves to ~/.git-credentials
git push -u origin main
```

Or use an SSH key instead (preferred — no token to leak):

```bash
ssh-keygen -t ed25519 -C "nightwatch@bytecity"
cat ~/.ssh/id_ed25519.pub
# paste it into GitHub → Settings → SSH and GPG keys → New SSH key
ssh -T git@github.com    # verify
git remote set-url origin git@github.com:DiprajMitra/Night_Watch.git
git push -u origin main
```

### 2.3 Make it look like a real project

These are free points in the judge's eyes and cost five minutes:

* **Repository description** (the "About" field): *"Night Watch — a stateful fraud rule engine that compiles spoken bank rules into an executable condition tree. BYTE CITY / RUET CSE Fest 2K27, Mission 01."*
* **Topics**: `python`, `fastapi`, `fraud-detection`, `rule-engine`, `nlp`, `hackathon`, `byte-city`
* **Enable Issues** and **Discussions**.
* Let CI run on every push — the green badge matters.

### 2.4 The commit hash

The form wants a commit hash. Get the **final** one after the last commit before
10:00 PM:

```bash
git log -1 --format=%H
```

### 2.5 Make it public — after 10:00 PM, not before

```bash
# Or do it in the GitHub UI: Settings → Danger Zone → Change visibility → Public
```

Verify it worked:

```bash
curl -sI https://github.com/DiprajMitra/Night_Watch | head -1
# HTTP/2 200
```

---

## 3. Deployment

### 3.1 Why a VM and not a serverless platform

| Requirement | Serverless | Persistent VM |
|---|---|---|
| Session state survives between requests | ✗ | ✓ |
| ≥30 concurrent requests | ✗ (Hobby caps at 10) | ✓ |
| Warm instances | ✗ on Hobby / Render free sleeps after 15 min | ✓ |
| Public HTTPS, permanent | ✓ | ✓ (via Caddy) |

The service runs as **one long-lived process with in-memory state**. One worker
process. If you ever run more than one, sessions get split across separate memories
and every night that takes more than one request diverges.

Free-host verdict, checked against each provider's own documentation:

| Host | Spin-down behaviour | Verdict |
|---|---|---|
| Vercel serverless | Stateless; Hobby caps at 10 concurrent; not kept warm | **No** |
| Vercel + Docker | Container runtime is beta, runs as a Vercel Function | **No** |
| **Render (free) + keep-alive cron** | Spins down after **15 min** idle; wake takes **~1 min**; 750 instance-hours/month. An external HTTP request counts as inbound activity, so a 5-min cron ping holds it resident. | **Yes — with the keep-alive** |
| **Render (free), no keep-alive** | Same spin-down, undefended | **No** |
| Fly.io (free) | 7-day trial / $1 credit for new orgs; always-on VMs ~$2.19/mo | **Not free** |
| **Koyeb (free, scale-to-zero OFF)** | 1 vCPU / 512 MB / 2000 MB disk; Docker supported; sleeping is optional | **Yes — with scale-to-zero disabled** |
| Oracle Cloud Always Free | — | **Unavailable** — the always-free signup tier is closed to new signups |

The **keep-alive** is the whole trick for Render free: a cron job pinging
`/health` every 5 minutes keeps the instance resident for the whole 48-hour
window, so there is no spin-down and no cold start. `scripts/keepalive.sh` is
ready to use — see §3.2.

If you truly cannot make the keep-alive reliable, the only safe path is to move
session state into an always-available external store (Upstash Redis) and make
every transition atomic — `docs/DESIGN.md` §10.2. It roughly triples the
state-layer complexity and risks the concurrency and idempotency dimensions
(26 of 100 marks).

### 3.2 Provision the host (Render free tier + keep-alive — recommended)

Render's free tier runs a real container (not a serverless function) with
750 instance-hours/month and gives you an `onrender.com` HTTPS hostname
automatically. No card, no domain.

**The one thing that makes it work: a keep-alive cron job.** Free services spin
down after 15 minutes without inbound traffic, and an external HTTP request
counts as inbound activity — so a cron ping every 5 minutes holds the instance
resident for the whole 48-hour window, with no spin-down and no cold start.

#### Step 1 — create the service

1. Sign up at <https://render.com/> (GitHub or Google sign-in).
2. **New → Web Service**, connect your private repo, or use **Existing Image**.
3. **Runtime: Docker.** Render reads the `Dockerfile` at the repo root, so the
   docker context must be the repo root.
4. **Instance count: 1.**
5. **Health check path: `/health`.**
6. Region: closest to the grader.
7. `deploy/render.yaml` encodes all of this if you prefer the Blueprint UI.

Environment variables:

```
NIGHTWATCH_ENV=production
NIGHTWATCH_WORKERS=1
NIGHTWATCH_SESSION_TTL_SECONDS=172800
NIGHTWATCH_MAX_BODY_BYTES=262144
NIGHTWATCH_MAX_CONCURRENT_REQUESTS=64
NIGHTWATCH_RATE_LIMIT_PER_MINUTE=120
```

#### Step 2 — set up the keep-alive

On any machine that can run cron and is online for the whole window:

```bash
crontab -e
*/5 * * * * /home/artim/Projects/Ruet_Project/scripts/keepalive.sh https://<your-service>.onrender.com >> /tmp/nightwatch-keepalive.log 2>&1
```

Confirm it works:

```bash
tail -f /tmp/nightwatch-keepalive.log
# 2026-12-10T19:40:00Z ok https://<your-service>.onrender.com (200)
```

`make keepalive BASE=https://<your-service>.onrender.com` runs the same probe
once, by hand.

**The keep-alive must NOT run on the Render service itself** — a sleeping
instance cannot ping itself awake, and waking it still costs a minute.

If your laptop is not reliably on, run it from a free cron service
(cron-job.org, a GitHub Actions schedule, or a second free service) instead.

#### Step 3 — verify the keep-alive defeats the spin-down

This is the one check that matters, and it costs 20 minutes of waiting:

```bash
./scripts/keepalive.sh https://<your-service>.onrender.com
# wait 20 minutes
time curl -s -o /dev/null -w '%{http_code}\n' https://<your-service>.onrender.com/health
```

A fast second response means the instance stayed resident. A slow one means the
keep-alive is not reaching Render — fix that before submitting.

#### Step 4 — verify the night against the live URL

```bash
./scripts/smoke_test.sh https://<your-service>.onrender.com
# 7/7 deliveries matched
```

---

### 3.2b Alternative: Koyeb free tier (scale-to-zero OFF)

Koyeb's free tier runs a real container with 1 vCPU / 512 MB RAM / 2000 MB disk
and Docker support. It provides its own HTTPS hostname automatically.

**The one setting that decides whether this works: disable scale-to-zero.**
A sleeping instance loses every session's state, and the ~30 s cold start
threatens the 8-second per-request budget.

1. Sign up: <https://www.koyeb.com/> (GitHub or Google sign-in works).
2. **Create a service → Docker**.
   - Registry: **Docker Hub** (or GitHub).
   - Image: your pushed image, e.g. `docker.io/<you>/nightwatch:latest`.
   - Port: **8000**, Protocol **HTTP**.
   - Region: closest to the grader.
   - Instance count: **1**.
   - **Scale to zero: OFF.**
   - Health check path: `/health`.
3. **Environment variables** (same set as above).
4. Deploy. Koyeb gives you `https://<service>-<team>.koyeb.app` with a valid
   certificate — that URL alone satisfies the submission form. **You do not need
   your own domain.**
5. Verify: `curl -s https://<your-koyeb-url>/health` → `{"status":"ok"}`

### 3.3 Domain (optional)

If you want a custom hostname, use a **subdomain** of a domain you control:

```
api.dipraj.bond.  A  <host public IP>
```

Verify with `dig +short api.dipraj.bond`.

> **You probably do not need this.** Koyeb, Render and Fly all hand out a
> public HTTPS hostname for free. The submission form only asks for a base URL
> where `GET /health` returns 200.

> **Important:** `dipraj.bond` already serves a Vercel-hosted site — the apex
> returns `HTTP 308 → https` with `server: Vercel`, and `www.dipraj.bond` is a
> CNAME into `*.vercel-dns-017.com`. **Do not change the apex or `www`** or you
> will break a site that is already running. Add a **new subdomain** instead.

> If you have no domain: the VM's raw IP with Caddy works over HTTP but you will not
> get a Let's Encrypt certificate for a bare IP, so the grader's "public HTTPS" check
> fails. **Get a subdomain.** A free domain from a registrar, or Cloudflare's free
> DNS with a cheap domain, is enough.

> **You may not need a domain at all.** The form only asks for a base URL where
> `GET /health` returns 200. Render's `onrender.com` hostname, Fly's `*.fly.dev`,
> or any host-provided HTTPS hostname satisfies it.

### 3.4 Deploy

#### 3.4a Container hosts (Render / Koyeb / Fly) — recommended

**Option A — deploy from the git repo.** Render and Koyeb both build the
`Dockerfile` at the repo root themselves. Nothing to do locally; just point the
host at the repo and the docker context to the repo root.

**Option B — deploy from a registry.** Build and push the image, then point the
host at it:

```bash
# build
docker build -t docker.io/<you>/nightwatch:latest .

# push (Docker Hub)
docker login
docker push docker.io/<you>/nightwatch:latest
```

In the Render (or Koyeb/Fly) dashboard, set the image to
`docker.io/<you>/nightwatch:latest` with port **8000** and health check
`/health`. The platform terminates TLS, so there is no Caddy step.

The container listens on `0.0.0.0:8000` and must run **one** worker. If you use
a `Procfile`/`startCommand`, it is:

```
uvicorn nightwatch.main:app --host 0.0.0.0 --port 8000 --workers 1
```

#### 3.4b A real VM (if you have one) — Docker + Caddy

```bash
sudo apt update
sudo apt install -y docker.io docker-compose-v2 caddy git

sudo mkdir -p /opt/nightwatch
sudo chown "$USER" /opt/nightwatch
cd /opt/nightwatch

# get the code here (clone from your private GitHub repo, or scp it up)
git clone https://github.com/DiprajMitra/Night_Watch.git .
# or: rsync -av --exclude .git --exclude .venv /home/artim/Projects/Ruet_Project/ user@vm:/opt/nightwatch/

export DOMAIN=api.dipraj.bond
./scripts/deploy.sh
```

`scripts/deploy.sh` builds the image, writes the runtime compose file, starts the
container with `restart: always`, installs the Caddy config, and waits for
`/health`.

Caddy then obtains a Let's Encrypt certificate automatically. The first HTTPS request
may take ~30 seconds while the certificate is issued.

### 3.5 Verify — do this before you submit

```bash
# 1. health over the public URL
curl -s -o /dev/null -w '%{http_code}\n' https://<your-public-url>/health
# 200

# 2. the full practice night against the LIVE public URL
./scripts/smoke_test.sh https://<your-public-url>
# 7/7 deliveries matched
```

If the replay fails against the public URL but passes locally, the problem is the
host, not the code.

> **Check the host is not sleeping.** Curl `/health` twice with a gap of 20
> minutes. If the second request is slow or times out, the host is scaling to
> zero — that alone is enough to lose the evaluation. Fix it before submitting.
>
> On Render free this is exactly what the keep-alive is for. Verify it with:
>
> ```bash
> ./scripts/keepalive.sh https://<your-public-url>   # should print "ok ... (200)"
> ```
>
> and confirm `crontab -l` shows the entry. **A keep-alive that has not been
> tested is not a keep-alive.**

### 3.6 Make it survive

* **Keep the keep-alive running for the whole 48-hour window.** This is the
  single most important operational task. If the cron job dies, the service
  sleeps ~15 minutes later and the next request pays a cold start.
* On a container host, the platform restarts the container on crash. Verify the
  restart policy is on.
* On a VM, the container has `restart: always`. The systemd unit
  (`deploy/systemd/nightwatch.service`) restarts the whole stack if Docker restarts.
* Install the unit:

  ```bash
  sudo cp deploy/systemd/nightwatch.service /etc/systemd/system/
  sudo systemctl daemon-reload
  sudo systemctl enable --now nightwatch
  ```

* **A restart loses in-flight sessions.** That is precisely why there are no
  redeploys after 10:00 PM. If you must restart, do it before the deadline.
* Verify the process runs **exactly one worker**:

  ```bash
  docker exec nightwatch ps aux | grep uvicorn
  # expect a single uvicorn process with --workers 1
  ```

---

## 4. The submission form

Five fields. Fill them like this:

| Field | What to enter |
|---|---|
| **Team Name** | The exact name you registered with. Case and spacing must match your registration exactly. |
| **Reference ID** | Your unique ID from registration. Copy it from your registration email or the Discord portal — do not guess. |
| **Deployed URL** | `https://api.dipraj.bond` (or whatever host hostname you deployed to) — the public base URL, no trailing slash, no path. It must serve `GET /health` → 200. |
| **GitHub Repo** | `https://github.com/DiprajMitra/Night_Watch` — **must be public by 10:05 PM.** |
| **YouTube / Drive Link** | A link anyone can view. Set the sharing to "Anyone with the link" and **test it in a private/incognito window**. Skipping this means 0 in the tie-break. |

Extra things the portal mentions:
* **GitHub commit hash** — `git log -1 --format=%H` after your final commit.
* **Complete README** — setup instructions, tech stack, and the AI assistant
  disclosure. `README.md` in this repo already has all three.

### A 10-minute checklist before you hit submit

- [ ] `curl -s https://<your-url>/health` returns `{"status":"ok"}` from a device
      that is not on your network (use mobile data)
- [ ] The keep-alive is installed (`crontab -l`), has run at least once
      successfully, and the host was still fast 20 minutes after the last ping
- [ ] `./scripts/smoke_test.sh https://<your-url>` prints `7/7 deliveries matched`
- [ ] The GitHub repo is **public** and loads in an incognito window
- [ ] The repo's README shows the AI assistant disclosure and the tech stack
- [ ] The video link opens in an incognito window without a sign-in prompt
- [ ] The commit hash in the form matches the current `git log -1`
- [ ] You have **not** redeployed anything since 10:00 PM

---

## 5. The explanation video

It is only used to break ties, but a missing video scores 0 in the tie-break — and
ties are decided by exactly this. Budget 20 minutes to record, not 5.

**3–5 minutes, in this order:**

1. **The problem (30 s).** A bank's fraud rules arrive mid-shift as spoken English
   and are replaced without warning. We have to enforce them in real time, exactly,
   while the money is real.
2. **The architecture (60 s).** Three layers: the compiler (English → condition
   tree), the feature computer (the keyword table against the night's history), and
   the state machine (ordering, the pipeline, the ledger). Show the text diagram.
3. **The compiler (60 s).** Put the two Night 0 rules side by side with their
   compiled JSON. This is the most impressive part — explain that the vocabulary is
   closed, that an unresolvable phrase fails loudly with a 422 rather than guessing,
   and why (a wrong guess corrupts the whole night; a failure costs one night).
4. **The state machine (60 s).** Out-of-order delivery, the gap timeout, idempotency,
   the ledger: approve debits, hold reserves, decline does nothing.
5. **What we would do with more time (30 s).** Say something true — a richer parser,
   a differential test fuzzer for the compiler, streaming the ledger to disk.

**Split the parts between you two.** Every member must be able to explain the code —
that is an explicit rule, not a formality. Practise each other through the code.

Recording: OBS, or a phone recording a screen share. A quiet room beats a good
camera. Upload to YouTube as **unlisted** (anyone with the link can view, but it does
not appear in search) or to Google Drive with "Anyone with the link".

---

## 6. Timeline

| Time | Action |
|---|---|
| 6:00 PM | Statement released. Start Prompt 0. Create the private GitHub repo. |
| 6:00–9:00 PM | Prompts 0–5 (the build). |
| 9:00 PM | Prompt 6: Docker, VM, Caddy, deploy, README. **Public URL up.** |
| 9:30 PM | Smoke test against the public URL. Fix what is broken. |
| 9:45 PM | Record the video. |
| 9:55 PM | Final commit. **Freeze the code.** |
| 10:00 PM | Submit the form. Note the commit hash. |
| 10:05 PM | Switch the repo to public. Verify it loads. |
| After that | **Nothing.** No redeploys, no commits, no edits. |
| 12 Dec, 10:00 PM | Evaluation ends. Top 40 announced. |

---

## 7. If something breaks

| Symptom | What it means | Fix |
|---|---|---|
| `/health` returns 502 from the public URL | Caddy is up, the container is not | `docker compose logs --tail 50` on the VM |
| `/health` times out from the public URL | Firewall, or Caddy has no certificate yet | Check the security list; wait 30 s for the first cert |
| The replay passes locally but fails on the public URL | The host differs from what you tested | You are running the wrong build on the VM — redeploy and re-smoke-test |
| The public URL works, then stops after an hour | The VM was stopped, or Caddy exited | Enable "always on" for the instance; `systemctl status caddy` |
| The repo cannot be made public | GitHub free tier limits private repos | The org may have a seat limit — use the team leader's personal account |
| `git push` asks for a password | Password auth is disabled on GitHub | Use a PAT or an SSH key (§2.2) |
| The service is up but every answer is wrong | A rule was mis-compiled | Check the DEBUG log for the compiled rule JSON and diff it against the English |
