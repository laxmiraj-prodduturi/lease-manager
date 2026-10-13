# Deploying Lease Manager

Production runs on one AWS Lightsail server, sized for one landlord (or a
handful of invited users). About $13-14 a month on AWS, plus OpenAI usage.

## Setup

```
Browser ──HTTPS──▶ Lightsail server "lease-manager-prod" (2 GB, Ubuntu 24.04)
                     docker compose (deploy/docker-compose.yml)
                     ├─ caddy   :80/:443  HTTPS certificate, renewed automatically
                     ├─ app     FastAPI: /api/* and the built frontend (same origin)
                     └─ mongo   MongoDB 7, internal network only, password-protected
                          │
                          ├─▶ S3  lease-manager-prod-664418979724  (IAM user lease-manager-prod)
                          ├─▶ SES                                  (same IAM user)
                          ├─▶ OpenAI
                          └─▶ SignWell, Google Places
```

| | |
|---|---|
| Address | https://propzeniq.com (`DOMAIN` in `deploy/.env`; www redirects to it). DNS is on Cloudflare: `A @` and `A www` to the static IP, DNS only (grey cloud) so Caddy can get its certificate |
| Static IP | `lease-manager-prod-ip` = 100.59.178.174 |
| SSH | `ssh -i ~/.ssh/laxmi-personal ubuntu@100.59.178.174` - port 22 open only to the IP it was set up from; widen in Lightsail > Networking if yours changes |
| Code on the server | `~/lease-manager` (a copy of this folder) |
| Settings | `~/lease-manager/deploy/.env` (template: `deploy/.env.prod.example`) |
| Backups | nightly `mongodump` to `s3://lease-manager-prod-664418979724/backups/mongo/`, kept 30 days (`deploy/backup.sh`, cron 03:30 UTC) |

**One app process.** Assistant runs, the stale-run sweeper and the rate
limiter live in the API process, so the app runs one uvicorn worker.
Scaling out later means moving those to Redis and a queue.

**The prod bucket is separate** from the development bucket
(`lease-manager-664418979724`). The IAM user can reach only the prod bucket
and SES sending. Lightsail servers can't take an IAM role, so the user's
access key lives in `deploy/.env` (mode 600); rotate it from IAM now and then.

## Deploy an update

From your laptop, on an up-to-date `main` (after the PR is merged):

```sh
./deploy/deploy.sh               # checks, runs the tests, deploys, waits for health
./deploy/deploy.sh --check       # the checks and tests only, without deploying
./deploy/deploy.sh --skip-tests  # deploy without running the tests first
```

It refuses to run off `main`, with uncommitted changes, or out of sync with
GitHub, so only merged code ships. It restarts Caddy when the Caddyfile
changed (the file is mounted on its own, so a replaced one isn't picked up
otherwise), and writes the deployed commit to `~/lease-manager/DEPLOYED_COMMIT`
on the server.

Check: `curl https://propzeniq.com/api/health`. Logs:
`docker compose logs -f app` on the server. Server settings are in
`~/lease-manager/deploy/.env` there; after editing it, run
`docker compose up -d` in that folder.

## First-time server setup (already done)

1. Lightsail: instance `lease-manager-prod` (us-east-1a, `small_3_0`),
   static IP attached, ports 80/443 open, 22 limited to one IP.
2. `deploy/server-setup.sh`: Docker, 1 GB swap, unattended security
   updates, the nightly backup cron.
3. `deploy/.env` from `.env.prod.example`, with a fresh `JWT_SECRET` and
   `MONGO_PASSWORD`.
4. `docker compose up -d --build`.

The app refuses to start in production without a strong `JWT_SECRET`,
`COOKIE_SECURE=true` and a real `CORS_ORIGIN` (`app/startup_checks.py`),
and logs warnings for test-mode SignWell, an empty allowlist, no SES sender
or no bucket.

"Forgot password?" emails a one-hour, one-time link through SES, built
from `CORS_ORIGIN`. Without `SES_SENDER_EMAIL` and the AWS key, no email
goes out (the page still says it did, so it never reveals who has an
account). While SES is in the sandbox, each account's email must also be
verified in SES before it can receive the link.

## Restore a backup

```sh
aws s3 cp s3://lease-manager-prod-664418979724/backups/mongo/<file>.archive.gz - \
  | ssh ... 'cd ~/lease-manager/deploy && set -a && . ./.env && docker compose exec -T mongo \
      mongorestore --archive --gzip --drop -u "$MONGO_USER" -p "$MONGO_PASSWORD" --authenticationDatabase admin'
```

Lightsail can also take daily snapshots of the whole server
(Lightsail > lease-manager-prod > Snapshots > Automatic).

## Go-live checklist

- [ ] Revoke the unused Google Cloud key `backend/service-account.json`
      (project `newagent-d20a1`) and delete the file.
- [ ] Restrict the Google Places key: it ships in the frontend bundle, so
      limit it to the production address (HTTP referrer) and Places API.
- [ ] Lawyer review of the lease templates, the Additional Signature
      Addendum and the tenant reminder emails; then `SIGNWELL_TEST_MODE=false`.
- [ ] SES: verify a sender address, set `SES_SENDER_EMAIL`, request
      production access so tenants can receive mail.
- [ ] One full walkthrough on production: sign up -> settings -> property ->
      tenants -> lease -> review -> send for signature (test mode) -> sign ->
      chat upload -> documents -> reminders.
- [ ] Set a monthly usage limit on the OpenAI account; raise the AWS budget
      alert to about $20.
