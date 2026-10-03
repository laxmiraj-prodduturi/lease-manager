# Agent v2 — implementation plan and todo list

Builds the design in `docs/agent-architecture-v2.md`. This file is the
working checklist: items are ticked as they land.

## Decisions taken (defaults from the design's open questions)

- **Autonomy:** every write asks for approval (`always_ask`). Sending for
  signature emails real people, so it can never be auto-approved. A
  per-owner auto-approve policy is a later, separate change.
- **Models:** stay on OpenAI through LiteLLM. Supervisor and specialists
  both default to `gpt-4o` (the model the existing flows were tuned on),
  set separately by `AGENT_SUPERVISOR_MODEL` / `AGENT_SPECIALIST_MODEL` in
  `.env`. A cheaper specialist model is a config change once it's tested.
- **Executor:** in-process `asyncio` task per run. All state is in Mongo,
  so several uvicorn workers are already safe. No Redis.
- **Documents specialist:** deferred. Document analysis starts from a file
  upload and chat can't carry file bytes. Note there is currently *no* UI
  for `/api/documents/*` at all (see README "Not built"), so this needs an
  upload control in the assistant panel, not just a specialist. It's the
  first item after this plan.

## Framework choices (verified against google-adk 2.8.0 in the venv)

- **Specialists are wrapped as `AgentTool`.** The new `mode="single_turn"`
  sub-agents depend on ADK's experimental workflow runtime.
- **The gate is an ADK `BasePlugin`, not a per-agent callback.** `AgentTool`
  passes the parent runner's plugins to the nested runner by default, so one
  plugin sees every tool call in every specialist.
- **Tools are a custom `BaseTool` subclass** that declares its parameters as
  the Pydantic model's JSON schema (`parameters_json_schema`), which ADK's
  LiteLLM bridge forwards to OpenAI. Arguments are validated by the same
  model before anything runs.
- **Owner scoping:** `tool_context.user_id` (the runner's `user_id` is the
  authenticated owner, and nested `AgentTool` runs inherit it). It is
  cross-checked against the run context.
- **Run context** (run_id, owner_id, event emitter) travels in a
  `contextvars.ContextVar`, which follows the awaited call chain into nested
  runners without passing through model-visible state.

## What changed from the plan while building

- **Heartbeat-based recovery, not "fail everything at startup".** With
  several workers, a restarting worker would have failed runs another live
  worker was executing. Live runs now heartbeat every 10s and a sweeper in
  every process fails only runs silent for 45s.
- **The supervisor makes one specialist call at a time**
  (`parallel_tool_calls=False`). In live testing it started a lease and its
  tenant in parallel, before the tenant existed.
- **Prompt fixes from live runs:** tasks to specialists must be
  self-contained (it dropped the owner's details), work out details before
  asking (it asked the owner to re-confirm what they'd said), do only what
  was asked (it promised to send for signature unprompted), and never
  promise what no specialist can do (it offered to edit a drafted lease).
- **Read tools can be shared** (`shared_with=`) so, e.g., the Tenant agent
  can resolve a property. Writes still belong to exactly one agent.

## Flow of one run

1. `POST /api/agent/runs {session_id, message}` creates an `agent_runs` doc
   (`queued`), starts an asyncio task and returns `{run_id}`.
2. The browser opens `GET /api/agent/runs/{run_id}/events` (SSE). The server
   replays `agent_events` after `Last-Event-ID`, then tails new ones until a
   terminal event.
3. The worker sets the run context and runs the supervisor through an ADK
   `Runner` backed by `MongoSessionService`. Specialist calls, tool calls and
   text are emitted as events.
4. A tool marked `approval=REQUIRED` hits the gate. The gate stores a
   `pending_actions` doc, emits `approval.required`, and returns
   `{status: "awaiting_approval"}` to the model without running the tool.
   The run finishes with status `awaiting_approval`.
5. `POST /api/agent/actions/{id}/approve` executes the stored, validated
   arguments directly (no LLM), records the result, emits any UI artifact,
   then starts a continuation run with a system note giving the outcome, so
   the assistant can carry on with the rest of the plan.

## Todo list

### Backend: agent core
- [x] 1. `app/agents/runctx.py`: run context ContextVar + event emitter
      (`agent_events` with a per-run sequence number)
- [x] 2. `app/agents/registry.py`: `@tool` decorator, `Effect`/`Approval`,
      `RegisteredTool(BaseTool)` with Pydantic-schema declaration, `ToolCtx`,
      `for_agent()`, `get()`
- [x] 3. `app/agents/approvals.py`: create / get / list / approve / reject
      pending actions, with execute-on-approve and idempotency (the same
      stored args can't run twice)
- [x] 4. `app/agents/gate.py`: `GatePlugin`, covering arg validation, owner
      check, per-run tool-call limit, approval interception, audit events
      (`tool.started` / `tool.finished` / `tool.failed`, `agent.started` /
      `agent.finished` for specialists)
- [x] 5. `app/agents/sessions.py`: `MongoSessionService` (ADK
      `BaseSessionService`), with app/user/session state prefixes and TTL expiry

### Backend: tools and agents
- [x] 6. `app/services/lease_workflow.py`: move review / ready / send / sync helpers
      out of `routers/leases.py` so the router and the agents share one
      implementation (router behaviour unchanged)
- [x] 7. `app/agents/tools/`: `properties.py`, `tenants.py`, `leases.py`,
      `signing.py`, using typed args with no `""` / `-1` sentinels
- [x] 8. `app/agents/specialists.py` (model ids live in `config.py`): Portfolio,
      Tenant, Lease and Signing agents, each with its own prompt (moved from
      the old monolithic prompt) and only its own tools
- [x] 9. `app/agents/supervisor.py`: the Lease Assistant, which plans,
      delegates through `AgentTool`, asks for missing information, and
      reports pending approvals

### Backend: runtime and API
- [x] 10. `app/agents/runtime.py`: start_run, worker, continuation after
      approval, max-duration timeout, marking interrupted runs failed on startup
- [x] 11. `app/routers/agent.py`: `POST /runs`, `GET /runs/{id}`,
      `GET /runs/{id}/events` (SSE, resumable), `GET /sessions/{id}/events`
      (history), `GET /actions?status=pending`, `POST /actions/{id}/approve`,
      `POST /actions/{id}/reject`
- [x] 12. Indexes for `agent_sessions`, `agent_runs`, `agent_events`,
      `pending_actions`. Wire into `main.py`, remove `services/agent.py` and
      `routers/chat.py`

### Frontend
- [x] 13. `api/client.ts`: agent run, event stream, approval and history calls
- [x] 14. `ChatWidget.tsx` → assistant panel: streamed conversation, activity
      timeline per run, approval cards driven by the server, artifact buttons
      (review/download draft, upload signed PDF, signature sent). Keeps the
      `prompt` / `onOpenReview` props so `App.tsx` doesn't change
- [x] 15. Styles for the timeline and cards, using the existing CSS tokens
      (light and dark)

### Verification
- [x] 16. `backend/tests/` (pytest, against a throwaway Mongo database):
      gate blocks unapproved writes, approve runs the exact stored args once,
      reject runs nothing, owner mismatch is refused, session service round-trips
      events and state
- [x] 17. Live end-to-end through the API with the real model: list → add
      tenant (approval) → generate lease (approval) → draft artifact; plus a
      multi-step single-sentence goal
- [ ] 18. `npm run build` (type check) ✅, and the app tested in the browser — **still to do by hand**: no browser was available while building; SSE through the Vite proxy was verified with curl
- [x] 19. Docs: mark `agent-architecture-v2.md` as implemented, update
      `architecture.md`'s banner and the README's chat section

### After this plan
- Documents specialist (analyze/apply an uploaded document from chat)
- Per-owner auto-approve policy in Settings
- Scripted per-specialist evaluations in CI
- Queue workers (arq/Redis or SQS) when one process's event loop isn't enough
