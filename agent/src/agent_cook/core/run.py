import asyncio
from collections.abc import Callable, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace

from agent_cook.context.policy import INPUT_TOKEN_LIMIT, OUTPUT_TOKEN_LIMIT
from agent_cook.core.delegation import DELEGATE_TOOL, register_delegate
from agent_cook.core.loop import run_loop
from agent_cook.core.types import AgentRunError, AgentSpec, RunResult, SubagentSpec
from agent_cook.events.journal import RunEvents
from agent_cook.model.client import ModelClient
from agent_cook.sandbox.interface import Sandbox, SandboxFactory
from agent_cook.state.session import Message, Session
from agent_cook.tools.registry import ToolRegistry
from agent_cook.tools.spec import ToolContext, ToolHook


async def run_agent(
    spec: AgentSpec,
    task: str,
    *,
    model: ModelClient,
    tools: ToolRegistry | None = None,
    sandbox_factory: SandboxFactory | None = None,
    input_files: Mapping[str, bytes] | Callable[[], Mapping[str, bytes]] | None = None,
    events: RunEvents | None = None,
    subagents: Sequence[SubagentSpec] = (),
    hook: ToolHook | None = None,
    session: Session | None = None,
) -> RunResult:
    """Run a task and own its resources through completion or cancellation.

    A callable input_files is evaluated when the task opens its workspace.
    """
    if not task.strip():
        raise ValueError("A task must contain text.")
    if input_files and sandbox_factory is None:
        raise ValueError("Input files require a task sandbox.")

    events = events if events is not None else RunEvents()
    tools = tools if tools is not None else ToolRegistry()
    if subagents and not spec.planning:
        tools = tools.copy()
        register_delegate(tools, subagents, spec, model)
        spec = replace(spec, tool_names=(*spec.tool_names, DELEGATE_TOOL))
    session = session if session is not None else Session()
    session.messages.append(Message(role="user", content=task))
    recovery = events.recovery
    if recovery:
        recovery.save(session)
    inputs = dict(input_files) if isinstance(input_files, Mapping) else input_files
    events.emit(
        "run.started", model=spec.model, input_budget=INPUT_TOKEN_LIMIT, max_output_tokens=OUTPUT_TOKEN_LIMIT,
        **({"recoverable": True} if recovery else {}),
    )

    @asynccontextmanager
    async def open_sandbox():
        if sandbox_factory is None:
            raise RuntimeError("This run has no sandbox backend configured.")
        files = await asyncio.to_thread(inputs) if callable(inputs) else inputs
        if recovery:
            files = await asyncio.to_thread(recovery.mount, files or {})
        async with sandbox_factory.open(events.run_id) as environment:
            if files is not None:
                for path, content in files.items():
                    await environment.put_file(path, content)
            yield environment

    try:
        async with AsyncExitStack() as resources:
            sandbox: Sandbox | None = None
            sandbox_lock = asyncio.Lock()

            async def get_sandbox() -> Sandbox:
                nonlocal sandbox
                async with sandbox_lock:
                    if sandbox is None:
                        sandbox = await resources.enter_async_context(open_sandbox())
                    return sandbox

            tool_context = ToolContext(
                events.run_id, frozenset(spec.tool_names), get_sandbox, events, hook,
                current_sandbox=lambda: sandbox,
            )
            team = None
            if spec.planning and not (events.control and events.control.restricted):
                from agent_cook.core.team import Team, definition, GUIDE
                tools = tools.copy()
                team = Team(spec, model, subagents, tools.copy(), events, sandbox_factory, inputs, tool_context)
                events.team = team
                tools.register(definition(team.profiles), team.invoke)
                spec = replace(spec, tool_names=(*spec.tool_names, "team"),
                               instructions=spec.instructions+"\n"+GUIDE)
                tool_context = replace(tool_context, allowed_tools=frozenset(spec.tool_names))
            try:
                result = await run_loop(
                    spec, session, model=model, tools=tools, tool_context=tool_context, events=events,
                )
            finally:
                # Workers may still be transferring results into the lazily opened lead sandbox.
                if team is not None:
                    await team.close()
                if recovery and recovery.dirty:
                    await recovery.flush(session, sandbox)
    except asyncio.CancelledError:
        events.emit("run.cancelled")
        raise
    except AgentRunError as error:
        events.emit("run.failed", error_type=type(error).__name__, message=str(error))
        raise
    except Exception as error:
        events.emit("run.failed", error_type=type(error).__name__)
        raise

    events.emit("run.completed", text=result.text)
    return result
