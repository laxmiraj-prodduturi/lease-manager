# Agent Architecture v2 — one assistant in the UI, specialist agents behind it

> **Status: implemented (2026-10-01)**, phases 1–4 except the Documents
> specialist. See `docs/agent-implementation-plan.md` for what was built and
> the framework choices made along the way (e.g. the gate is an ADK plugin,
> and specialists are `AgentTool`s). Section 1 reviews the design this
> replaced.

## Goals

1. **One autonomous assistant in the UI.** The owner talks to a single "Lease
   Assistant". It can take a multi-step goal, such as *"onboard Jane at the
   Fresno house from Nov 1 at $2,400 and send her the lease"*, and work through
   it on its own. It stops only when it needs information or approval.
2. **Specialist agents behind it, each with its own tools.** Each agent owns one
   domain: its own prompt, its own tool set and its own model choice. It can be
   tested alone and, later, deployed alone.
3. **Scales past one process.** No conversation state lives only in memory, so
   any API replica can serve any request, and long runs survive restarts and
   dropped connections.

---

## 1. Review of the current design

What it gets right, and worth keeping:
- Owner scoping happens on the server, so the model never sees or chooses an
  `owner_id`.
- Writes go through a propose → confirm flow that shows the user a card.
- Tools return structured data that the widget renders as real UI (download
  button, upload picker), not links parsed out of prose.
- Address lookup is done by a tool, never guessed by the model.

What blocks the goals:

| # | Problem | Where | Why it matters |
|---|---|---|---|
| 1 | **The confirmation gate is only a prompt instruction.** `add_tenant`, `update_tenant`, `add_property` and `generate_lease` sit in the same tool list as their `propose_*` twins. The model is *asked* not to call them directly, but nothing stops it. The "confirmation" is also a plain text message (`[User clicked Confirm…]`) that a user could type, and on confirm the model re-sends the arguments from memory, so they can drift from what the card showed. | `agent.py:59-68`, `agent.py:577-592`, `ChatWidget.tsx:147` | An autonomous agent makes many more tool calls per turn. A gate that holds only "most of the time" is not a gate. |
| 2 | **One monolithic agent.** It has 14 tools and a 150-line prompt holding every flow. SignWell sending, lease review/answers, signature refresh and document analysis exist as API routes but aren't in chat. Adding them makes the prompt and tool list worse for every request. | `agent.py:38-151` | Tool-selection accuracy drops as the tool count grows. Every change to one flow risks the others, and no flow can be tested on its own. |
| 3 | **All state lives in process memory.** `InMemoryRunner` per owner, `_known_sessions` sets, no eviction. | `agent.py:604-612` | A restart drops every conversation, memory grows without limit, and you can't run more than one uvicorn worker or replica (a request that lands on another process loses the session). |
| 4 | **One agent instance per owner, built from closures.** Each owner gets their own agent and runner because the code assumes there's no per-call way to pass the owner (`saas-migration-plan.md:76`). ADK actually does provide one: a tool that declares a `tool_context: ToolContext` parameter receives the session, and with it `user_id` and state. | `agent.py:154-160` | N owners mean N copies of the agent graph. With specialists it would be N × agents. |
| 5 | **Blocking request/response.** `POST /api/chat` waits for the whole turn and the UI shows typing dots. | `chat.py:29`, `ChatWidget.tsx:84` | An autonomous multi-step run can take 30–90 s. The user sees nothing, proxies may time out, and one dropped connection loses the result. |
| 6 | **UI side effects are found by scanning tool results for magic keys.** `run_chat` looks for `draft_download_path`, `awaiting_upload_lease_id` or `pending_action` in any tool response, and the last one wins. | `agent.py:641-648` | Two drafts in one run means one button. Any tool that happens to return one of those keys triggers UI by accident. |
| 7 | **The same schema is written twice.** Every `propose_*` tool copies its real tool's signature and docstring (about 200 lines), and `""` / `-1` mean "not supplied", so a field can never be cleared. | `agent.py:353-534` | The copies drift apart: `propose_generate_lease`'s `rent` docstring already differs from `generate_lease`'s. |
| 8 | **No limits and no tracing.** There's no cap on steps, tool calls or tokens per turn, no idempotency on writes, and no record of what the agent did. | — | Autonomy without limits or an audit trail is risky with real tenant records and legal documents. |

---

## 2. Proposed design

```
 Browser ── Lease Assistant panel (one chat + activity timeline + approval cards)
    │  POST /api/agent/runs              (start a run, returns run_id)
    │  GET  /api/agent/runs/{id}/events  (SSE stream, resumable via Last-Event-ID)
    │  POST /api/agent/actions/{id}/approve | /reject
    ▼
 FastAPI (stateless, N replicas)
    │  writes run + events to Mongo; executes the run in a worker
    ▼
 Run worker ──────────────────────────────────────────────────────────────┐
    │                                                                      │
    ▼                                                                      │
 Supervisor ("Lease Assistant")   plans, delegates, talks to the user      │
    │  tools = the specialists, each wrapped as an AgentTool              │
    ├──► Portfolio agent   list_properties, lookup_address, add_property  │
    ├──► Tenant agent      list_tenants, add_tenant, update_tenant        │
    ├──► Lease agent       list_leases, generate_lease, get/save_answers, │
    │                      validate_lease, mark_ready, draft_link         │
    ├──► Signing agent     send_for_signature, refresh_signature,         │
    │                      request_signed_upload                          │
    └──► Documents agent   analyze_document, apply_document_fields        │
                                                                           │
 Every tool call passes through ONE gate (before_tool_callback):           │
   owner scoping · approval policy · idempotency · limits · audit event ◄──┘
    │
    ▼
 Domain services (unchanged): db.py · places.py · lease_pipeline.py ·
                              signwell.py · storage.py · documents.py
 Mongo: properties, tenants, leases … + agent_sessions, agent_runs,
        agent_events, pending_actions
```

### 2.1 Supervisor + specialists

- The **supervisor** is the only agent the user talks to. Its prompt covers
  goals, planning and conversation style, not field-by-field flows. Its tools
  are the specialists (ADK `AgentTool`) plus a read-only `get_overview` for
  quick answers.
- Each **specialist** is an ADK `Agent` with a short prompt about its domain and
  only that domain's tools. The current per-flow scripts move into the
  specialist that owns them. For example, "Adding a tenant — walk through in
  this order" moves into the Tenant agent.
- **Why `AgentTool` and not `sub_agents` transfer:** with transfer, the
  conversation moves to the sub-agent and the user ends up talking to five
  different personalities. With `AgentTool`, the supervisor keeps control:
  it calls `tenant_agent(task="add Jane Doe at property p_12 …")`, gets a
  structured result back, and decides the next step. That is what makes
  multi-step autonomy work in one voice.
- **Specialists don't talk to the user.** When information is missing they
  return `{"status": "needs_input", "missing": ["email", "lease_end"], "context": …}`
  and the supervisor asks, batching questions across specialists if needed.
- **Per-agent model choice:** the supervisor gets the strongest model, and
  specialists can use a cheaper, faster one. This is configured in one place,
  not hard-coded to `openai/gpt-4o`.

### 2.2 Tool registry — declare each tool once

```python
# app/agents/registry.py
@tool(agent="tenants", effect=Effect.WRITE, approval=Approval.REQUIRED)
async def add_tenant(args: AddTenantArgs, ctx: ToolCtx) -> TenantResult:
    """Adds a new tenant to a property."""
    return await db.add_tenant(ctx.owner_id, args.model_dump())
```

- **Pydantic argument models** replace the `""` / `-1` sentinels. `UpdateTenantArgs`
  uses `Optional` fields, so "not supplied" and "clear this field" become
  different things.
- **`effect`** (`read` / `write` / `external`, where `external` means it
  emails a real person, as SignWell does) and **`approval`** are metadata the
  gate enforces. They don't depend on the prompt.
- Each agent is built from `registry.for_agent("tenants")`. Moving a tool to
  another agent is a one-word change.
- **No more `propose_*` twins.** Approval is a property of the tool, handled by
  the gate (2.3), which removes about 200 lines of duplicated schema.
- **Owner scoping through `ToolContext`.** The server puts `owner_id` into
  session state when it creates the session. The registry wrapper reads it from
  `tool_context` and passes it in as `ctx.owner_id`. It is never a model-visible
  argument. Agents are built **once at startup** and shared by all owners.

### 2.3 The gate: approvals enforced by the server

A single ADK `before_tool_callback` runs before **every** tool call in every agent:

1. Look up the tool's registry entry and validate the arguments against its
   Pydantic model. If they're invalid, return the error to the model without
   running the tool.
2. **Read tools** run immediately.
3. **Tools that need approval** don't run. The gate:
   - writes a `pending_actions` doc: `{action_id, owner_id, run_id, tool,
     args (validated), summary, status: "pending", expires_at}`
   - emits an `approval.required` event (the UI shows a card from `summary` + `args`)
   - returns `{"status": "awaiting_approval", "action_id": …}` to the model,
     and the run pauses.
4. `POST /api/agent/actions/{id}/approve` **runs the stored arguments directly**,
   with no LLM involved. It marks the action `executed`, saves the result, then
   resumes the run with an event the model sees as
   `approval_result(action_id, approved, result)`.
   - The model can't skip the gate, because the write tool never runs from a
     model call.
   - The arguments can't drift, because what the user approved is exactly what
     runs.
   - A user typing "[User clicked Confirm]" does nothing.
5. **Approval policy per owner** (stored in settings): `always_ask` (default),
   or auto-approve chosen low-risk writes, such as `update_tenant` limited to
   contact fields. `external` tools (sending for signature) always ask.

The same callback also handles **idempotency** (writes key on
`run_id + tool + hash(args)`, so a retry never makes a second tenant),
**limits** (max 25 tool calls and N tokens per run, plus per-call timeouts),
and the **audit trail** (each call becomes an `agent_events` row).

ADK also ships a built-in tool-confirmation (human-in-the-loop) feature.
It's worth trying during phase 1, but the custom gate is preferred: it keeps
approvals in Mongo where the REST API and UI can query them, and it also
handles idempotency and limits.

### 2.4 Runtime: runs, events, persistent sessions

- **Sessions in Mongo.** Implement ADK's `BaseSessionService` against an
  `agent_sessions` collection (about 150 lines; ADK's `DatabaseSessionService`
  is SQL-only). This removes `InMemoryRunner`, the per-owner caches and the
  "sessions never expire" limitation. Add a TTL index for expiry.
- **Runs, not requests.** `POST /api/agent/runs {session_id, message}` saves an
  `agent_runs` doc (status `queued → running → awaiting_approval → completed |
  failed`), starts execution and returns `run_id` straight away.
- **Events as the single output channel.** The worker appends typed events to
  `agent_events`:

  | event | rendered as |
  |---|---|
  | `message.delta` / `message.done` | streaming assistant text |
  | `plan.updated` | checklist of steps the supervisor intends to take |
  | `agent.started` / `agent.finished` | "Tenant agent: adding Jane Doe…" in the activity timeline |
  | `tool.started` / `tool.finished` | collapsible detail rows |
  | `approval.required` / `approval.resolved` | confirmation card |
  | `ui.artifact` (`draft_ready`, `upload_requested`, `signature_sent`) | download / review / upload buttons; one per artifact, so several can appear |
  | `run.completed` / `run.failed` | end state |

  Tools emit `ui.artifact` explicitly with `ctx.emit(...)`, which replaces the
  magic-key scanning in `run_chat`.
- **SSE streaming** from `GET /runs/{id}/events`, replayed from Mongo using
  `Last-Event-ID`. A refresh or dropped connection picks up where it left off,
  and any replica can serve it.
- **Execution, staged:**
  - *Now:* in-process `asyncio` task per run, with all state in Mongo. This is
    already safe with several uvicorn workers, because state and events don't
    depend on the process.
  - *When load needs it:* move run execution to a queue (arq + Redis, or SQS)
    with separate worker processes. The API code stays the same, since it only
    writes runs and reads events.
  - *If a specialist needs separate deployment* (different scaling, a different
    team, a different language): expose it over A2A. The `AgentTool` boundary
    and the per-agent tool registry mean only the wiring changes.

### 2.5 Frontend

`ChatWidget` becomes an **assistant panel** with three regions:
- **Conversation** with streamed text.
- **Activity timeline** for the current run: the plan checklist, then each
  specialist and tool step with live status. This is what makes autonomy
  visible and trustworthy.
- **Approval cards** fed by `approval.required`. Approve and Reject call the
  actions endpoint, not the chat. Pending approvals also show as a badge, so
  an approval waiting in a closed panel isn't missed.

Other pages keep pushing work to the assistant through the existing
`ChatPrompt` mechanism, unchanged.

### 2.6 Observability and quality

- Turn on ADK's OpenTelemetry tracing: one trace per run, with a span per
  agent and per tool call. The `agent_events` log doubles as the audit trail.
- **Evaluations per specialist:** scripted conversations with expected tool
  calls, such as "update rent must call update_tenant, never add_tenant". They
  run in CI against a mocked `db`. Small agents with narrow tool sets are what
  make these tests practical.

---

## 3. Proposed layout

```
backend/app/agents/
  registry.py        # @tool decorator, Effect/Approval metadata, ToolCtx
  gate.py            # before_tool_callback: validate, approve, idempotency, limits, audit
  approvals.py       # pending_actions CRUD + execute-on-approve
  runtime.py         # run lifecycle, event emitter, worker entrypoint
  sessions.py        # MongoSessionService (ADK BaseSessionService)
  models.py          # per-agent model config
  supervisor.py
  specialists/
    portfolio.py     # agent + its tools
    tenants.py
    leases.py
    signing.py
    documents.py
backend/app/routers/agent.py   # runs, events (SSE), actions
```

`app/services/*` doesn't change. Agents call the same domain functions the
REST routers use.

---

## 4. Migration plan

Each phase ships on its own and leaves the app working.

1. **Registry + gate + server-side approvals.** This is the biggest
   correctness win. Keep the single agent for now but build it from the
   registry, delete the `propose_*` twins, switch scoping to `ToolContext`
   (one shared agent), and add the `/actions/{id}/approve` endpoint. The
   frontend changes only how the confirm card's buttons work.
2. **Mongo session service + runs + SSE.** Remove `InMemoryRunner` and the
   per-owner caches. The frontend switches to streaming and gains the
   activity timeline. After this you can safely run several workers.
3. **Split into supervisor + Portfolio / Tenant / Lease specialists**, moving
   each flow script into its owner. Add the per-specialist evaluations.
4. **New capabilities as new specialists:** Signing (SignWell send/refresh,
   always-ask approval) and Documents (analyze/apply). The supervisor learns
   them by being given the new `AgentTool`s, and existing prompts stay as they
   are.
5. **Queue workers** (arq/Redis or SQS), and A2A for any specialist that needs
   its own deployment. Do this only when load or org structure calls for it.

## 5. Open decisions

- **Model per agent:** stay on OpenAI via LiteLLM, or evaluate others. The
  registry and `models.py` make this a config change either way.
- **Default autonomy level:** `always_ask` for every write (safest, and the
  recommended starting point), or auto-approve read-mostly edits from day one.
- **Run executor in phase 2:** in-process tasks (no new infrastructure) vs.
  adding Redis now.
