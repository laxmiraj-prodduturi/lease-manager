# Deploying Lease Manager

How to take the app from `./dev.sh` on a laptop to a hosted MVP. It is sized
for one landlord (or a handful of invited users): one server, one database,
the existing S3 bucket.

## Target setup

```
Browser ──HTTPS──▶ AWS App Runner (one container)
                     ├─ FastAPI: /api/*            (uvicorn, no --reload)
                     └─ FastAPI: built frontend    (frontend/dist, same origin)
                          │
                          ├─▶ MongoDB Atlas        (replica set, daily backups)
                          ├─▶ S3  lease-manager-664418979724   (via instance role)
                          ├─▶ SES                  (via instance role)
                          ├─▶ OpenAI               (assistant + document reading)
                          └─▶ SignWell, Google Places
```

**One origin for both.** The frontend calls `/api/...` relative to its own
address, so the API and the built frontend must be served from the same
domain. Simplest: FastAPI serves `frontend/dist` as static files. (Not built
yet - see "Still to build".)

**One instance.** Assistant runs, the stale-run sweeper and the rate limiter
live in the API process. That is correct for one instance; scaling out
later means moving the rate limiter to Redis and the run worker to a queue.

**Why App Runner.** It builds and runs one container, terminates HTTPS,
scales to a minimum of one instance, and gives the container an IAM role -
so no AWS keys in environment variables. Lightsail containers or a single
EC2 instance with Caddy also work; the steps are the same apart from HTTPS.

## Steps

1. **Database.** Create a MongoDB Atlas cluster (M10 for backups; M0 is
   fine to trial). Allow only App Runner's egress. Decide whether production
   starts empty (recommended - local data includes test records) or from a
   cleaned `mongodump`.
2. **IAM role** for the container, allowing only:
   - `s3:GetObject`, `s3:PutObject`, `s3:DeleteObject` on
     `arn:aws:s3:::lease-manager-664418979724/*`, and `s3:ListBucket` on the bucket;
   - `ses:SendEmail` from the verified sender identity.
3. **SES.** Verify the sender address (`SES_SENDER_EMAIL`), then request
   production access so tenants can receive mail.
4. **Container.** Build from `backend/` with the frontend's `dist/` copied in;
   run `uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers`
   (no `--reload`). Health check: `GET /api/health`.
5. **Environment** (App Runner environment / Secrets Manager):

   | Variable | Production value |
   |---|---|
   | `APP_ENV` | `production` |
   | `JWT_SECRET` | 64 random hex characters (`python -c 'import secrets; print(secrets.token_hex(32))'`) |
   | `COOKIE_SECURE` | `true` |
   | `CORS_ORIGIN` | `https://<your domain>` |
   | `TRUST_PROXY_HEADERS` | `true` (App Runner sets `X-Forwarded-For`) |
   | `SIGNUP_ALLOWLIST` | the emails allowed to create accounts |
   | `MONGO_URI` / `MONGO_DB_NAME` | Atlas connection string / `lease_manager` |
   | `S3_BUCKET_NAME` / `S3_REGION` | `lease-manager-664418979724` / `us-east-1` (no access keys - the role) |
   | `SES_SENDER_EMAIL` / `SES_REGION` | verified sender / `us-east-1` |
   | `OPENAI_API_KEY`, `GOOGLE_PLACES_API_KEY`, `SIGNWELL_API_KEY` | from each service |
   | `SIGNWELL_TEST_MODE` | `false` only once leases are legally reviewed |

   The app refuses to start in production without a strong `JWT_SECRET`,
   `COOKIE_SECURE=true` and a real `CORS_ORIGIN` (`app/startup_checks.py`),
   and logs a warning for test-mode SignWell, an empty allowlist or no SES.
6. **Domain.** Point a custom domain at App Runner; it issues the TLS
   certificate.
7. **Monitoring.** Turn on App Runner logs/alarms (5xx rate, health check),
   an uptime check on `/api/health`, and a usage limit + alert on the
   OpenAI account.

## Go-live checklist

- [ ] Revoke the unused Google Cloud key `backend/service-account.json`
      (project `newagent-d20a1`) and delete the file.
- [ ] Lawyer review of the lease templates, the Additional Signature
      Addendum and the tenant reminder emails.
- [ ] One full walkthrough on the deployed app: sign up (allowlisted) ->
      settings -> property -> tenants -> lease -> review -> send for signature
      (SignWell test mode) -> sign -> chat upload -> documents -> reminders.
- [ ] Run `python -m scripts.backfill_audit_log` against production data if
      it was migrated (gives existing records a starting history).
- [ ] Re-upload the mold booklet if the bucket changes:
      `python -m scripts.upload_lease_attachments`.

## Still to build

- Serve `frontend/dist` from FastAPI (static mount + index.html fallback).
- A `Dockerfile` (backend + built frontend) and an App Runner service
  definition.
