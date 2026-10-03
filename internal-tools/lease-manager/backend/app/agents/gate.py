"""The one checkpoint every tool call passes through, in every agent.

An ADK plugin rather than a per-agent callback: plugins attached to the
runner are inherited by the nested runners AgentTool creates for each
specialist, so a specialist added later is covered without remembering to
wire anything.

For each call it:
  - refuses anything outside an active run, or for another owner
  - enforces a per-run tool-call budget, so a looping model stops
  - validates arguments against the tool's model before anything runs
  - turns approval-gated calls into pending actions (approvals.propose)
  - records what happened as run events, which drive the UI's activity
    timeline and double as the audit trail
"""
from typing import Any

from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.agent_tool import AgentTool
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from pydantic import ValidationError

from app.agents import approvals, runctx, store
from app.agents.registry import RegisteredTool

MAX_TOOL_CALLS_PER_RUN = 40


def _preview(value: Any, limit: int = 400) -> str:
    text = value if isinstance(value, str) else str(value)
    return text if len(text) <= limit else text[: limit - 1] + "…"


class GatePlugin(BasePlugin):
    def __init__(self):
        super().__init__(name="gate")

    async def before_tool_callback(
        self, *, tool: BaseTool, tool_args: dict[str, Any], tool_context: ToolContext
    ) -> dict | None:
        try:
            run = runctx.current()
        except RuntimeError:
            return {"error": "No active run - tool calls are refused."}
        if tool_context.user_id != run.owner_id:
            return {"error": "Owner mismatch - tool calls are refused."}

        calls = await store.count_tool_call(run.owner_id, run.run_id)
        if calls > MAX_TOOL_CALLS_PER_RUN:
            return {
                "error": (
                    "This run has used its tool-call budget. Stop calling tools; summarise what "
                    "was done and what is left for the owner."
                )
            }

        if isinstance(tool, AgentTool):
            await run.emit(
                "agent.started",
                agent=tool.name,
                task=_preview(tool_args.get("request") or tool_args),
                call_id=tool_context.function_call_id,
            )
            return None

        if not isinstance(tool, RegisteredTool):
            # Every tool the agents get comes from the registry. Anything
            # else is a wiring mistake, and an unvetted tool doesn't run.
            return {"error": f"Unknown tool {tool.name}"}

        spec = tool.spec
        try:
            args = spec.validate(tool_args)
        except ValidationError as e:
            await run.emit(
                "tool.failed",
                tool=spec.name,
                agent=tool_context.agent_name,
                error="invalid arguments",
                call_id=tool_context.function_call_id,
            )
            return {"error": f"Invalid arguments: {e.errors(include_url=False)}"}

        if spec.needs_approval:
            return await approvals.propose(run, spec, args)

        await run.emit(
            "tool.started",
            tool=spec.name,
            agent=tool_context.agent_name,
            effect=spec.effect.value,
            args=args.model_dump(mode="json", exclude_none=True),
            call_id=tool_context.function_call_id,
        )
        return None

    async def after_tool_callback(
        self, *, tool: BaseTool, tool_args: dict[str, Any], tool_context: ToolContext, result: dict
    ) -> dict | None:
        run = runctx.current()
        if isinstance(tool, AgentTool):
            await run.emit(
                "agent.finished",
                agent=tool.name,
                summary=_preview(result.get("result", result) if isinstance(result, dict) else result),
                call_id=tool_context.function_call_id,
            )
        elif isinstance(tool, RegisteredTool) and not tool.spec.needs_approval:
            error = result.get("error") if isinstance(result, dict) else None
            await run.emit(
                "tool.failed" if error else "tool.finished",
                tool=tool.spec.name,
                agent=tool_context.agent_name,
                **({"error": _preview(error)} if error else {}),
                call_id=tool_context.function_call_id,
            )
        return None

    async def on_tool_error_callback(
        self, *, tool: BaseTool, tool_args: dict[str, Any], tool_context: ToolContext, error: Exception
    ) -> dict | None:
        # Hand the error back to the model so it can recover or explain,
        # rather than failing the whole run on one bad call. No event here:
        # ADK still runs after_tool_callback with this error result, which
        # records the failure once.
        return {"error": f"{type(error).__name__}: {error}"}
