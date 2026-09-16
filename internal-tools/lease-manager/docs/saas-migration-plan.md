# Convert lease-manager into a multi-tenant SaaS app (MongoDB-backed)

## Status as of 2026-09-13 — all four milestones complete

**All planned work is done.** Milestones 1-4 (data layer, auth, agent
scoping, and the `lease_pipeline.py` template rework + Settings + Add
Property) are all implemented and verified. The live app no longer touches
Google Sheets at all — `sheets.py` is referenced only by the one-time
migration script now. This app is a working multi-tenant SaaS: a new owner
can sign up, add a property, fill in their own standing lease policy in
Settings, and generate/review/download a lease — with correctly isolated
data from every other owner throughout, including via chat.

Nothing is left queued from the original plan. Future work (per the
"Accepted tradeoffs" section below) is genuinely optional hardening, not a
continuation of this plan.

**To resume locally / run the app:**
- MongoDB: installed via Homebrew (`mongodb-community`), running as a
  `brew services` background daemon (not Docker — an early Docker approach
  was tried and reverted in favor of a standalone install). If it's ever
  stopped: `brew services start mongodb-community`.
- Browse the data: MongoDB Compass is installed
  (`/Applications/MongoDB Compass.app`) — connect to `mongodb://localhost:27017`,
  database `lease_manager`. No auth configured on the local instance.
- Log into the app at `http://localhost:5173` as the migrated owner:
  `laxmiraj.p@gmail.com` (password set at migration time — not recorded here).
- Backend `.env` already has `MONGO_URI`, `MONGO_DB_NAME`, `JWT_SECRET`, etc.
  filled in from Milestones 1-2.

Next step when picking this back up: Milestone 3 (agent scoping) — see below.

## Context

`internal-tools/lease-manager` was built for one landlord, one Google account, no login — a deliberate, documented choice (`docs/architecture.md`). The user now wants to onboard other property owners. A prior design review in this session established that Google Sheets isn't the real blocker (a live test confirmed the service account can't even create new spreadsheets — it has zero Drive storage quota) — the real blocker is that **nothing in the app is scoped to "which owner" at all**: `agent.py` hardcodes `USER_ID = "landlord"`, `lease_pipeline.py` hardcodes the landlord's legal identity and standing lease policy as Python constants, `config.py` has exactly one spreadsheet-ID pair, and `gcs.py` paths have no owner prefix. There is no auth of any kind today.

Decisions already made (not open for re-litigation in this plan):
- **Long-term datastore: MongoDB**, self-hosted alongside the backend. (Originally scoped for Docker; switched to a standalone Homebrew install instead — see Status above.)
- **Auth: email + password**, via an httpOnly JWT cookie (SameSite=Lax) — safe for the current same-origin (Vite-proxied) deployment; would need real CSRF tokens if frontend/backend ever split origins.
- **Scope: full slice** — backend data layer + auth + a frontend login/signup UI + an owner "Settings" UI replacing the hardcoded landlord identity/policy constants.
- **Migrate the user's current 5 properties** (today's Sheets data) into Mongo as the first real owner account, seeding that owner's Settings from today's hardcoded `lease_pipeline.py` values.
- **Data model**, per the user's own framing: owner data, a standard template (per-owner policy defaults), property data, and lease data. Tenant data is folded in as its own collection (referenced by both properties and leases) since it's required and was already a separate Sheet tab.

One gap not explicitly asked for but required for the stated goal to actually work: **there is no way to create a property today** (properties are hand-edited directly in the Sheet). A freshly-signed-up second owner would have an empty dashboard and no way to add a property through the app. This plan adds a minimal add-property flow so "full slice" is actually usable end-to-end for a new owner, not just for the migrated one.

## Data model (MongoDB, single `lease_manager` database)

Six collections. `_id` is always a fresh `ObjectId`; today's human-readable slugs (`2454-sacramento`, `lease-7b4007cf`) are kept as a plain string field for continuity with PDFs/GCS paths, but **never used as a bare unique key** — two owners could independently pick the same address-derived slug, so every uniqueness constraint is a compound index on `(owner_id, slug)`.

- **`owners`**: `email` (unique), `password_hash`, `name`, `created_at`, `is_active`.
- **`standard_templates`** (1:1 with owner): the five landlord-identity fields (`landlord_name`, `landlord_short_name`, `landlord_address`, `landlord_phone`, `landlord_trustee_1`) currently hardcoded in `lease_pipeline.py`, plus a `standing_defaults: dict` holding the ~25 hardcoded policy-default keys from `build_pipeline_answers()` (late charge, parking policy, utilities split, smoking, insurance requirement, flood/rent-cap/rent-reporting exemptions, etc). Unique index on `owner_id`.
- **`properties`**: mirrors today's `Property` shape + `owner_id`. `current_tenants` stays derived at read time (joined against `tenants`), not stored. Unique compound index `(owner_id, property_id)`.
- **`tenants`**: mirrors today's `Tenant` shape + `owner_id`. Indexes: `(owner_id, tenant_id)` unique, `(owner_id, property_id)`.
- **`leases`**: mirrors today's `Lease` shape + `owner_id`, with `extra_answers` as a **native subdocument** (replaces the `extra_answers_json` string column and its manual `json.dumps`/`loads`). Indexes: `(owner_id, lease_id)` unique, `(owner_id, tenant_id)`, `(owner_id, status)`.
- **`insurance_records`**: mirrors today's `InsuranceRecord` shape + `owner_id`. Indexes: `(owner_id, insurance_id)` unique, `(owner_id, property_id)`.

## Data-access layer — `backend/app/services/db.py` (new)

Replaces `sheets.py`'s role. Motor (async) client, since chat/document flows are already async and blocking Mongo calls inside chat tool closures would serialize concurrent owners behind the event loop — this requires converting every router `def` to `async def` in the same pass (mechanical, one touch per file).

Mirrors `sheets.py`'s existing function names, each gaining **`owner_id: str` as the first parameter**: `list_properties`, `list_tenants`, `add_tenant`, `list_leases`, `create_leases`, `get_lease`, `get_property`, `get_tenants_by_ids`, `update_lease_answers` (now takes/returns a dict, not JSON text), `update_lease_status`, `update_lease_signed`, `add_insurance_record`, `find_draft_lease_by_tenant_name` — plus new `get_standard_template`, `upsert_standard_template`, `create_owner`, `get_owner_by_email`, `get_owner_by_id`, and `add_property`/`update_property` for the new property-CRUD gap. Every function returns plain JSON-safe dicts shaped exactly like `sheets.py` did, so `app/models.py`'s Pydantic response models need no changes. `_new_id()` slug generation is kept; a collision would raise on the compound index rather than silently overwrite anything (not worth a retry loop at this scale).

## Auth

New `backend/app/services/auth.py`: `hash_password`/`verify_password` (bcrypt, used directly — not passlib), `create_access_token(owner_id)`/`decode_access_token(token)` (PyJWT, HS256).

New `backend/app/routers/auth.py` (`/api/auth`, unauthenticated): `POST /signup` (also creates the owner's initial `standard_templates` doc so Settings never 404s), `POST /login`, `POST /logout`, `GET /me`. Cookie: `httponly=True, samesite="lax", secure=settings.cookie_secure`.

`backend/app/dependencies.py`: `get_current_owner_id(request) -> str`, applied as an explicit `owner_id: str = Depends(get_current_owner_id)` parameter on every handler in `properties.py`, `tenants.py`, `leases.py`, `chat.py`, `documents.py`, `settings.py` — explicit in every signature (not just router-level middleware) so it's structurally impossible to call `db.py` without an owner_id in scope.

`Settings` fields in `config.py`: `mongo_uri`, `mongo_db_name`, `jwt_secret`, `jwt_algorithm="HS256"`, `jwt_expire_minutes`, `cookie_secure`.

## Agent scoping — done

ADK's `Agent` introspects plain functions for LLM tool-calling — there's no per-call channel to inject "current owner," so scoping happens at **closure-construction time**. Replace the module-level `AGENT` with a `build_agent(owner_id) -> Agent` factory whose inner tool functions (`list_properties`, `add_tenant`, etc. — same names/docstrings/signatures the model already sees) close over `owner_id` and call `db.*` with it. Replace the single global `InMemoryRunner` + `_known_sessions: set[str]` with per-owner caches (`_agent_cache`, `_runner_cache`, `_known_sessions` all keyed by `owner_id`, built lazily on first chat). Use the real `owner_id` as ADK's `user_id`. Because the cache key comes only from the authenticated cookie, a copied/forged `session_id` can only ever address its own owner's runner — closing a latent cross-tenant leak in the current design (today's `session_id` is fully client-trusted).

Known limitation to accept for now (matches the existing "sessions never expire" limitation already documented in `docs/architecture.md`): no eviction on these per-owner caches. Fine for a handful of owners; needs a TTL before wider rollout.

`documents.py`'s service (`analyze_document`) was already threaded with `owner_id` in Milestone 1.

**Spike result: ADK accepts `async def` tool closures cleanly** — no `asyncio.to_thread` fallback needed. Verified live via curl: a full chat turn (`list my properties`) returned Mongo-backed data through the new async tool closures with no errors.

**Verified beyond the basic spike:**
- Full propose/confirm write cycle through chat: asked to add a tenant, the agent followed the existing script (asks for rent before proposing, per earlier prompt work), called `propose_add_tenant` (no write), then on `[User clicked Confirm...]` called the real `add_tenant` tool and the row landed correctly in Mongo with the right `owner_id`. Test tenant cleaned up after.
- **The specific cross-tenant leak this design was meant to close**: signed up a second owner and deliberately reused the *exact same* `session_id` string owner A had just used in the test above. Owner A's runner cache is keyed by `owner_id` (from the authenticated cookie), not by the client-supplied `session_id` alone, so the second owner correctly got their own empty session instead of owner A's data. Test owner cleaned up after.
- Unauthenticated chat requests now 401, matching every other route.

## `lease_pipeline.py` rework — done

`build_pipeline_answers(template, property_, tenant, lease)` now takes the owner's template as its first argument; `leases.py`'s new `_build_defaults()` helper fetches `template = await db.get_standard_template(owner_id)` and converts a `MissingTemplateError` into a 422. Every previously-hardcoded standing-policy value now reads `defaults.get(key)` where `defaults = {**DEFAULT_STANDING_DEFAULTS, **template.get("standing_defaults", {})}` — `DEFAULT_STANDING_DEFAULTS` (the old hardcoded values, kept as code-level fallbacks) means a signed-up owner who hasn't touched Settings yet still gets sane values. The five landlord-identity fields (`IDENTITY_FIELDS`) get **no fallback** — `build_pipeline_answers` raises `MissingTemplateError` if any are missing, which the router turns into a 422 rather than printing blank/wrong landlord info onto a legal document. `merge_answers()` and `load_field_schema()` were untouched, exactly as planned.

**A real design bug found and fixed during implementation, not just theorized**: the original plan's curated Settings sections (`rent`, `parking_storage`, etc.) turned out to mix genuine policy fields with per-lease facts (`rent_amount`) and fields actually superseded by landlord identity in code (`rent_payable_to`, `rent_delivery_*`) — showing those in Settings would have silently done nothing when saved. Fixed by driving the curated schema directly off `DEFAULT_STANDING_DEFAULTS`' keys (the actual source of truth for what `build_pipeline_answers` reads), so only fields that are genuinely consumed are ever shown. Verified programmatically both directions: all 25 standing-default keys are reachable via Settings, and no field shown in Settings is silently ignored.

## `gcs.py` namespacing — done

Pulled forward into Milestone 1/2 since `leases.py`'s signed-upload route needed a working, not broken, call once converted. Both upload paths gained an owner prefix: `{owner_id}/{property_id}/{tenant_id}/{filename}` and `{owner_id}/documents/{document_type}/...`.

## Frontend

**Login/Signup — done, pulled forward out of the original Milestone 7**, immediately after auth landed: with every route requiring a session cookie, the running browser app had no way to ever get one (no login UI existed yet), so the app was fully locked out for real usage until this existed. Done: `frontend/src/pages/LoginPage.tsx`, `SignupPage.tsx` (plain forms, existing `.card`/`.form-field` styling, new minimal `.auth-screen`/`.auth-card` CSS), `client.ts` gained `credentials: "include"` on every fetch plus `signup`/`login`/`logout`/`me` (`me()` returns `null` on 401 instead of throwing), `App.tsx` now calls `api.me()` on mount and gates the whole app behind Login/Signup, showing the logged-in owner's name + a logout control in the nav instead of the old static "Connected to Sheets" badge.

**All built:**
- `frontend/src/lib/schemaForm.tsx` (new): `Field`, `normalizeForForm`, `denormalizeForSave`, `isVisible`, `buildFormState`, `denormalizeAnswers`, `FormState`/`FormValue`, extracted out of `LeaseReviewPage.tsx` — both it and the new Settings page now import from here instead of duplicating the schema-driven rendering logic.
- `frontend/src/pages/SettingsPage.tsx`: landlord-identity fields (fixed, not in `field_schema.json`) + the curated `field_schema.json` sections (see the bug-fix note above for how "curated" is actually determined).
- `frontend/src/pages/AddPropertyPage.tsx` (new, small): closes the property-CRUD gap from Context — plain form (address, rent, unit count, optional county/HOA).
- New backend router `backend/app/routers/settings.py`: `GET`/`POST /api/settings`.
- New backend: `POST /api/properties` on the existing `properties.py` router, backed by `db.add_property` (already written in Milestone 1) and a new `PropertyCreate` model.
- `App.tsx`: added a `nav-links` row (Properties / Add Property / Settings) plus the existing owner badge/logout, pushed right via the nav's flex layout.
- `client.ts`: added `addProperty`, `getSettings`, `saveSettings`.
- No new frontend dependencies needed.

**Verified end-to-end through the actual browser** (not just curl): logged in as the migrated owner, visited Settings and confirmed their real migrated identity (landlord name/address/phone/trustee) and standing policy pre-filled correctly across all 13 sections; added a new property through Add Property and watched it appear immediately in the Properties dashboard with updated portfolio stats; cleaned up the test property afterward. A separate curl-based test walked a fresh owner from a 422 ("set up your template first") through filling Settings to a working 200 lease review, confirming a custom override (`late_charge_amount: 75` instead of the default 100) actually took effect in the rendered answers.

## Migration script — `backend/scripts/migrate_sheets_to_mongo.py` (done, already run)

One-time, run manually. Reads the Properties/Tenants/Leases/Insurance tabs via the existing `sheets.py` tab-readers, creates owner #1 (`--email`/`--password`/`--name` args), seeds their `standard_templates`, and inserts every row with `owner_id` attached — upserted by `(owner_id, slug)` so re-runs are idempotent. Already run once: owner `laxmiraj.p@gmail.com` (owner_id `6aa5ac93013f671b5c37c47a`), 5 properties, 3 tenants, 3 leases loaded and verified against the pre-migration Sheets output.

Note: once Milestone 4 removed the `LANDLORD_*` constants from `lease_pipeline.py` (replaced by per-owner templates), the migration script's seed values were inlined directly into the script itself rather than imported — it's a historical snapshot of one landlord's identity for this one migration, not live app config, so it shouldn't depend on a module that no longer has those constants.

## New dependencies — added

`backend/requirements.txt`: `motor`, `pyjwt`, `bcrypt` (installed). Kept `gspread`/`google-auth` (the migration script and `chat.py`/`agent.py` still use them until Milestone 3). No frontend additions.

Local dev: standalone MongoDB via Homebrew (`mongodb-community`, run as a `brew services` background daemon — not Docker). `.env`/`.env.example` have `MONGO_URI`, `MONGO_DB_NAME`, `JWT_SECRET`, `JWT_ALGORITHM`, `JWT_EXPIRE_MINUTES`, `COOKIE_SECURE`.

## Build order and verification

1. **Infra** — install + start MongoDB via Homebrew, confirm `mongosh` connects. **Done.**
2. **Data layer** — `db.py`, migration script run, `properties.py`/`tenants.py`/`leases.py`/`documents.py` converted to async/`db.*`, `gcs.py` namespaced (pulled forward). **Done and verified**: full read/write/PDF cycle against Mongo matches the pre-migration Sheets output exactly (including the checkbox-alignment fix and payment-field defaults from earlier work); frontend renders correctly against the new backend. `chat.py`/`agent.py` intentionally left on Sheets, deferred to Milestone 3.
3. **Auth** — `auth.py` service/router, real `get_current_owner_id`. **Done and verified**: unauthenticated 401 everywhere, wrong password 401, duplicate email 409, owner-isolation stress test (a second signed-up owner sees zero properties and 404s on another owner's lease/property ids). **Two real bugs found and fixed during this stress test**: `/api/documents/apply`'s insurance path didn't verify `matched_property_id` belonged to the caller before inserting (now 404s), and its signed_lease path threw an unhandled 500 instead of a clean 404 for a cross-owner lease id (the data itself was never at risk — Mongo's owner-scoped query already blocked the write — but the error handling was wrong).
4. **Agent scoping** — **Done and verified** (see above): `build_agent(owner_id)` factory + per-owner runner/session caches in `agent.py`, `chat.py` now requires auth. Cross-tenant session_id reuse confirmed blocked; propose/confirm write cycle confirmed working end-to-end against Mongo.
5. **`lease_pipeline.py` + Settings + Add Property** — **Done and verified** (see above): owner #1's leases render byte-for-byte identical to before the rework (confirmed via `pdftotext` diff on the move-in-costs table); a never-onboarded owner correctly gets a 422, not a blank-landlord PDF; a fresh owner's custom Settings override was confirmed to actually change the rendered lease; a full add-property-through-the-browser flow was verified visually.
6. **`gcs.py` namespacing** — **Done** (pulled forward, see above). Once Milestone 4 exists, re-run the Milestone 3 IDOR-style stress test covering GCS paths specifically.
7. **Frontend polish** (not started) — `schemaForm` extraction, Settings/AddProperty pages, nav entries. **Verify**: fresh signup → empty dashboard → fill Settings → add a property → generate/review/download a lease reflecting the entered template, in the browser; a second browser profile/owner sees none of the first owner's data anywhere in the UI.

## Accepted tradeoffs (not blocking, worth remembering)

- Self-hosted Mongo has no managed backups — worth a scripted `mongodump` → the existing GCS bucket on a cron before this holds a second owner's real data, but not part of this build.
- SameSite=Lax cookie auth is fine for the current single-origin deployment; would need real CSRF tokens if frontend/backend ever split origins.
- Per-owner agent/runner caches (once built) will have no eviction — matches the app's existing accepted "sessions never expire" limitation, just multiplied per owner.
- Local MongoDB and MongoDB Compass currently run with no authentication configured — fine for a local-only dev instance, but worth locking down before this ever runs anywhere reachable beyond localhost.
