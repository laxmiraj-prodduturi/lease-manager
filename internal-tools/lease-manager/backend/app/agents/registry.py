"""Every tool the agents can call, declared once.

A tool is a plain async function `fn(ctx, args)` plus metadata: which agent
owns it, a Pydantic model for its arguments (the same model is the schema
the LLM sees and the validator its arguments go through), its effect, and
whether it needs the owner's approval. Behaviour that used to live in prompt
instructions - "never call add_tenant directly" - is driven by that metadata
instead, and enforced in code (see gate.py and approvals.py).
"""
import enum
import inspect
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types
from pydantic import BaseModel, ValidationError

from app.agents import runctx


class Effect(str, enum.Enum):
    READ = "read"
    WRITE = "write"
    # Reaches a real person outside the app (e.g. emails a signing invite).
    EXTERNAL = "external"


class Approval(str, enum.Enum):
    NONE = "none"
    REQUIRED = "required"


@dataclass
class ToolCtx:
    """What a tool function gets besides its arguments. owner_id comes from
    the authenticated session, never from the model.
    """

    owner_id: str
    run: runctx.RunContext | None = None

    async def artifact(self, kind: str, **data) -> None:
        """Tells the UI to render something real - a download button, an
        upload picker - rather than leaving the model to describe it.
        """
        if self.run is not None:
            await self.run.emit("ui.artifact", kind=kind, **data)


class Refused(Exception):
    """Raised while building an approval card when the action can't
    succeed as asked (the document is already filed, there's no property
    to put it under...). No card is shown - an owner should never be asked
    to approve something that will fail - and the model gets the reason.
    """


ToolFn = Callable[[ToolCtx, BaseModel], Awaitable[dict | list]]
# Builds the confirmation card's content for an approval-gated call:
# returns (title, {label: display value}). May be async so it can resolve
# ids into names the owner recognises.
SummaryFn = Callable[[ToolCtx, BaseModel], Awaitable[tuple[str, dict]] | tuple[str, dict]]


@dataclass
class ToolSpec:
    name: str
    agent: str
    # Other agents that may also call this tool. Only read tools are shared:
    # each write belongs to exactly one agent, so one prompt owns its rules.
    shared_with: tuple[str, ...]
    description: str
    args_model: type[BaseModel]
    fn: ToolFn
    effect: Effect
    approval: Approval
    summarize: SummaryFn | None = None

    @property
    def needs_approval(self) -> bool:
        # External effects always ask: once a tenant has the email, there's
        # no undo, whatever a future auto-approve policy says.
        return self.approval is Approval.REQUIRED or self.effect is Effect.EXTERNAL

    def validate(self, args: dict) -> BaseModel:
        return self.args_model.model_validate(args or {})

    async def card(self, ctx: ToolCtx, args: BaseModel) -> tuple[str, dict]:
        if self.summarize is None:
            return self.name.replace("_", " ").capitalize(), args.model_dump(exclude_none=True)
        result = self.summarize(ctx, args)
        return await result if inspect.isawaitable(result) else result


_REGISTRY: dict[str, ToolSpec] = {}


def tool(
    *,
    agent: str,
    args: type[BaseModel],
    effect: Effect = Effect.READ,
    approval: Approval = Approval.NONE,
    summarize: SummaryFn | None = None,
    shared_with: tuple[str, ...] = (),
):
    def register(fn: ToolFn) -> ToolFn:
        name = fn.__name__
        if name in _REGISTRY:
            raise ValueError(f"Tool {name} registered twice")
        if shared_with and effect is not Effect.READ:
            raise ValueError(f"Tool {name}: only read tools can be shared between agents")
        _REGISTRY[name] = ToolSpec(
            name=name,
            agent=agent,
            shared_with=tuple(shared_with),
            description=inspect.cleandoc(fn.__doc__ or ""),
            args_model=args,
            fn=fn,
            effect=effect,
            approval=approval,
            summarize=summarize,
        )
        return fn

    return register


def get(name: str) -> ToolSpec | None:
    return _REGISTRY.get(name)


def for_agent(agent: str) -> list["RegisteredTool"]:
    return [
        RegisteredTool(spec)
        for spec in _REGISTRY.values()
        if spec.agent == agent or agent in spec.shared_with
    ]


def all_specs() -> list[ToolSpec]:
    return list(_REGISTRY.values())


def _schema(model: type[BaseModel]) -> dict:
    """The model's JSON schema, minus the auto-generated titles that only
    add tokens. Arg models are kept flat (no nested models), so no $defs.
    """

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node

    schema = strip(model.model_json_schema())
    schema.setdefault("properties", {})
    return schema


class RegisteredTool(BaseTool):
    """Adapts a ToolSpec to ADK. The declaration is the args model's schema,
    which ADK's LiteLLM bridge hands to the model unchanged.
    """

    def __init__(self, spec: ToolSpec):
        super().__init__(name=spec.name, description=spec.description)
        self.spec = spec

    def _get_declaration(self) -> types.FunctionDeclaration:
        return types.FunctionDeclaration(
            name=self.spec.name,
            description=self.spec.description,
            parameters_json_schema=_schema(self.spec.args_model),
        )

    async def run_async(self, *, args: dict[str, Any], tool_context: ToolContext) -> Any:
        # Defence in depth: the gate intercepts approval-gated calls before
        # they get here, but if it were ever missing from a runner, a write
        # still could not happen from a model call - those run only from
        # approvals.approve(), with the arguments the owner saw.
        if self.spec.needs_approval:
            return {"error": f"{self.spec.name} needs the owner's approval and can't be run directly."}
        try:
            validated = self.spec.validate(args)
        except ValidationError as e:
            return {"error": f"Invalid arguments: {e.errors(include_url=False)}"}
        run = runctx.current()
        if tool_context.user_id != run.owner_id:
            return {"error": "Owner mismatch - refusing to run."}
        return await self.spec.fn(ToolCtx(owner_id=run.owner_id, run=run), validated)
