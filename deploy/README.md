# Deployment

## The constraint that decides everything

Night Watch is a **stateful** service. It keeps per-session state — balances, hold
reservations, freezes, the event history — in the memory of a long-running process,
and that state must survive for the whole 48-hour evaluation window.

**Therefore the service cannot be a stateless serverless function.**

| Option | Verdict |
|---|---|
| Vercel serverless functions | **No.** State is lost between invocations; Hobby caps at 10 concurrent executions; instances are not kept warm. |
| Vercel + Docker container | **No.** The Container runtime is beta and runs as a Vercel Function — same stateless model. |
| Cloudflare Workers / AWS Lambda | **No.** Same reason. |
| **Render (free)** | **No.** Spins down after **15 minutes without inbound traffic**; restart takes **~1 minute**. The spin-down wipes in-memory session state and the cold start blows the 8-second per-request budget. |
| Fly.io (free) | **Not free.** The free allowance is effectively gone for new orgs; an always-on VM is ~USD 2.19/month. |
| Oracle Cloud Always Free | **Unavailable.** The always-free signup tier is closed to new signups. |
| **Koyeb (free, scale-to-zero OFF)** | **Yes.** A real container, not a function. 1 vCPU / 512 MB / 2000 MB disk, Docker supported, own HTTPS hostname. Disable scale-to-zero or it behaves like Render free. |
| **A persistent VM** | **Yes.** This is the target. |

## Recommended: Koyeb free tier (scale-to-zero OFF) + Docker

Koyeb's free tier runs a **real container**, not a serverless function: 1 vCPU /
512 MB RAM / 2000 MB disk, Docker support, and an automatic public HTTPS hostname.
That is enough for this workload.

**The one setting that decides whether it works: scale-to-zero must be OFF.**
A sleeping instance loses every session's state, and its cold start threatens the
8-second per-request budget. This is exactly what disqualifies Render free.

### 1. Create the service

1. Sign up at <https://www.koyeb.com/> (GitHub or Google sign-in).
2. **Create a service → Docker**.
3. Image: `docker.io/<you>/nightwatch:latest` (see below for building it).
4. Port **8000**, protocol **HTTP**.
5. Instance count: **1**.
6. **Scale to zero: OFF.**
7. Health check path: `/health`.

### 2. Build and push the image

```bash
docker build -t docker.io/<you>/nightwatch:latest .
docker login
docker push docker.io/<you>/nightwatch:latest
```

### 3. Environment

```
NIGHTWATCH_ENV=production
NIGHTWATCH_WORKERS=1
NIGHTWATCH_SESSION_TTL_SECONDS=172800
NIGHTWATCH_MAX_BODY_BYTES=262144
NIGHTWATCH_MAX_CONCURRENT_REQUESTS=64
NIGHTWATCH_RATE_LIMIT_PER_MINUTE=120
```

### 4. Verify

```bash
curl -s https://<your-koyeb-hostname>/health
# {"status":"ok"}
./scripts/smoke_test.sh https://<your-koyeb-hostname>
```

The smoke test replays the whole practice night against the live URL and fails loudly
on any mismatch. **Run it before every submission and before going to bed.**

Then confirm the host does not sleep: curl `/health`, wait 20 minutes, curl again.
A slow second response means scale-to-zero is still on.

## Alternative: a persistent VM + Docker + Caddy

If you have access to a real VM (a free account elsewhere, a small paid droplet,
or a Raspberry Pi at home), Caddy in front obtains a free, automatically-renewed
Let's Encrypt certificate, which is what makes the URL a permanent public HTTPS URL
rather than an expiring tunnel.

### 1. Provision the VM

1. Create a Linux VM (Ubuntu 22.04 or 24.04) with Docker installed.
2. Add your SSH public key. Note the public IP.
3. Open the firewall: allow **TCP 22** (SSH) and **TCP 80 + 443** (HTTP/HTTPS for
   Caddy). Nothing else needs to be open.

### 2. Point a domain at the VM

Add an `A` record for your subdomain (e.g. `api.dipraj.bond`) pointing at
the instance's public IP. Wait for it to resolve:

```bash
dig +short api.dipraj.bond
```

### 3. Deploy

On the VM:

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
sudo mkdir -p /opt/nightwatch && cd /opt/nightwatch
# copy the repo here (git clone, or scp the working tree)
./scripts/deploy.sh
```

`scripts/deploy.sh` builds the image, starts the container, installs the systemd
unit and the Caddy config, and waits for `/health`.

### 4. Verify

```bash
curl -s https://api.dipraj.bond/health
# {"status":"ok"}
./scripts/smoke_test.sh https://api.dipraj.bond
```

The smoke test replays the whole practice night against the live URL and fails loudly
on any mismatch. **Run it before every submission and before going to bed.**

## Alternatives

| Platform | Notes |
|---|---|
| **Koyeb (free)** | The recommended free target. 1 vCPU / 512 MB / 2000 MB disk, Docker, own HTTPS hostname. **Turn scale-to-zero off.** |
| **Fly.io** | A real VM, not a function. Set `min_machines_running = 1` — a machine that scales to zero loses all session state on wake. Not free for new orgs. |
| **Render (paid Starter)** | `deploy/render.yaml` exists for this case — set `plan: starter`. Always on, no spin-down. $7/mo. |
| **Railway** | Container platform, not serverless. Needs a card on the free tier. |
| **DigitalOcean / Hetzner** | A small paid droplet is the most predictable option — roughly USD 4/month. |
| **Raspberry Pi at home** | Genuinely free and genuinely always-on. Needs a port forward and a stable home IP. Do not use this if the ISP blocks inbound traffic. |

> If you cannot get free access to a persistent host at all, a one-off **$4
> DigitalOcean droplet** is far cheaper than the risk of a sleeping host zeroing
> your score. Budget that as a legitimate cost of the entry.

### Why Render's free tier does not work here

Verified against Render's own documentation:

* Free web services **spin down after 15 minutes without inbound traffic**, and
  restarting takes **~1 minute**. The grader's per-request budget is 8 seconds,
  so a woken instance times out and every check on that event fails.
* The filesystem is ephemeral, and the service is scaled to zero — but the
  fatal issue is that **all session state lives in process memory**. A spin-down
  destroys it mid-night.
* There is no free way to keep a service resident; the paid Starter plan is
  USD 7/month.

If Render is your only option, the safe path is to move session state into an
always-available external store (Upstash Redis) and make every transition
atomic — see `docs/DESIGN.md` §10.2. That roughly triples the complexity of the
state layer and puts the concurrency and idempotency dimensions (26 of 100
marks) at risk, so it is a poor trade for a four-hour build.

## About the `dipraj.bond` domain

The apex `dipraj.bond` already serves a Vercel-hosted site (it returns
`HTTP 308 → https` with `server: Vercel`), and `www.dipraj.bond` is a CNAME into
`*.vercel-dns-017.com`. **Do not touch the apex or `www`** — you would break a
site that is already running.

If you want a custom hostname on the API, add a **subdomain**:

```
api.dipraj.bond.  A  <VM_PUBLIC_IP>
```

and point Caddy at `api.dipraj.bond`. That leaves the existing site untouched.

**You do not need the domain at all.** If you end up on a host that gives you its
own public hostname (Render's `onrender.com` URL, Fly's `*.fly.dev`, or a VM with
a working Let's Encrypt hostname), that URL is sufficient for submission — the
form only asks for a base URL where `GET /health` returns 200.

## After the 10:00 PM deadline

* **Do not redeploy.** The service must stay up and unchanged until 10 PM on
  12 Dec 2026.
* **Do not commit.** The repository goes public; the deployed service does not change.
* If the process crashes, systemd restarts it — but in-flight sessions are lost.
  That is exactly why there are no redeploys after the deadline.
