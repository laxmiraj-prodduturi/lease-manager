# Lease Manager

Multi-tenant SaaS app for landlords: manage properties and tenants, then
generate a complete, legally-formatted California residential lease PDF.
Each signed-up owner gets a fully isolated portfolio backed by MongoDB,
with S3 holding signed lease files.

**Stack:** FastAPI + MongoDB (Motor) + S3 + reportlab · React + TypeScript
(Vite) · a Lease Assistant built as a supervisor agent with specialist
agents (Google ADK, OpenAI through LiteLLM).

---

## Quick start

For a new developer on macOS, this is the whole thing:

```bash
git clone https://github.com/laxmiraj-prodduturi/lease-manager.git
cd lease-manager/internal-tools/lease-manager
./setup.sh      # installs MongoDB, builds the venv, writes .env, npm install
./dev.sh        # starts backend :8010 and frontend :5180 together
```

Open **http://127.0.0.1:5180**, click **Sign up**, and you have a working
account. See [First run](#first-run-end-to-end) below for what to do next.

`setup.sh` is idempotent — re-run it any time; it skips whatever is already
done and never overwrites an existing `.env`. `dev.sh` stops both halves on
Ctrl+C, and refuses to start if a port is taken or MongoDB is down rather
than leaving you half-running.

### Prerequisites

| Need | Why | Check |
|---|---|---|
| **Python 3.11+** | Agent deps use `typing` features added in 3.11 | `python3 --version` |
| **Node 18+** | Vite 5 | `node --version` |
| **MongoDB** | System of record | `setup.sh` installs it on macOS |
| Homebrew | Only for `setup.sh`'s MongoDB step on macOS | `brew --version` |

A system `python3` older than 3.11 is common on macOS. `setup.sh` looks for
`python3.13/3.12/3.11` first and stops with instructions rather than
building a venv that fails later.

### You do not need every API key to run this

`setup.sh` generates a real `JWT_SECRET` for you. Everything else is
optional, and the app boots and runs without any of it — verified, not
assumed:

| Key in `backend/.env` | Without it |
|---|---|
| *(nothing)* | Sign up, properties, tenants, leases, Settings, **and full lease-PDF generation all work** |
| `OPENAI_API_KEY` | Everything works except the Lease Assistant (chat) |
| `S3_BUCKET_NAME` + credentials | Everything works except uploading signed leases/documents |
| `GOOGLE_PLACES_API_KEY` / `VITE_GOOGLE_PLACES_API_KEY` | Add Property's address autocomplete falls back to manual street/city/state/ZIP entry |

So you can explore the whole core product — including generating a real
24-page lease PDF — with nothing but MongoDB running.

---

## First run, end to end

1. **Sign up** at http://127.0.0.1:5180 — the first account you create is
   owner #1. There is no seed data and no admin user.
2. **Settings** → fill in **Landlord Identity**. The five fields marked
   `*` are required; leaving any blank makes lease generation return a 422
   rather than print a blank landlord onto a legal document. Everything
   below identity is standing policy (late fees, parking, utilities,
   insurance…) and already has sane defaults.
3. **Add Property** → enter an address. With a Places key you get
   autocomplete; without one, type the parts manually.
4. **Add a tenant and draft their lease.** Tell the assistant the whole goal
   ("Jane Doe moves into 123 Main St Nov 1 for a year at $2,400 — set her up
   and draft her lease"). It works through the steps itself, asks only for
   what's missing, and every change shows an Approve/Reject card first —
   nothing is written until you approve. Without an OpenAI key,
   `POST /api/tenants` and `POST /api/leases/generate` do the same thing.
5. **Generate a lease** directly, if you didn't above.
6. **Review & Finish** on that lease fills in anything beyond what was
   collected, then **Download** streams the finished PDF.

---

## Manual setup

If `setup.sh` doesn't suit you (Linux, an existing Mongo, your own tooling):

```bash
# 1. MongoDB — any 6.x/7.x instance is fine
docker run -d --name lease-mongo -p 27017:27017 -v lease-mongo:/data/db mongo:7
#   or: brew services start mongodb-community
#   or: sudo systemctl start mongod

# 2. Backend
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
#   REQUIRED: set JWT_SECRET to a real value — openssl rand -hex 32
#   An empty JWT_SECRET signs every session cookie with "", making them forgeable.
uvicorn app.main:app --reload --host 127.0.0.1 --port 8010

# 3. Frontend (second terminal)
cd frontend
npm install
cp .env.example .env
npm run dev -- --host 127.0.0.1 --port 5180 --strictPort
```

**There is no database setup step.** MongoDB creates the database and
collections on first write, and the app builds every index at startup via
`db.init_indexes()` in `app/main.py`'s lifespan hook. No migrations exist
or are needed.

### Why the odd ports and `127.0.0.1` everywhere

Node and browsers resolve `localhost` to `::1` (IPv6) first, and any Docker
container publishing the same port binds the IPv6 wildcard `[::]:PORT`. A
container on 8000 will therefore silently answer requests meant for this
app — you get 404s that look like broken auth. Hence uncommon ports
(8010/5180), an explicit `127.0.0.1`, and `strictPort` so Vite fails loudly
instead of quietly moving to another port.

---

## Project layout

```
setup.sh              First-time setup (Mongo, venv, .env, npm)
dev.sh                Runs backend + frontend together
backend/
  app/
    main.py           FastAPI app, CORS, index creation on startup
    config.py         All settings, read from .env (pydantic-settings)
    dependencies.py   get_current_owner_id — the only source of "which owner"
    models.py         Pydantic request/response models
    routers/          auth, properties, tenants, leases, settings, documents, agent
    agents/           The Lease Assistant - see docs/agent-architecture-v2.md
      supervisor.py   The one agent the owner talks to; delegates to specialists
      specialists.py  Portfolio, Tenant, Lease and Signing agents + their prompts
      tools/          Every tool, declared once with its effect + approval rule
      gate.py         Plugin every tool call passes through (approvals, limits, audit)
      approvals.py    Pending actions; Approve runs the stored arguments directly
      runtime.py      Runs, event log, continuation after approval, stale-run sweep
      sessions.py     ADK sessions in MongoDB
    services/
      db.py           MongoDB data layer — every function takes owner_id first
      auth.py         bcrypt hashing + JWT session tokens
      storage.py      S3 uploads/presigned URLs, owner-prefixed keys
      lease_pipeline.py    Maps app data + owner template onto lease field tokens
      lease_pdf.py         Renders the full lease package with reportlab
      lease_validation.py  Pre-sign checks surfaced as warnings
      lease_workflow.py    Review, ready-to-sign gate, SignWell send/sync (shared by routes + agents)
      documents.py    Upload classification/extraction
      places.py       Google Places (New) address lookup
  lease_pipeline/
    field_schema.json    Every lease field: id, question, type, options
    templates/*.tpl.txt  Lease + six addenda, with {{token}} and [[CB:…]] markers
  scripts/            One-off maintenance (address backfill)
frontend/src/
  App.tsx             Auth gate + nav
  pages/              Login, Signup, Properties, AddProperty, Settings, LeaseReview
  components/         ChatWidget (assistant panel), icons
  lib/agentTranscript.ts  Folds the assistant's event stream into the panel's transcript
  lib/schemaForm.tsx  Schema-driven form rendering shared by Settings + Review
  api/client.ts       Typed API client (cookies included on every request)
docs/                 Architecture, field classification, lease guidelines
```

---

## Day-to-day

```bash
./dev.sh                          # both halves, Ctrl+C stops both
cd frontend && npx tsc --noEmit   # typecheck
cd frontend && npm run build      # production build
```

Tests cover the assistant's guarantees (approval gate, owner scoping,
run-once approvals, session storage, run recovery). They need the local
MongoDB and use a throwaway database:

```bash
cd backend && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Owner scoping in `db.py` and `dependencies.py` still has no automated
regression guard beyond those tests — be especially careful there.

---

## Troubleshooting

| Symptom | Cause |
|---|---|
| `Extra inputs are not permitted` on boot | Your `.env` has a key `config.py` no longer defines. Delete the stale line — pydantic-settings rejects unknown keys. |
| Every `/api/*` call 404s from the browser | Something else holds port 8010, likely a Docker container on the IPv6 wildcard. `lsof -nP -iTCP:8010 -sTCP:LISTEN` |
| `dev.sh` exits saying a port is in use | It prints the exact PID holding it. Stop that, or change the ports at the top of `dev.sh` and in `vite.config.ts`. |
| `dev.sh` says MongoDB isn't listening | `brew services start mongodb-community` |
| Lease generation returns **422** | The owner's required Landlord Identity fields aren't filled in. Go to Settings. |
| Everything returns **401** | No session cookie — log in. The cookie is httpOnly and `SameSite=Lax`. |
| Signed-lease upload fails | `S3_BUCKET_NAME`/credentials aren't set in `backend/.env`. |

---

## Architecture

MongoDB is the system of record — six collections (`owners`,
`standard_templates`, `properties`, `tenants`, `leases`,
`insurance_records`), every one scoped by `owner_id` via a compound index,
never a bare unique key on the human-readable slugs (`property_id`,
`tenant_id`, `lease_id`) since those aren't unique across owners. Auth is
email/password with an httpOnly JWT session cookie (`app/routers/auth.py`);
every route resolves the caller via `Depends(get_current_owner_id)`.

```
Browser (React) ──HTTP/JSON──▶ FastAPI ──▶ MongoDB (owners/properties/tenants/leases/templates)
      ▲                              │
      └── httpOnly session cookie ───┘
                                     ├──▶ S3 (signed lease PDFs, owner-prefixed keys)
                                     └──▶ reportlab (renders the lease PDF, in-process)
```

The final lease PDF is never persisted — it's re-rendered on demand from
current property/tenant/lease data plus the owner's `standard_templates`
document and whatever answers were saved on that lease's review form, so
there's no file to keep in sync.

Signed PDFs go to S3 under an `{owner_id}/...` key prefix and the lease
record stores the `s3://` URI. Every operation addressing an existing
object re-checks that prefix against the caller, so a stored reference is
never treated as an authorisation token even though it round-trips through
the client. Any S3-compatible service works — set `S3_ENDPOINT_URL` for
Cloudflare R2, MinIO or Backblaze B2, or leave it empty for AWS. Omit the
key/secret to use boto3's normal credential chain (IAM role,
`~/.aws/credentials`, `AWS_*`) instead of long-lived keys.

The app needs no Google service account and no GCP resources. The only
Google surface left is the optional Places API key and `google-adk` — a
library the chat agent is built on, which calls OpenAI via LiteLLM and no
Google service.

See `docs/agent-architecture-v2.md` for the Lease Assistant's design
(supervisor + specialists, the approval gate, runs and event streaming) and
`docs/agent-implementation-plan.md` for what was built. See `docs/field-classification.md` for how lease
fields split across `field_schema.json`, per-owner standing defaults, and
the sign-ready validation gate.

This app was originally Google Sheets-backed. That migration has run and
both the Sheets layer and its migration script are deleted — recover them
from git history (`git log -- backend/app/services/sheets.py`) if legacy
data ever needs importing.

---

## Lease generation

Final leases render as a single PDF (`app/services/lease_pdf.py`) — the
full-legal-text CA residential lease package (C.A.R. Form RLMM structure
plus six addenda), built directly with `reportlab`: no Word, no
LibreOffice, no system binaries. `backend/lease_pipeline/field_schema.json`
is the full field list; `/leases/{id}/review` is the form over it.

**No landlord identity is hardcoded anywhere.** The entire housing-provider
block — entity name and checkbox, both signature slots and their printed
names, the authorized-signer line, and the signature-block
Address/City/State/ZIP boxes — renders from the logged-in owner's
`standard_templates` document through ordinary `{{token}}`s in
`lease_pipeline/templates/main.tpl.txt`. An owner who fills in only the
five required identity fields still gets a valid lease with the optional
boxes blank.

Three details worth knowing when editing Settings or the templates:

- **Entity ownership.** `landlord_entity_name` (trust/LLC/corporation) is
  the first Landlord Identity field. Setting it ticks the ENTITY HOUSING
  PROVIDER box (C.A.R. paragraph 52A) and prints the entity name; leaving
  it blank leaves that block unticked, which is correct for an
  individually-owned property.
- **Multiple owners.** Settings takes up to three full legal landlord names
  (`landlord_name` plus optional `landlord_name_2`/`_3`), joined as "A",
  "A and B" or "A, B and C" wherever the lease names the Housing Provider.
  Who *signs* is separate (`landlord_trustee_1`/`_2`), since that isn't
  necessarily every owner named.
- **Signer title** defaults to "Trustee" only when an entity name is set;
  an individually-owned property signs under a plain name.

Per-lease overrides live on that lease's Review & Finish page and beat the
template defaults, so a property held differently from the rest of the
portfolio doesn't need a Settings change.

### Co-tenants, and the gate before signing

**One lease names every co-tenant** (`lease.tenant_ids`), because co-tenants
sign a single agreement and are jointly and severally liable for the whole
rent — issuing them separate leases for the same premises would read as
duplicate rent obligations. The rendered form has two signature slots; a
third co-tenant is flagged as needing the Additional Signature Addendum,
which this package doesn't generate yet.

**Every page carries Tenant/Housing Provider initials lines**, one tenant
slot per signer — that's how each party evidences they reviewed all 24
pages, not just the one they signed.

`lease_validation.py` sorts issues into two severities. **Blocking** means
the document is wrong on its face (term ends before it starts, zero rent,
deposit above the legal ceiling, no landlord signer); **warning** means a
human should look but it may be right for this deal (deposit above one
month's rent, which is lawful only for a qualifying small landlord). Both
print in a banner on page 1 of any draft that still has them.

A lease leaves `draft` only via `POST /leases/{id}/ready`, which re-derives
the answers and refuses with a 422 while anything blocking stands.
Downloading a draft no longer promotes it — "final" used to mean nothing
more than "somebody clicked download".

The deposit ceilings encode Civ. Code 1950.5 as amended by AB 12 (in force
since 1 July 2024). They're guard rails, not legal advice — confirm against
current law for your situation, and have an attorney read a generated lease
before the first real signature.

---

## API surface

All routes except `/api/auth/*` require an authenticated session
(`Depends(get_current_owner_id)`) and are scoped to the calling owner.

| Method | Path                        | Purpose                                     |
|--------|-----------------------------|---------------------------------------------|
| POST   | `/api/auth/signup`          | Create an owner account, start a session    |
| POST   | `/api/auth/login`           | Log in, start a session                     |
| POST   | `/api/auth/logout`          | Clear the session                           |
| GET    | `/api/auth/me`              | Current owner's profile (401 if none)       |
| GET    | `/api/properties`           | List properties + current active tenants    |
| POST   | `/api/properties`           | Add a property                              |
| GET    | `/api/tenants?property_id=` | List tenants, optionally filtered           |
| POST   | `/api/tenants`              | Add a tenant to a property                  |
| POST   | `/api/leases/generate`      | Create draft lease row(s) for tenant(s)     |
| GET    | `/api/leases`               | List all leases                             |
| GET    | `/api/leases/{id}/draft`    | Stream a freshly rendered lease `.pdf`      |
| GET    | `/api/leases/{id}/review`   | Field schema + this lease's current answers |
| POST   | `/api/leases/{id}/answers`  | Save the review form's answers for a lease  |
| POST   | `/api/leases/{id}/ready`    | Mark a reviewed lease ready to sign (422 if blocked) |
| POST   | `/api/leases/{id}/signed`   | Upload signed PDF → S3, mark lease signed   |
| GET    | `/api/settings`             | Landlord identity + standing lease policy   |
| POST   | `/api/settings`             | Save landlord identity + standing policy    |
| POST   | `/api/documents/analyze`    | Classify + extract fields from an upload    |
| POST   | `/api/documents/apply`      | Confirm/apply an analyzed document          |
| POST   | `/api/agent/runs`           | Send the assistant a message; returns a run id |
| GET    | `/api/agent/runs/{id}/events` | SSE stream of a run's events (resumable)  |
| GET    | `/api/agent/sessions/{id}/events` | A conversation's full event history   |
| GET    | `/api/agent/actions?status=pending` | Changes waiting for approval        |
| POST   | `/api/agent/actions/{id}/approve` | Run a pending change exactly as shown |
| POST   | `/api/agent/actions/{id}/reject`  | Discard a pending change              |

Interactive docs at http://127.0.0.1:8010/docs while the backend runs.

---

## Not built

No e-signature integration, no payments/maintenance/messaging, no per-owner
team members (one login per owner account), no billing. There is also no
password reset or change flow, no way to edit or delete a property or
tenant once created (create-only), and no UI for the `/api/documents/*`
endpoints.
