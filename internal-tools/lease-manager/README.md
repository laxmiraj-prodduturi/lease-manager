# Lease Manager (Phase 1)

Minimal internal tool to manage tenants and generate lease drafts. Google
Sheets is the system of record; Google Cloud Storage holds signed lease
files. See `lease-manager-product-spec.md` for the full spec this
implements.

## Architecture

```
frontend/   Vite + React + TypeScript SPA: a Properties dashboard page + a
            chat widget for everything else (add tenant, generate lease,
            list leases, upload signed doc)
backend/    FastAPI thin API layer over Sheets + GCS + docx templating,
            plus a Google ADK chat agent (OpenAI via LiteLLM) that calls
            the same service functions as the REST endpoints
```

No database. The backend reads/writes two Google Sheets on every request
(`gspread`) and treats them as the source of truth: a `Properties` sheet
(read-only, maintained by hand) and a `Tenants & Leases` sheet with
`Tenants` and `Leases` tabs. Signed PDFs go to a GCS bucket; the sheet
stores the `gs://` path back.
Lease drafts are never persisted — they're re-rendered on demand from the
current sheet data plus the `.docx` template each time someone downloads
one, so there's nothing to keep in sync.

```
Browser (React) ──HTTP/JSON──▶ FastAPI ──▶ Google Sheets API (Properties/Tenants/Leases tabs)
                                       └──▶ GCS (signed lease PDFs)
                                       └──▶ docxtpl (renders draft .docx from template)
```

## Backend setup

Requires **Python 3.11+** (the chat agent's dependencies use newer `typing`
features that don't exist on 3.10):

```
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in spreadsheet IDs, bucket name, service account path, OpenAI key
```

You'll need a Google service account with:
- Edit access to both spreadsheets (share each with its email — `Properties`
  can be viewer-only since the app never writes to it).
- `Storage Object Admin` (or narrower) on the GCS bucket.

Expected spreadsheets, tabs, and header rows (row 1 = these exact keys):

- `Properties` spreadsheet, `Properties` tab: `property_id, address, unit_count, rent, notes`
- `Tenants & Leases` spreadsheet, `Tenants` tab: `tenant_id, name, email, phone, property_id, lease_start, lease_end, status`
- `Tenants & Leases` spreadsheet, `Leases` tab: `lease_id, tenant_id, property_id, template_used, generated_date, signed_doc_link, status`

Drop a lease template at `backend/templates/lease_template.docx` — see
`backend/templates/README.md` for the placeholder syntax.

Run it:

```
uvicorn app.main:app --reload --port 8000
```

## Frontend setup

```
cd frontend
npm install
npm run dev
```

Dev server runs on `http://localhost:5173` and proxies `/api/*` to the
backend on port 8000 (see `vite.config.ts`).

## API surface

| Method | Path                        | Purpose                                   |
|--------|-----------------------------|--------------------------------------------|
| GET    | `/api/properties`           | List properties + current active tenants   |
| GET    | `/api/tenants?property_id=` | List tenants, optionally filtered          |
| POST   | `/api/tenants`               | Add a tenant to a property                 |
| POST   | `/api/leases/generate`      | Create draft lease row(s) for tenant(s)     |
| GET    | `/api/leases`                | List all leases                             |
| GET    | `/api/leases/{id}/draft`    | Stream a freshly rendered draft `.docx`     |
| POST   | `/api/leases/{id}/signed`   | Upload signed PDF → GCS, mark lease signed  |
| POST   | `/api/chat`                  | One chat turn with the lease-manager agent  |

## Not built (matches spec's non-goals)

No property CRUD, no e-signature integration, no payments/maintenance/
messaging, no multi-user auth — single admin, single Google account.
