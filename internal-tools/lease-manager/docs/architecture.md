# Lease Agent Architecture

> **Historical document.** This describes the original single-owner,
> Sheets-backed design. The app is now multi-tenant, MongoDB-backed
> (`app/services/db.py`) with S3 for documents (`app/services/storage.py`),
> and every reference below to `sheets.py`, `gcs.py`, `lease_doc.py` or
> `USER_ID` is a description of code that no longer exists. The chat agent
> itself has since been replaced as well: the single agent, its `propose_*`
> tools and `POST /api/chat` are gone. See `docs/agent-architecture-v2.md`
> for the supervisor + specialists design that replaced them.

How `lease-manager`'s chat backend wires GPT-4o into a small FastAPI service
through Google's Agent Development Kit (ADK) — and why that arrangement is
tool-calling within one process, not Agent-to-Agent (A2A) communication
between independently hosted agents.

| | |
|---|---|
| **Service** | `internal-tools/lease-manager/backend` |
| **Framework** | FastAPI 0.141 · Python 3.12 |
| **Agent runtime** | google-adk 2.8.0 |
| **Model** | `openai/gpt-4o` via LiteLLM 1.99 |
| **System of record** | Google Sheets (gspread) + GCS — **since replaced by MongoDB + S3** |

Snapshot as of the chat-interface, UI redesign, and guided-intake commits on
`main`. If `app/services/agent.py` changes shape, this doc is the first
thing that goes stale — treat it as a snapshot, not a contract.

## 1. System overview

One request, four hops: browser, API, agent, data.

```
Browser (chat widget) ──message──────────▶ FastAPI  POST /api/chat
       ▲                                       │
       └──reply / pending_action────────────── │
                                                ▼
                                          ADK Agent (InMemoryRunner)
                                                │  ▲
                                    chat completion  tool_call / text
                                                ▼  │
                                             OpenAI gpt-4o (via LiteLLM)

                                          ADK Agent
                                                │  ▲
                                     function call  dict return
                                                ▼  │
                          Tool functions: sheets.py · gcs.py · lease_doc.py
                                  │                          │
                    gspread: read / append rows    upload_from_string()
                                  ▼                          ▼
                         Google Sheets API                Cloud Storage
```

The chat widget is one more client of the same FastAPI app that already
serves `/api/properties`, `/api/tenants`, and `/api/leases`. It talks to a
single new route, `POST /api/chat`, which hands the user's message to an ADK
`Agent` and returns whatever the agent decides to say — plus a couple of
structured extras (a pending confirmation, a download path, an upload
prompt) that the widget renders as real UI instead of parsed prose.

The agent itself never touches Google Sheets or Cloud Storage directly. It
calls the same Python functions in `app/services/sheets.py` and
`app/services/gcs.py` that the REST routers already use — the LLM's "tools"
are just those functions, introspected for their type hints and docstrings.

## 2. How the LLM is wired in

`app/services/agent.py` — one agent, eight tools, one instruction string.

The model isn't called directly — ADK's `LiteLlm` wrapper sits between the
`Agent` and the provider, so swapping `openai/gpt-4o` for a Gemini or
Anthropic model string later is a one-line change, not a rewrite:

```python
AGENT = Agent(
    name="lease_manager_agent",
    model=LiteLlm(model="openai/gpt-4o"),
    instruction="...",  # see below
    tools=[list_properties, list_tenants, list_leases,
           propose_add_tenant, propose_generate_lease,
           add_tenant, generate_lease,
           request_signed_lease_upload],
)
```

Every tool is an ordinary Python function. ADK reads its type hints and
docstring to build the JSON schema OpenAI's function-calling API needs —
there's no separate schema file to keep in sync. A tool that reads data just
returns a `dict`/`list`; a tool that would normally mutate a record instead
hands back structured intent (see §4) that the API layer turns into a UI
element:

| Tool | Calls | Kind |
|---|---|---|
| `list_properties` | `sheets.list_properties()` | read |
| `list_tenants` | `sheets.list_tenants(property_id)` | read |
| `list_leases` | `sheets.list_leases()` | read |
| `propose_add_tenant` | — (returns `pending_action` only) | read |
| `propose_generate_lease` | — (returns `pending_action` only) | read |
| `add_tenant` | `sheets.add_tenant(fields)` | **write** |
| `generate_lease` | `sheets.create_leases(...)` | **write** |
| `request_signed_lease_upload` | `sheets.get_lease(id)` — validates only | read |

### The instruction is a script, not a personality

Early on, the instruction was one paragraph: "be concise, confirm before
writing." In practice the model asked for every field — name, email, phone,
dates, deposit, pet policy — in a single intimidating question. The
instruction now reads more like a call-center script than a personality
prompt: it names the exact order to ask for things in, and tells the model
to skip ahead when the user already volunteered an answer.

```
## Adding a tenant - walk through in this order
1. Property: if not specified, call list_properties and show each as
   'address - vacant/occupied' so they can pick one.
2. Basic details: the tenant's full name, email, and phone.
3. Rent for this tenant - asked here, right after basic details. A real
   field on the tenant record (their current agreed monthly rent).
4. Lease term: lease_start and lease_end.
5. Other terms, as one combined optional group: occupants,
   pet_policy, security_deposit, move_in_charges_note.
Pass the rent from step 3 straight to add_tenant/propose_add_tenant.
Then propose_add_tenant.
```

This script has been through two different designs for where rent lives.
Originally `Property` had a manually-entered "list rent" and `Tenant` had
none at all — the first draft of this script asked for rent while adding a
tenant, then passed it straight to `add_tenant`, which had nowhere to put
it (`Tenant` had no `rent` column), so the fix at the time was one sentence
telling the model not to pass rent to `add_tenant`, just carry it forward
to `generate_lease`. That design was later reversed: rent moved from
`Property` to `Tenant` (a property's rent is now derived — the sum of its
active tenants' rent, 0 if vacant — since asking rent doesn't make sense
until there's a tenant to charge it to), so the instruction now does the
opposite of that original fix: rent goes to `add_tenant` directly. `Lease`
still carries its own `rent` too, defaulted from the tenant's stored value
but still overridable, since a renewal can be at a different rate than the
tenant's prior rent.

## 3. Is this Agent-to-Agent (A2A)?

No — and it's worth being precise about why.

A2A is Google's protocol for *independently hosted* agents to discover each
other's capabilities (an "agent card") and delegate a task over the wire —
think two separate services, possibly owned by different teams or vendors,
negotiating who does what. Nothing here does that. There is exactly one
agent, one process, and its "tools" are Python function calls in the same
Python interpreter that's running the FastAPI app.

What's actually happening is **function calling** (OpenAI's term) — the
model doesn't execute anything itself. It emits a structured request ("call
`propose_add_tenant` with these arguments"), ADK routes that to the matching
Python function in-process, and the function's return value goes back into
the same conversation as a `tool` message. That loop — request → tool_call →
execute locally → tool result → next completion — repeats until the model
produces plain text instead of a tool call. It's the OpenAI round-trip in
the §1 diagram, not a separate service boundary.

> **If this ever became true A2A:** imagine outsourcing e-signature to a
> DocuSign-style vendor agent instead of the current "upload a PDF by hand"
> flow. That vendor would run its own agent, publish an agent card
> describing what it can do, and this agent would delegate the signing task
> to it over HTTP — two independent agents, two deployments, a real network
> boundary with its own auth. Nothing in this codebase needs that yet: one
> landlord, one small tool catalog, one process.

## 4. The propose → confirm loop

How a Confirm button becomes a Google Sheets row, in two chat turns.

`add_tenant` and `generate_lease` are never called directly by the model's
first response to a write request. Instead it calls a same-shaped
`propose_*` tool that writes nothing — it just echoes the intended arguments
back as `pending_action`. The chat router surfaces that as its own field on
the response, separate from the reply text, so the frontend can render real
Confirm/Cancel buttons instead of scanning prose for the word "yes."

```mermaid
sequenceDiagram
    participant B as Browser
    participant F as FastAPI
    participant A as Agent + LLM
    participant S as Sheets

    B->>F: POST /api/chat "Add tenant Jane..."
    F->>A: run_async(message)
    Note over A: ① propose_add_tenant(fields)<br/>no write - returns pending_action
    A->>F: reply + pending_action
    F->>B: 200 OK { pending_action: { fields } }
    Note over B: renders Confirm / Cancel card

    B->>F: POST /api/chat "[Confirm clicked]"
    F->>A: run_async() - same session_id
    Note over A: ② add_tenant(fields)<br/>fields recalled from step ①'s history
    A->>S: append_row(tenant fields)
    S->>A: row written
    A->>F: reply: "tenant added"
    F->>B: 200 OK { reply }
```

Two separate HTTP requests, one ADK session. Nothing is written at step ①;
step ② only happens because the model can still see ①'s arguments in its
own conversation history when the Confirm message arrives.

> **Worth knowing:** the gate here is the model's own judgment plus
> conversation memory — not a server-side pending-action store with an ID
> the Confirm click redeems. It has held up in testing (confirm writes,
> cancel doesn't), but it's a soft guarantee: a model that mis-recalls step
> ①'s arguments, or a user who edits the browser's session id mid-flow,
> isn't caught by anything structural. A hardened version would have
> `propose_*` return an opaque token the server caches server-side, and have
> Confirm redeem that token directly — bypassing the LLM for the actual
> write. That's more machinery than an internal, single-admin tool
> currently needs.

## 5. Sessions & state

One `InMemoryRunner`, keyed by a UUID the browser mints once.

The chat widget calls `crypto.randomUUID()` once when it mounts and reuses
that `session_id` for every message in that browser tab. The backend keeps
a plain `set[str]` of session ids it's already registered with ADK's
`InMemorySessionService`; the first message for a new id triggers
`create_session()`, every later one skips straight to `run_async()`. All
conversation history — including the exact arguments a `propose_*` call
returned — lives in that in-memory session for as long as the process stays
up.

There's no login and no per-user isolation, which matches the rest of the
app: `lease-manager` is built for one landlord with one Google account, not
a multi-tenant SaaS. Restarting the backend (a code change, a deploy, a
crash) drops every open conversation — acceptable for an internal tool used
in short sessions, not something to carry forward if this ever grows a
second user.

## 6. The data layer underneath

No database — the agent's tools inherit the app's existing storage choices
as-is.

Two Google Sheets are the system of record: a hand-maintained `Properties`
sheet, and a `Tenants & Leases` sheet with `Tenants` and `Leases` tabs the
app writes to via `gspread`. Every list/add/get call in `sheets.py`
re-reads the sheet fresh — there's no cache layer to invalidate,
agent-driven or otherwise. Signed lease PDFs go to a Cloud Storage bucket,
addressed by `gs://bucket/{property_id}/{tenant_id}/{filename}`; the sheet
stores that path back on the lease row. Lease drafts are rendered on demand
from the template plus current sheet data via `docxtpl` — nothing about the
agent changes any of this, it's the same storage the REST routes have
always used.

## 7. Known limitations

What this design trades away, on purpose or by not-yet.

- **Confirmation is prompt-enforced, not structurally enforced** — see the
  callout in §4. A model that ignores its instructions could call
  `add_tenant` without a prior `propose_add_tenant`; nothing in the code
  stops it.
- **Sessions never expire.** `_known_sessions` only grows. Fine for a tool
  that gets restarted often in practice; a real leak if it ran unattended
  for months.
- **Single flat agent, on purpose.** Eight tools around one small domain
  don't need ADK's `sub_agents` or a multi-agent hierarchy — that would be
  complexity with no corresponding benefit here.
- **Validation lives once, in `sheets.create_leases()`.** An earlier draft
  duplicated the property/tenant existence checks between the REST route
  and the agent tool; both now call the same function and translate its
  `LookupError` into their own error shape (an HTTP 404 vs. a
  `{"error": ...}` tool result).
- **Python 3.11+ is required**, not by this app's own code but by
  `litellm`'s use of `typing.NotRequired`, which doesn't exist on 3.10. The
  original 3.10 virtualenv had to be rebuilt on 3.12 before the agent would
  import.

## 8. File map

| Path | Role |
|---|---|
| `app/services/agent.py` | The agent definition, its eight tools, and `run_chat()` — the whole of §2–§4 lives here. |
| `app/routers/chat.py` | `POST /api/chat`; the Pydantic shapes for `ChatRequest` / `ChatResponse` / `PendingAction`. |
| `app/services/sheets.py` | Every read/write against the two Google Sheets — shared by the REST routers and the agent's tools. |
| `app/services/gcs.py` | Signed-PDF upload and signed-URL generation against Cloud Storage. |
| `app/config.py` | Pydantic-settings wrapper over `.env`, including `openai_api_key` (bridged into `os.environ` in `agent.py`, since LiteLLM reads the process environment directly, not the settings object). |
| `frontend/src/components/ChatWidget.tsx` | Renders markdown replies, the Confirm/Cancel card, the signed-upload file picker, and auto-scroll. |
