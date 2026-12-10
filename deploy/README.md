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

Add an `A` record for your subdomain (e.g. `nightwatch.yourdomain.com`) pointing at
the instance's public IP. Wait for it to resolve:

```bash
dig +short nightwatch.yourdomain.com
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
curl -s https://nightwatch.yourdomain.com/health
# {"status":"ok"}
./scripts/smoke_test.sh https://nightwatch.yourdomain.com
```

The smoke test replays the whole practice night against the live URL and fails loudly
on any mismatch. **Run it before every submission and before going to bed.**

## Alternatives

| Platform | Notes |
|---|---|
| **Fly.io** | A real VM, not a function. Set `min_machines_running = 1` — a machine that scales to zero loses all session state on wake. |
| **Render / Railway** | Fine, but they are container platforms, not serverless functions. Railway needs a card on the free tier. |
| **DigitalOcean / Hetzner** | A small paid droplet is the most predictable option — roughly USD 4/month. |
| **Raspberry Pi at home** | Works, but needs a port forward and a stable home IP. Do not use this if the ISP blocks inbound traffic. |

## After the 10:00 PM deadline

* **Do not redeploy.** The service must stay up and unchanged until 10 PM on
  12 Dec 2026.
* **Do not commit.** The repository goes public; the deployed service does not change.
* If the process crashes, systemd restarts it — but in-flight sessions are lost.
  That is exactly why there are no redeploys after the deadline.
