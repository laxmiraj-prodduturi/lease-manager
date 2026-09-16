# Lease Manager

Multi-tenant SaaS app to manage tenants and generate lease drafts. Each
signed-up owner gets their own isolated portfolio (properties, tenants,
leases) backed by MongoDB; Google Cloud Storage holds signed lease files.
See `lease-manager-product-spec.md` for the original single-owner spec this
was built from, and `docs/saas-migration-plan.md` for the full record of
the SaaS conversion (data model, auth design, and what was verified along
the way).

## Architecture

See `docs/architecture.md` for how the chat agent, LLM tool-calling, and the
propose/confirm write gate work in detail (note: predates the MongoDB/auth
conversion, so treat its Sheets/`USER_ID` references as historical). See
`docs/field-classification.md` for how lease fields are classified across
`field_schema.json`, the per-owner standing-policy defaults, and the
sign-ready validation gate.

```
frontend/   Vite + React + TypeScript SPA: Login/Signup, a Properties
            dashboard, Add Property, Settings (standing lease policy - a
            section rail, search, completion/progress summary, per-field
            "customised vs default" state with one-click revert, and
            unsaved-change tracking), a lease Review & Finish page, and a
            chat widget for everything else (add tenant, generate lease,
            list leases, upload signed doc)
backend/    FastAPI + MongoDB (Motor, async) + GCS + a pure-Python
            (reportlab) lease-PDF renderer, plus a Google ADK chat agent
            (OpenAI via LiteLLM) whose tools are owner-scoped closures over
            the same data-access functions the REST endpoints use
```

MongoDB is the system of record — six collections (`owners`,
`standard_templates`, `properties`, `tenants`, `leases`,
`insurance_records`), every one scoped by `owner_id` via a compound index,
never a bare unique key on the human-readable slugs (`property_id`,
`tenant_id`, `lease_id`) since those aren't unique across owners. Auth is
email/password with an httpOnly JWT session cookie
(`app/routers/auth.py`); every route resolves the caller via
`Depends(get_current_owner_id)`. Signed PDFs go to a GCS bucket under an
`{owner_id}/...` prefix; the lease record stores the `gs://` path back.
The final lease PDF itself is never persisted as a file — it's re-rendered
on demand each time someone downloads it, from the current property/tenant/
lease data plus the owner's `standard_templates` document and whatever
answers were saved from that lease's review form, so there's no PDF file to
keep in sync.

```
Browser (React) ──HTTP/JSON──▶ FastAPI ──▶ MongoDB (owners/properties/tenants/leases/standard_templates)
      ▲                              │
      └── httpOnly session cookie ───┘
                                       └──▶ GCS (signed lease PDFs, owner-prefixed)
                                       └──▶ reportlab (renders the final lease PDF, in-process)
```

A one-time migration script (`backend/scripts/migrate_sheets_to_mongo.py`)
exists for loading data out of the original Sheets-based version into
MongoDB as a new owner account — not part of the app's runtime.

## Running both (quick start)

`./dev.sh` starts the backend and the frontend together and stops both on
Ctrl+C. It refuses to start if either port is already taken (printing what
holds it) or if MongoDB isn't up, rather than leaving you with a
half-running app. One-time setup for each half is below.

```
./dev.sh          # backend :8010, frontend :5180 -> open http://127.0.0.1:5180
```

## Backend setup

Requires **Python 3.11+** (the chat agent's dependencies use newer `typing`
features that don't exist on 3.10). Everything else - including lease-PDF
generation - is a pure `pip` dependency (no Node.js, no LibreOffice, no
other system binaries), so this is safe to deploy anywhere `pip install -r
requirements.txt` runs (e.g. a plain AWS EC2/ECS box):

```
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in MongoDB URI, JWT secret, GCS bucket, service account path, OpenAI key
```

Requires a running MongoDB instance (`MONGO_URI`/`MONGO_DB_NAME` in
`.env`) — for local dev: `brew install mongodb-community && brew services
start mongodb-community`. No schema migrations needed; indexes are created
automatically on startup (`db.init_indexes()` in `app/main.py`'s lifespan
hook).

You'll need a Google service account with `Storage Object Admin` (or
narrower) on the GCS bucket — Sheets access is no longer required for the
running app, only for the one-time migration script if importing legacy
data.

Final leases are generated as a single PDF (`app/services/lease_pdf.py`) -
the real, full-legal-text CA residential lease package (C.A.R. Form RLMM
structure + six addenda), built directly with `reportlab` (no intermediate
Word document). See `backend/lease_pipeline/field_schema.json` for the
full field list behind it; the `/leases/{id}/review` web form lets you
fill in anything beyond what the chat assistant collects - each save
persists to that lease's document in MongoDB - before downloading the
final PDF. Standing policy defaults (late fees, parking policy, insurance
requirements, etc.) and landlord identity are per-owner, editable via the
Settings page / `GET`+`POST /api/settings`.

No landlord identity is hardcoded anywhere in the app - the lease's entire
housing-provider block (entity name and checkbox, both signature slots and
their printed names, the authorized-signer line, and the signature-block
Address/City/State/Zip boxes) renders from the logged-in owner's
`standard_templates` document via ordinary `{{token}}`s in
`lease_pipeline/templates/main.tpl.txt`. An owner who fills in only the
five required identity fields gets a valid lease with the optional boxes
blank; the signer title defaults to "Trustee" only when an entity name is
set, and the signature-block address falls back to the single combined
mailing address when it hasn't been split into parts.

A property held by a trust, LLC, corporation, estate or partnership has an
optional `landlord_entity_name` in Settings - the first field under
Landlord Identity. Filling it in ticks the lease's ENTITY HOUSING PROVIDER
box (C.A.R. paragraph 52A) and prints the entity as the full entity name;
leaving it blank leaves that block unticked and blank, which is correct
for an individually-owned property. It's also exposed on each lease's
Review & Finish form, so a single property held differently from the rest
of the portfolio can override it.

A property can be legally owned by more than one party, so Settings takes
up to three full legal landlord names (`landlord_name`, plus the optional
`landlord_name_2`/`landlord_name_3`). Only the first is required; the ones
that are filled in are joined as "A", "A and B", or "A, B and C" and used
wherever the lease names the Housing Provider - the agreement's opening
party line, the rent-delivery block, and all six addenda. The printed
signature block is a separate field (`landlord_trustee_1` -> `hp1_name`),
since who signs isn't necessarily every owner named.

Run it:

```
uvicorn app.main:app --reload --host 127.0.0.1 --port 8010
```

## Frontend setup

```
cd frontend
npm install
cp .env.example .env   # VITE_GOOGLE_PLACES_API_KEY, for Add Property's address autocomplete
npm run dev
```

Address entry (Add Property) validates against Google's **Places API
(New)** - note "New" specifically; the legacy Places API / Geocoding API
are a different product with different endpoints and won't work with a
key provisioned for this. Needs a browser-usable key with an HTTP-referrer
restriction (`frontend/.env`) and, for the one-time
`backend/scripts/backfill_property_addresses.py`, a server-side key
(`backend/.env`'s `GOOGLE_PLACES_API_KEY`) - see that script's docstring.
If the frontend key is missing or Google's script fails to load, Add
Property still works via plain manual entry of street/city/state/postal
code - autocomplete is a progressive enhancement, not a hard requirement.

Dev server runs on `http://127.0.0.1:5180` and proxies `/api/*` to the
backend on port 8010 (see `vite.config.ts`). Both the host and the ports
are pinned deliberately: Node and browsers resolve `localhost` to `::1`
first, and any Docker container publishing the same port binds the IPv6
wildcard (`[::]:PORT`), so it would silently answer requests meant for
this app instead of erroring. Hence 127.0.0.1 everywhere, uncommon ports,
and `strictPort` so Vite fails instead of quietly moving.

## API surface

All routes below except `/api/auth/*` require an authenticated session
(`Depends(get_current_owner_id)`) and are scoped to the calling owner.

| Method | Path                        | Purpose                                   |
|--------|-----------------------------|--------------------------------------------|
| POST   | `/api/auth/signup`          | Create an owner account, start a session   |
| POST   | `/api/auth/login`           | Log in, start a session                    |
| POST   | `/api/auth/logout`          | Clear the session                          |
| GET    | `/api/auth/me`               | Current owner's profile (401 if none)      |
| GET    | `/api/properties`           | List properties + current active tenants   |
| POST   | `/api/properties`           | Add a property                             |
| GET    | `/api/tenants?property_id=` | List tenants, optionally filtered          |
| POST   | `/api/tenants`               | Add a tenant to a property                 |
| POST   | `/api/leases/generate`      | Create draft lease row(s) for tenant(s)     |
| GET    | `/api/leases`                | List all leases                             |
| GET    | `/api/leases/{id}/draft`    | Stream a freshly rendered final lease `.pdf`|
| GET    | `/api/leases/{id}/review`   | Field schema + this lease's current answers |
| POST   | `/api/leases/{id}/answers`  | Save the review form's answers for a lease  |
| POST   | `/api/leases/{id}/signed`   | Upload signed PDF → GCS, mark lease signed  |
| GET    | `/api/settings`              | Landlord identity + standing lease policy  |
| POST   | `/api/settings`              | Save landlord identity + standing policy   |
| POST   | `/api/documents/analyze`    | Classify + extract fields from an upload   |
| POST   | `/api/documents/apply`      | Confirm/apply an analyzed document          |
| POST   | `/api/chat`                  | One chat turn with the lease-manager agent  |

## Not built

No e-signature integration, no payments/maintenance/messaging, no
per-owner team members (one login per owner account), no billing.
