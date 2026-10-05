"""The guarantees the agent runtime makes, tested without a model: the gate
is what a model's tool calls go through, so driving it directly with the
calls a model would make covers what matters.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from google.adk.events.event import Event
from google.adk.events.event_actions import EventActions
from google.genai import types

from app.agents import approvals, registry, runctx, runtime, store
from app.agents.gate import MAX_TOOL_CALLS_PER_RUN, GatePlugin
from app.agents.registry import RegisteredTool
from app.agents.sessions import MongoSessionService
from app.services import db
from app.services.db import _db

import app.agents.supervisor  # noqa: F401 - registers every tool


def tenant_args(property_id: str, **overrides) -> dict:
    args = {
        "name": "Jane Doe",
        "email": "jane@example.com",
        "phone": "555-123-4567",
        "property_id": property_id,
        "rent": 2400,
        "lease_start": "2026-11-01",
        "lease_end": "2027-10-31",
    }
    return {**args, **overrides}


def tool_context(owner_id: str, agent: str = "tenants_agent"):
    return SimpleNamespace(user_id=owner_id, agent_name=agent, function_call_id="call-1")


@pytest.fixture
async def run(owner):
    created = await store.create_run(owner, "session-test-1", "hi")
    ctx = runctx.RunContext(owner_id=owner, run_id=created["run_id"], session_id="session-test-1")
    token = runctx.bind(ctx)
    yield ctx
    runctx.unbind(token)


@pytest.fixture
def launched(monkeypatch):
    """Captures continuation runs instead of starting them - they'd call the model."""
    started = []
    monkeypatch.setattr(runtime, "_launch", lambda coro: (started.append(coro), coro.close()))
    return started


async def call(owner_id: str, tool_name: str, args: dict) -> dict | None:
    tool = RegisteredTool(registry.get(tool_name))
    return await GatePlugin().before_tool_callback(tool=tool, tool_args=args, tool_context=tool_context(owner_id))


# --- registry -----------------------------------------------------------------


# Writes that run without a card, and why. Everything else that changes
# data, or reaches a person, needs the owner's approval.
NO_APPROVAL_WRITES = {
    "refresh_signature_status": "only records what SignWell already says",
    "snooze_reminder": "changes only the owner's own reminder list",
    "dismiss_reminder": "changes only the owner's own reminder list",
    "create_reminder": "changes only the owner's own reminder list",
}


def test_every_write_needs_approval_and_belongs_to_one_agent():
    for spec in registry.all_specs():
        if spec.effect is not registry.Effect.READ:
            assert spec.needs_approval or spec.name in NO_APPROVAL_WRITES, spec.name
            assert spec.effect is not registry.Effect.EXTERNAL or spec.needs_approval, spec.name
            assert not spec.shared_with, spec.name


def test_declarations_are_plain_json_schema():
    decl = RegisteredTool(registry.get("update_tenant"))._get_declaration()
    schema = decl.parameters_json_schema
    assert schema["type"] == "object"
    assert schema["required"] == ["tenant_id"]
    assert "title" not in schema and "$defs" not in schema


# --- gate ---------------------------------------------------------------------


async def test_write_is_turned_into_a_pending_action_not_executed(owner, property_id, run):
    result = await call(owner, "add_tenant", tenant_args(property_id))

    assert result["status"] == "awaiting_approval"
    assert run.awaiting_approval
    assert await db.list_tenants(owner) == []
    pending = await store.list_pending_actions(owner)
    assert [a["tool"] for a in pending] == ["add_tenant"]
    assert pending[0]["summary"]["Property"] == "1 Main St, Fresno, CA 93701"


async def test_reproposing_the_same_change_reuses_the_action(owner, property_id, run):
    first = await call(owner, "add_tenant", tenant_args(property_id))
    second = await call(owner, "add_tenant", tenant_args(property_id))
    assert first["action_id"] == second["action_id"]
    assert len(await store.list_pending_actions(owner)) == 1


async def test_read_tools_pass_through(owner, run):
    assert await call(owner, "list_tenants", {}) is None


async def test_invalid_arguments_are_refused_before_anything_runs(owner, property_id, run):
    result = await call(owner, "add_tenant", tenant_args(property_id, email="not-an-email"))
    assert "Invalid arguments" in result["error"]
    result = await call(owner, "add_tenant", tenant_args(property_id, lease_end="2026-01-01"))
    assert "Invalid arguments" in result["error"]
    assert await store.list_pending_actions(owner) == []


async def test_other_owners_calls_are_refused(owner, property_id, run):
    result = await call("000000000000000000000000", "list_tenants", {})
    assert "Owner mismatch" in result["error"]


async def test_tool_budget_stops_a_looping_model(owner, run):
    for _ in range(MAX_TOOL_CALLS_PER_RUN):
        assert await call(owner, "list_tenants", {}) is None
    result = await call(owner, "list_tenants", {})
    assert "budget" in result["error"]


async def test_direct_execution_of_a_gated_tool_is_refused(owner, property_id, run):
    # If the gate were ever missing from a runner, the tool itself still refuses.
    tool = RegisteredTool(registry.get("add_tenant"))
    result = await tool.run_async(args=tenant_args(property_id), tool_context=tool_context(owner))
    assert "approval" in result["error"]
    assert await db.list_tenants(owner) == []


async def test_no_tool_runs_outside_a_run(owner):
    result = await GatePlugin().before_tool_callback(
        tool=RegisteredTool(registry.get("list_tenants")), tool_args={}, tool_context=tool_context(owner)
    )
    assert "No active run" in result["error"]


# --- approvals ----------------------------------------------------------------


async def test_approve_runs_the_stored_arguments_exactly_once(owner, property_id, run, launched):
    proposed = await call(owner, "add_tenant", tenant_args(property_id))

    outcome = await runtime.resolve_action(owner, proposed["action_id"], approved=True)
    assert outcome["status"] == "executed"
    with pytest.raises(approvals.ActionNotPending):
        await runtime.resolve_action(owner, proposed["action_id"], approved=True)

    tenants = await db.list_tenants(owner)
    assert len(tenants) == 1
    assert tenants[0]["name"] == "Jane Doe" and tenants[0]["lease_start"] == "2026-11-01"
    assert len(launched) == 1  # one continuation, so the assistant can carry on

    continuation = await store.get_run(owner, outcome["run_id"])
    assert continuation["kind"] == "continuation"
    assert continuation["message"].startswith("[Approval result] The owner approved")


async def test_reject_runs_nothing(owner, property_id, run, launched):
    proposed = await call(owner, "add_tenant", tenant_args(property_id))
    outcome = await runtime.resolve_action(owner, proposed["action_id"], approved=False)
    assert outcome["status"] == "rejected"
    assert await db.list_tenants(owner) == []
    action = await store.get_pending_action(owner, proposed["action_id"])
    assert action["status"] == "rejected"


async def test_starting_a_new_chat_cancels_the_old_ones_approvals(owner, property_id, run, launched):
    proposed = await call(owner, "add_tenant", tenant_args(property_id))
    other = await store.create_pending_action(
        owner, "run-x", "session-other", "add_tenant", {}, "Other chat", {}, "other-key"
    )

    assert await store.cancel_session_actions(owner, run.session_id) == 1
    assert (await store.get_pending_action(owner, proposed["action_id"]))["status"] == "cancelled"
    assert (await store.get_pending_action(owner, other[0]["action_id"]))["status"] == "pending"
    with pytest.raises(approvals.ActionNotPending):
        await runtime.resolve_action(owner, proposed["action_id"], approved=True)
    assert await db.list_tenants(owner) == [] and launched == []


async def test_a_new_session_carries_no_history(owner):
    svc = MongoSessionService()
    first = await svc.create_session(app_name="t", user_id=owner, session_id="chat-one")
    await svc.append_event(
        first, Event(author="user", content=types.Content(role="user", parts=[types.Part(text="Jane, Fresno")]))
    )
    fresh = await svc.create_session(app_name="t", user_id=owner, session_id="chat-two")
    assert fresh.events == [] and fresh.state == {}


async def test_another_owner_cannot_resolve_an_action(owner, property_id, run, launched):
    proposed = await call(owner, "add_tenant", tenant_args(property_id))
    other = await db.create_owner("intruder@example.com", "x", "Intruder")
    assert await store.get_pending_action(other["owner_id"], proposed["action_id"]) is None
    with pytest.raises(approvals.ActionNotPending):
        await approvals.claim(other["owner_id"], proposed["action_id"], approved=True)
    assert await db.list_tenants(owner) == []


async def test_generated_lease_shows_its_buttons_in_the_continuation(owner, property_id, run, launched):
    await call(owner, "add_tenant", tenant_args(property_id))
    action = (await store.list_pending_actions(owner))[0]
    await runtime.resolve_action(owner, action["action_id"], approved=True)
    tenant = (await db.list_tenants(owner))[0]

    proposed = await call(
        owner,
        "generate_lease",
        {
            "property_id": property_id,
            "tenant_ids": [tenant["tenant_id"]],
            "rent": 2400,
            "lease_start": "2026-11-01",
            "lease_end": "2027-10-31",
        },
    )
    outcome = await runtime.resolve_action(owner, proposed["action_id"], approved=True)
    events = await store.run_events_after(owner, outcome["run_id"], 0)
    artifacts = [e for e in events if e["type"] == "ui.artifact"]
    assert artifacts and artifacts[0]["data"]["kind"] == "lease_draft"
    assert artifacts[0]["data"]["draft_download_path"].endswith("/draft")


# --- sessions -----------------------------------------------------------------


async def test_session_round_trip_and_state_scopes(owner):
    svc = MongoSessionService()
    session = await svc.create_session(app_name="t", user_id=owner, session_id="s-1", state={"user:pref": "a"})
    event = Event(
        author="user",
        invocation_id="inv-1",
        content=types.Content(role="user", parts=[types.Part(text="hello")]),
        actions=EventActions(state_delta={"step": 1, "temp:scratch": "x", "user:pref": "b"}),
    )
    await svc.append_event(session, event)

    loaded = await svc.get_session(app_name="t", user_id=owner, session_id="s-1")
    assert [e.content.parts[0].text for e in loaded.events] == ["hello"]
    assert loaded.state["step"] == 1
    assert "temp:scratch" not in loaded.state
    assert loaded.state["user:pref"] == "b"

    # user: state is shared with the owner's other conversations.
    other = await svc.create_session(app_name="t", user_id=owner, session_id="s-2")
    assert other.state["user:pref"] == "b"
    assert await svc.get_session(app_name="t", user_id="someone-else", session_id="s-1") is None


# --- runs ---------------------------------------------------------------------


async def test_stale_runs_are_failed_and_their_stream_ends(owner):
    created = await store.create_run(owner, "session-stale", "hi")
    await store.set_run_status(owner, created["run_id"], "running")
    await _db().agent_runs.update_one(
        {"run_id": created["run_id"]},
        {"$set": {"updated_at": datetime.now(timezone.utc) - timedelta(minutes=5)}},
    )
    fresh = await store.create_run(owner, "session-fresh", "hi")
    await store.set_run_status(owner, fresh["run_id"], "running")

    await store.fail_stale_runs(runtime.STALE_AFTER)

    assert (await store.get_run(owner, created["run_id"]))["status"] == "failed"
    assert (await store.get_run(owner, fresh["run_id"]))["status"] == "running"
    events = await store.run_events_after(owner, created["run_id"], 0)
    assert events[-1]["type"] == "run.failed"


async def test_a_busy_conversation_refuses_a_second_run(owner):
    await store.create_run(owner, "session-busy", "first")
    with pytest.raises(runtime.SessionBusy):
        await runtime.start_run(owner, "session-busy", "second")


# --- run execution (stub model) -------------------------------------------------


def stub_runner(monkeypatch, events=None, error=None):
    async def run_async(**_):
        if error:
            raise error
        for event in events or []:
            yield event

    monkeypatch.setattr(
        runtime, "_runner", SimpleNamespace(session_service=MongoSessionService(), run_async=run_async)
    )


def assistant_text(text: str, partial: bool = False) -> Event:
    return Event(
        author="lease_assistant",
        invocation_id="inv",
        partial=partial,
        content=types.Content(role="model", parts=[types.Part(text=text)]),
    )


async def test_a_run_streams_text_and_completes(owner, monkeypatch):
    stub_runner(monkeypatch, [assistant_text("Hel", True), assistant_text("lo", True), assistant_text("Hello")])
    created = await store.create_run(owner, "session-exec", "hi")
    await runtime._execute(owner, created)

    events = await store.run_events_after(owner, created["run_id"], 0)
    types_ = [e["type"] for e in events]
    assert types_[0] == "run.started" and types_[-1] == "run.completed"
    assert [e["data"]["text"] for e in events if e["type"] == "message.done"] == ["Hello"]
    assert (await store.get_run(owner, created["run_id"]))["status"] == "completed"


async def test_a_crashing_run_still_ends_its_stream(owner, monkeypatch):
    stub_runner(monkeypatch, error=RuntimeError("model unavailable"))
    created = await store.create_run(owner, "session-crash", "hi")
    await runtime._execute(owner, created)

    events = await store.run_events_after(owner, created["run_id"], 0)
    assert events[-1]["type"] == "run.failed"
    assert "Something went wrong" in events[-1]["data"]["error"]
    assert "model unavailable" not in events[-1]["data"]["error"]  # internals stay in the log
    assert "model unavailable" in (await store.get_run(owner, created["run_id"]))["error"]
    assert (await store.get_run(owner, created["run_id"]))["status"] == "failed"


async def test_approved_changes_are_audited_as_the_assistants(owner, property_id, run, launched):
    from app.services import audit

    proposed = await call(owner, "add_tenant", tenant_args(property_id))
    await runtime.resolve_action(owner, proposed["action_id"], approved=True)

    entry = (await audit.list_entries(owner, property_id=property_id))[0]
    assert entry["action"] == "tenant.added" and entry["actor"] == "assistant"
    assert entry["source"]["session_id"] == run.session_id
    assert entry["source"]["action_id"] == proposed["action_id"]


async def test_a_tenant_can_be_added_without_email_or_phone(owner, property_id, run, launched):
    args = tenant_args(property_id)
    del args["email"], args["phone"]
    proposed = await call(owner, "add_tenant", args)
    assert proposed["status"] == "awaiting_approval"

    outcome = await runtime.resolve_action(owner, proposed["action_id"], approved=True)
    assert outcome["status"] == "executed"
    added = (await db.list_tenants(owner))[0]
    assert added["email"] == "" and added["phone"] == ""


async def test_a_malformed_email_or_phone_is_still_refused(owner, property_id, run):
    for bad in ({"email": "jane.example.com"}, {"phone": "555"}):
        result = await call(owner, "add_tenant", tenant_args(property_id, **bad))
        assert "error" in result
