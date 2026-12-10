# Render setup — step by step

Everything you need while the code is being written. The Docker build is already
verified (12 steps, 174 MB, no `.venv` leak, container starts uvicorn on
`0.0.0.0:8000` with one worker).

**Budget: 15 minutes.** Do it now, while Opus is cooking.

---

## Before you start

The repo must be **pushed to GitHub** and **private** (the rulebook says keep it
private until 10:00 PM, make it public by 10:05 PM).

```bash
cd /home/artim/Projects/Ruet_Project
git remote -v          # expect: ...github.com/DiprajMitra/Night_Watch.git
git push -u origin main
```

Render can read a private repo if you connect with a GitHub account that has
access — that is the normal path for a private repo, so no need to make it
public.

---

## Step 1 — account and repo access

1. Go to <https://render.com/> → **Get Started**.
2. Sign in with **GitHub**. Authorise Render for your repositories.
3. If the repo is private, Render may ask for a **Personal Access Token**
   instead of the OAuth app. Create one at
   <https://github.com/settings/tokens> → **Generate new token (classic)** →
   scope **`repo`** → copy it once.
   - Alternatively, use the **"I have an existing account" / paste a repo URL**
     path, which asks for a token in the same way.

> **Do not make the repo public to work around this.** A private repo with a PAT
> is fine and keeps you compliant with the 10:00 PM rule.

---

## Step 2 — create the web service

1. **New → Web Service**.
2. **Connect a repository** → pick `DiprajMitra/Night_Watch`.
3. **Settings:**

   | Field | Value |
   |---|---|
   | Name | `nightwatch` (gives you `nightwatch-<something>.onrender.com`) |
   | Region | Closest to the grader — **Singapore** or **Frankfurt** |
   | Branch | `main` |
   | **Runtime / Language** | **Docker** |
   | Root Directory | *(blank — repo root)* |
   | Dockerfile Path | `./Dockerfile` (the default) |
   | Docker Context | `.` (the default — **must be the repo root**) |
   | Instance Type | **Free** |
   | **Instance Count** | **1** |
   | **Health Check Path** | `/health` |

4. **Environment** — add these (tab-separated, or one per line):

   ```
   NIGHTWATCH_ENV=production
   NIGHTWATCH_WORKERS=1
   NIGHTWATCH_SESSION_TTL_SECONDS=172800
   NIGHTWATCH_MAX_BODY_BYTES=262144
   NIGHTWATCH_MAX_CONCURRENT_REQUESTS=64
   NIGHTWATCH_RATE_LIMIT_PER_MINUTE=120
   ```

   > `NIGHTWATCH_WORKERS=1` is **not optional**. Multiple workers split session
   > state across separate memories and every multi-request night diverges.

5. Click **Create Web Service**.

---

## Step 3 — watch the first build

Render builds the Dockerfile in the cloud. Expect **2–5 minutes** for the first
build (pip install of FastAPI/uvicorn/pydantic), faster after that with the
layer cache.

The build log should end with something like:

```
Successfully installed fastapi-0.115 ... uvicorn-0.30 ... nightwatch-0.1.0
```

Then Render starts the container and runs its health check against `/health`.

> **Right now this will fail** — `src/nightwatch/main.py` does not exist until
> Prompt 5. That is fine. The point of doing this now is that the **account, repo
> connection, and service exist**, and the moment Prompt 5 lands and you push,
> Render rebuilds and goes live.
>
> If the log shows `Error loading ASGI app. Could not import module
> "nightwatch.main"` — that is exactly this, and it resolves itself.

---

## Step 4 — get the URL

When the deploy succeeds, Render shows:

```
https://nightwatch-<hash>.onrender.com
```

That is your **Deployed URL** for the submission form. You do **not** need your
own domain.

Test it:

```bash
curl -s https://nightwatch-<hash>.onrender.com/health
# {"status":"ok"}
```

### The port: why the Dockerfile reads `$PORT`

Render injects a `PORT` environment variable and routes public traffic to the
port the process binds. **If the app ignores `PORT`, Render assumes port
10000** — a different port from the one we bind — so the build succeeds but the
service never receives traffic.

The `Dockerfile` therefore starts uvicorn with `--port ${PORT:-8000}` and the
`HEALTHCHECK` reads the same value. That works on Render (`PORT` is injected),
on Docker Compose (falls back to 8000) and locally.

> **If the service builds but `/health` never answers** and the logs show
> uvicorn starting without a port, that is this. Confirm the image was rebuilt
> after the port fix.

### `WEB_CONCURRENCY`

Render sets `WEB_CONCURRENCY=1` automatically on the free tier (one CPU), which
matches our one-worker requirement. It does not affect the Dockerfile's
`--workers 1` — uvicorn's own flag is what governs our process. Do not set
`WEB_CONCURRENCY` to anything higher; multiple workers would split the
per-session state across separate process memories.

---

## Step 5 — set up the keep-alive (CRITICAL)

Render's free service **spins down after 15 minutes without inbound traffic** and
takes **~1 minute** to restart. A spin-down destroys the in-memory session state,
and the cold start exceeds the grader's 8-second per-request budget.

An external HTTP request counts as inbound activity, so a cron ping every 5
minutes holds the service resident for the whole 48-hour window.

On any machine that stays online:

```bash
crontab -e
```

Add (replace the URL with yours):

```cron
*/5 * * * * /home/artim/Projects/Ruet_Project/scripts/keepalive.sh https://nightwatch-<hash>.onrender.com >> /tmp/nightwatch-keepalive.log 2>&1
```

Then:

```bash
tail -f /tmp/nightwatch-keepalive.log
# 2026-12-10T19:40:00Z ok https://nightwatch-<hash>.onrender.com (200)
```

**The keep-alive must NOT run on the Render service itself** — a sleeping
instance cannot ping itself awake.

**The host running the keep-alive must itself never sleep.** A laptop that
suspends stops running cron, the keep-alive stops, and Render spins the
service down — losing every in-flight session. On a laptop, mask the sleep
targets and disable the desktop's idle-suspend:

```bash
# Without sudo (systemd will ask for polkit auth):
systemctl mask sleep.target suspend.target hibernate.target

# Turn off the GNOME/KDE idle suspend:
gsettings set org.gnome.desktop.session idle-delay 0
gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type 'nothing'
```

A systemd user timer is a more robust alternative to cron, because it survives
a suspend and fires immediately on resume (`Persistent=true`):

```bash
mkdir -p ~/.config/systemd/user
# nightwatch-keepalive.service -> ExecStart=<repo>/scripts/keepalive.sh <url>
# nightwatch-keepalive.timer  -> OnUnitActiveSec=5min, Persistent=true
systemctl --user daemon-reload
systemctl --user enable --now nightwatch-keepalive.timer
```

Even better, put the cron on a free external scheduler so it does not matter
what the laptop does: [cron-job.org](https://cron-job.org) (every 5 min), or a
GitHub Actions `schedule` workflow.

### Verify the keep-alive actually works

```bash
./scripts/keepalive.sh https://nightwatch-<hash>.onrender.com
# wait 20 minutes
time curl -s -o /dev/null -w '%{http_code}\n' https://nightwatch-<hash>.onrender.com/health
```

A **fast** second response means the instance stayed resident. A **slow** one
means the keep-alive is not reaching Render — fix that before submitting.

---

## Step 6 — after the code lands

Once Prompt 5+ are done and pushed:

```bash
git push -u origin main
```

Render auto-deploys (autoDeploy is on in `deploy/render.yaml`). Watch the deploy
log, then:

```bash
./scripts/smoke_test.sh https://nightwatch-<hash>.onrender.com
# 7/7 deliveries matched
```

**Run the smoke test against the live URL before submitting.** If it passes
locally but fails on Render, the problem is the host, not the code.

---

## Step 7 — before you submit

- [ ] `curl -s https://<url>/health` → `{"status":"ok"}` from mobile data
      (not your own network)
- [ ] `./scripts/smoke_test.sh https://<url>` → `7/7 deliveries matched`
- [ ] Keep-alive installed, tested, and the second ping after 20 min was fast
- [ ] Instance count is **1**
- [ ] `NIGHTWATCH_WORKERS=1`
- [ ] Repo is **private** now, and becomes public at 10:05 PM
- [ ] Commit hash recorded: `git log -1 --format=%H`

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Error loading ASGI app. Could not import module "nightwatch.main"` | `main.py` does not exist yet (Prompt 5) | Expected. It resolves on the next push. |
| Build fails on `pip install` | `pyproject.toml` lists a dependency that will not install | Read the build log; the failing package is named. |
| Deploy succeeds but `/health` 404s | The route is not registered yet | Prompt 5 defines it. Verify locally first. |
| `/health` times out | The service is asleep (no keep-alive) | Run `scripts/keepalive.sh`; it will take ~60 s to wake. Then fix the cron. |
| Second ping after 20 min is slow | The keep-alive is not reaching Render | Check `crontab -l`, check the log file, check the URL for a typo. |
| `502 Bad Gateway` | The container crashed or is restarting | Render dashboard → Logs tab. |
| Builds fine, but `/health` never answers | The app bound a port Render does not route to | Confirm the image was rebuilt after the `PORT` fix; the Dockerfile must read `${PORT:-8000}`. |
| Build is slow every time | The Docker layer cache is being invalidated | `COPY pyproject.toml` then `pip install` is already ordered correctly for this. |

---

## If Render does not work out

Escalation order:

1. **Koyeb free tier** — <https://www.koyeb.com/>. Docker, own HTTPS hostname.
   **Turn scale-to-zero OFF** — that is the one setting that makes it safe.
2. **Render paid Starter** — $7/mo. Always on, no spin-down, **no cron to
   babysit**. Removes the biggest operational risk in this plan.
3. **A $4 DigitalOcean droplet** — the most predictable option. A one-off $4 is
   far cheaper than a sleeping host zeroing the score.

Do not switch hosts after 10:00 PM — a redeploy loses every in-flight session.
