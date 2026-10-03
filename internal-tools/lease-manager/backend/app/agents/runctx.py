"""The context of the run currently executing.

Carried in a ContextVar rather than in ADK session state: state is visible
to (and copied into) every nested AgentTool run and could in principle be
written by a tool, whereas a ContextVar follows the awaited call chain -
including into the nested runners AgentTool creates - without ever being
something the model or a tool result can touch.
"""
from contextvars import ContextVar
from dataclasses import dataclass

from app.agents import store


@dataclass
class RunContext:
    owner_id: str
    run_id: str
    session_id: str
    # Set by the gate when a tool call was turned into a pending action - the
    # run then ends as "awaiting_approval" rather than "completed".
    awaiting_approval: bool = False

    async def emit(self, type_: str, **data) -> dict:
        return await store.append_event(self.owner_id, self.run_id, self.session_id, type_, data)


_current: ContextVar[RunContext | None] = ContextVar("agent_run_context", default=None)


def current() -> RunContext:
    ctx = _current.get()
    if ctx is None:
        # A tool running outside a run would have no owner to scope to and
        # nowhere to record what it did. Refuse rather than guess.
        raise RuntimeError("No agent run is active")
    return ctx


def bind(ctx: RunContext):
    return _current.set(ctx)


def unbind(token) -> None:
    _current.reset(token)
