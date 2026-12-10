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
| **A persistent VM** | **Yes.** This is the target. |

## Recommended: Oracle Cloud Always Free + Docker + Caddy

Oracle's Always Free tier gives an Ampere A1 `VM.Standard.A1.Flex` instance with
2 OCPU / 12 GB RAM — more than enough, and it is a real VM that stays up.

Caddy sits in front and obtains a free, automatically-renewed Let's Encrypt
certificate, which is what makes the URL a permanent public HTTPS URL rather than an
expiring tunnel.

### 1. Provision the VM

1. Sign up at <https://www.oracle.com/cloud/free/> (a card is required but nothing is
   charged for Always Free resources).
2. Create an instance: **Ampere**, **VM.Standard.A1.Flex**, 2 OCPU, 12 GB RAM,
   Ubuntu 22.04 or 24.04.
3. Add your SSH public key. Note the public IP.
4. Open the firewall: allow **TCP 22** (SSH) and **TCP 80 + 443** (HTTP/HTTPS for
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
| **Fly.io** | A real VM, not a function. Set `min_machines_running = 1` — a machine that scales to zero loses all session state on wake. Not free for new orgs. |
| **Render** | `deploy/render.yaml` exists, but see below. The free plan sleeps; only the paid plan is resident. |
| **Railway** | Container platform, not serverless. Needs a card on the free tier. |
| **DigitalOcean / Hetzner** | A small paid droplet is the most predictable option — roughly USD 4/month. |
| **Raspberry Pi at home** | Works, but needs a port forward and a stable home IP. Do not use this if the ISP blocks inbound traffic. |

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
