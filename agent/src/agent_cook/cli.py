import argparse
import asyncio
import json
import os
import sqlite3
import sys
from collections.abc import Callable
from contextlib import AsyncExitStack, ExitStack
from dataclasses import asdict, replace
from datetime import date
from functools import partial
from importlib.util import find_spec
from pathlib import Path
from shutil import copytree
from subprocess import run
from tempfile import mkdtemp
from uuid import uuid4

from agent_cook.core.types import DEFAULT_MAX_MODEL_TURNS, DEFAULT_RUN_CONCURRENCY, AgentRunError, AgentSpec, RunResult
from agent_cook.delivery import publish_results, result_snapshots
from agent_cook.events.diagnostics import local_model_trace
from agent_cook.events.journal import RunEvents, write_jsonl
from agent_cook.extensions.plugins import bundled_plugins, load_plugins, plugin_path
from agent_cook.extensions.skills import SkillCatalog
from agent_cook.local_files import PortablePaths, collect_inputs, portable_path
from agent_cook.model.catalog import MODEL_APIS, ModelCatalog, validate_image_model
from agent_cook.onboarding import connect, read_key
from agent_cook.protocol.events import RunEvent
from agent_cook.protocol.request import RunRequest
from agent_cook.runner import run_task
from agent_cook.sandbox.docker import DEFAULT_DOCKER_IMAGE, DockerSandboxFactory
from agent_cook.sandbox.docker_setup import DockerSetupError, prepare_docker, source_workspace
from agent_cook.sandbox.e2b import E2BSandboxFactory
from agent_cook.sandbox.interface import SandboxError, SandboxFactory
from agent_cook.sandbox.limits import TransferBudget
from agent_cook.sandbox.native.factory import NativeSandboxFactory
from agent_cook.sandbox.native.runtime import prepare_runtime
from agent_cook.model.chatgpt_auth import Accounts, ChatGPTSession
from agent_cook.settings import PROVIDERS, DATA, AgentConfig, model_catalog, release_image, saved_model
from agent_cook.state.local import LocalSession, LocalSessions
from agent_cook.state.session import Session
from agent_cook.terminal import file_mentions, prompt_reader, show_progress
from agent_cook.updates import manage_source_install, update_command


def _select_model(
    override: str | None, requested: str | None, env_name: str, default: str | None,
) -> str | None:
    if override is not None:
        return override.strip() or None
    return (requested or "").strip() or os.environ.get(env_name, "").strip() or default


def _chat_model(args: argparse.Namespace, catalog: ModelCatalog, requested: str | None = None) -> str | None:
    previous = getattr(args, "session_model", None)
    if args.config.provider != "openrouter" and previous not in catalog.chat.available:
        previous = None
    selected = _select_model(args.model, requested, args.config.model_variable, previous)
    if selected or args.model is not None:
        return selected
    if args.models_config is None and args.config.models is not None and catalog.chat.default is not None:
        return catalog.chat.default
    return (saved_model() if args.config.provider == "openrouter" else None) or catalog.chat.default


def _stage(files: dict[str, bytes]) -> None:
    index = PortablePaths()
    budget = TransferBudget()
    for path, data in files.items():
        index.add(portable_path(path))
        if not budget.accept(path, len(data)):
            raise ValueError(f"Workspace file '{path}' exceeds the session's batch transfer limit.")


def _resume_results(trace, result, inputs):
    omitted = set()
    snapshots = result_snapshots(trace, result, omitted=omitted)
    for path in omitted | snapshots.keys():
        inputs.pop(path, None)
    budget = TransferBudget()
    for path, data in inputs.items():
        budget.accept(path, len(data))
    for path in list(snapshots):
        if not budget.accept(path, len(snapshots[path])):
            omitted.add(path)
            del snapshots[path]
    if omitted:
        print(f"{len(omitted)} 个交付文件未放入会话缓存，原件已保存在结果目录。", file=sys.stderr)
    return snapshots


async def _run(
    spec: AgentSpec,
    task: str,
    api_key: str | ChatGPTSession,
    trace_path: Path,
    run_id: str,
    factory: SandboxFactory | None,
    inputs: dict[str, bytes],
    *,
    observer: Callable[[RunEvent], None] | None = None,
    model_trace: bool = True,
    recovery=None,
    **options,
) -> RunResult:
    trace_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with ExitStack() as resources:
        trace = resources.enter_context(trace_path.open("x", encoding="utf-8"))
        diagnostics = None
        if model_trace:
            name = trace_path.name.removesuffix(".jsonl") + ".model.ndjson"
            exa_key = (options.get("exa_api_key") or os.environ.get("EXA_API_KEY", "")).strip()
            diagnostics = resources.enter_context(local_model_trace(
                trace_path.with_name(name), run_id, (api_key if isinstance(api_key, str) else "", exa_key),
            ))

        def record(event: RunEvent) -> None:
            write_jsonl(trace, event)
            if observer is not None:
                observer(event)

        events = RunEvents(record, run_id=run_id, diagnostics=diagnostics)
        events.recovery = recovery
        if recovery and recovery.resumed:
            print(f"已恢复上次任务 · 已完成 {recovery.rounds} 轮 · {len(recovery.workspace.stored)} 个工作文件",
                  file=sys.stderr)
            spec = replace(spec, instructions=spec.instructions + "\n" + recovery.instructions())
        return await run_task(
            spec, task, api_key, factory, inputs,
            events=events,
            artifact_dir=trace_path.parent / f"{run_id}-artifacts",
            **options,
        )


def _prepare(args: argparse.Namespace, request: RunRequest, catalog: ModelCatalog):
    if (args.sandbox_network or request.skill_directories) and args.sandbox is None:
        raise ValueError("Sandbox networking and skill directories require --sandbox.")
    chat_model = _chat_model(args, catalog, request.model)
    if not chat_model:
        raise ValueError(
            f"Choose a chat model via --model, the task's model, {args.config.model_variable}, "
            f"or models.chat.default in '{args.config.path}'. Open agent-cook in a terminal for guided setup."
        )
    direct = args.config.provider != "openrouter"
    model_api = "responses" if direct else _select_model(
        args.model_api, request.model_api, "OPENROUTER_MODEL_API", args.config.model_api)
    if model_api is not None and model_api not in MODEL_APIS:
        raise ValueError("OPENROUTER_MODEL_API must be chat_completions or responses.")
    if (args.image_model is not None or request.image_model is not None) and args.sandbox is None:
        raise ValueError("Selecting an image model for the task requires --sandbox.")
    image_model = ((args.image_model or request.image_model or catalog.image.default) if direct else _select_model(
        args.image_model, request.image_model, "OPENROUTER_IMAGE_MODEL",
        getattr(args, "session_image_model", None) or catalog.image.default,
    ))
    validate_image_model(args.config.provider, image_model)
    spec = AgentSpec(
        model=chat_model, max_model_turns=args.max_turns, planning=getattr(args,'swarm',False),
        require_submission=False if args.sandbox == "native" else None,
    )
    if request.web.browser_origins and args.sandbox not in ("docker", "e2b"):
        raise ValueError("web.browser_origins requires a Docker or E2B server workspace. The local CLI supports web_fetch and HTML preview.")
    make_sandbox = None
    if args.sandbox == "docker":
        make_sandbox = partial(DockerSandboxFactory, args.docker_image)
    elif args.sandbox == "e2b":
        key = args.config.api_key("e2b")
        if not key:
            raise ValueError(f"Set api_keys.e2b in '{args.config.path}' or E2B_API_KEY to use the remote sandbox.")
        make_sandbox = partial(
            E2BSandboxFactory,
            args.config.e2b_template,
            api_key=key,
        )
    factory = NativeSandboxFactory() if args.sandbox == "native" else (
        make_sandbox(allow_network=args.sandbox_network) if make_sandbox else None
    )
    browser_factory = (
        make_sandbox(allow_network=True) if make_sandbox and request.web.browser_origins else None
    )
    plugins = load_plugins(request.plugins)
    skill_directories = (*request.skill_directories, *(
        plugin.skills_dir for plugin in plugins if plugin.skills_dir is not None
    ))
    referenced = tuple(name for plugin in plugins for name in plugin.skill_refs)
    if factory is None and (referenced or any(plugin.hooks or plugin.files for plugin in plugins)):
        raise ValueError("Mounted skills, plugin files, and hooks require --sandbox.")
    skills = None
    if factory is not None or skill_directories or request.mounted_skills is not None:
        skills = SkillCatalog(
            skill_directories, request.mounted_skills, include_bundled=factory is not None, required=referenced,
        )
        if factory is None and skills.names:
            raise ValueError("Mounted skills, plugin files, and hooks require --sandbox.")
    options = {
        "provider": args.config.provider,
        "continuation": args.config.response_continuation, "openai_store": args.config.openai_store,
        "model_api": model_api, "model_apis": catalog.chat_apis, "model_efforts": catalog.chat_efforts,
        "image_model": image_model, "skills": skills, "plugins": plugins,
        "mcp_tools": request.mcp_tools, "web": request.web, "browser_factory": browser_factory,
        "exa_api_key": args.config.api_key("exa"),
    }
    if (args.sandbox == "native" and not getattr(args, "service", False)
            and not (request.plugins or request.skill_directories)
            and request.mounted_skills is None and request.mcp_tools is None):
        root = args.config.path.parent / "extensions"
        if (root / "registry.json").is_file():
            from agent_cook.extensions.manager import ExtensionManager
            manager = ExtensionManager(root, options, local=True)
            options.update(manager.resolve(manager.defaults()[0]))
    return spec, factory, options


def _parser(mode: str) -> argparse.ArgumentParser:
    name = "agent-cook" if mode == "local" else f"agent-cook {mode}"
    parser = argparse.ArgumentParser(
        prog=name, description="Run tasks with OpenRouter, OpenAI or ChatGPT.",
        epilog="Commands: exec, resume, update, doctor, setup-runtime, serve. Run without a task to start an interactive session.",
    )
    parser.add_argument("--app", action="store_true", help=argparse.SUPPRESS)
    if mode in ("local", "exec"):
        parser.add_argument("task", nargs="?", help="Text to send to the agent, or - with exec to read stdin")
    elif mode == "resume":
        previous = parser.add_mutually_exclusive_group(required=True)
        previous.add_argument("session_id", nargs="?", help="ID printed by the previous interactive session")
        previous.add_argument("--last", action="store_true", help="Resume the latest session in this directory")
    if mode == "serve":
        parser.add_argument("--client-dir", type=Path, help="Built Agent Cook web client")
        parser.add_argument("--local", action="store_true", help="Loopback only, using the native sandbox")
        parser.add_argument("--host", help="Listening address")
        parser.add_argument("--port", type=int, help="Listening port")
        parser.add_argument("--data-dir", type=Path, help="Persistent server data")
        parser.add_argument("--concurrency", type=int,
                            help="Optional server run limit (0, the default, is unlimited)")
    parser.add_argument("-C", "--cd", type=Path, help="Use this directory for task paths and interactive sessions")
    parser.add_argument("--request", type=Path, help="Read the task, model choices and extensions from a JSON request")
    parser.add_argument("--config", dest="config_path", type=Path, help="Use a JSON file in place of the user configuration")
    parser.add_argument("--models-config", type=Path, help="Use a custom JSON model catalog")
    parser.add_argument("--list-models", action="store_true", help="Print the configured chat and image models as JSON")
    parser.add_argument("--list-plugins", action="store_true", help="List the bundled plugins and their skill references")
    parser.add_argument("--provider", choices=PROVIDERS, help="Override the saved chat provider for this process")
    parser.add_argument("-m", "--model", help="Chat model ID (or set the selected provider's *_MODEL)")
    parser.add_argument("--model-api", choices=MODEL_APIS, help="OpenRouter chat protocol (or set OPENROUTER_MODEL_API)")
    parser.add_argument("--image-model", help="GPT Image ID for OpenAI API or OpenRouter image slug for OpenRouter")
    if mode in ("local", "exec"):
        parser.add_argument("--json", action="store_true", help="Stream JSONL run events on stdout")
    if mode in ("local", "exec", "resume"):
        parser.add_argument("--swarm", action="store_true", help="Enable planning and isolated parallel workers")
        parser.add_argument(
            "--no-model-trace", dest="model_trace", action="store_false",
            help="Skip the local model request, response and tool diagnostic log",
        )
    else:
        parser.set_defaults(model_trace=False)
    if mode == "doctor":
        parser.add_argument("--runtime", action="store_true", help="Test Python, Node.js, Chromium, and LibreOffice")
    if mode == "setup-runtime":
        parser.add_argument("--with-office", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--trace", type=Path, help="Write the run to a new JSONL file at this path")
    service = mode in ("serve", "docker")
    parser.add_argument(
        "--sandbox", choices=("docker", "e2b", "none") if service else ("native", "none"),
        help="Select the task workspace backend",
    )
    if service:
        parser.add_argument("--docker-image", help="Use a specific prebuilt server workspace image")
        parser.add_argument("--sandbox-network", action=argparse.BooleanOptionalAction, help="Allow workspace networking")
    else:
        parser.set_defaults(docker_image=None, sandbox_network=False)
    parser.add_argument("--input", action="append", type=Path, default=[], help="Copy a local file or folder into the workspace")
    parser.add_argument(
        "--skills-dir", action="append", type=Path, default=[], help="Load a directory of Skill packages",
    )
    parser.add_argument("--skill", action="append", help="Select a Skill by name. By default all discovered skills are mounted.")
    parser.add_argument("--plugin", action="append", default=[], help="Enable a bundled plugin by name or a local plugin directory")
    parser.add_argument("--mcp-tool", action="append", help="Enable an MCP tool by server/tool. Repeat to select several.")
    # Accept older launch scripts while applying the fixed runtime budget.
    parser.add_argument("--context-window", type=int, help=argparse.SUPPRESS)
    parser.add_argument(
        "--max-turns", type=int,
        help=f"Maximum model turns per task (default: {DEFAULT_MAX_MODEL_TURNS}, configurable via run.max_turns)",
    )
    return parser


def _api_key(config: AgentConfig, *, required: bool = True) -> str | ChatGPTSession | None:
    if config.provider == "chatgpt":
        accounts = Accounts(config.path.parent).labels()
        if any(a["id"] == config.chatgpt_account and a["connected"] for a in accounts):
            return ChatGPTSession(config.path.parent, config.chatgpt_account)
        if required:
            raise ValueError("请先在桌面版或 agent-cook --provider chatgpt 中登录并授权套餐。")
        return None
    if config.provider == "openai":
        key = config.api_key("openai")
        if required and not key:
            raise ValueError("请配置 OpenAI API Key 或 OPENAI_API_KEY。")
        return key
    if key := config.api_key("openrouter"):
        return key
    if required:
        raise ValueError(
            f"Set api_keys.openrouter in '{config.path}' or OPENROUTER_API_KEY, "
            "or open agent-cook in a terminal to connect OpenRouter."
        )
    return None


def _paths(args: argparse.Namespace, directory: Path) -> None:
    for key in ("request", "config_path", "models_config", "trace", "data_dir"):
        if (path := getattr(args, key, None)) is not None:
            setattr(args, key, directory / path.expanduser())
    for key in ("input", "skills_dir"):
        setattr(args, key, [directory / path.expanduser() for path in getattr(args, key)])
    args.plugin = [plugin_path(reference, directory) for reference in args.plugin]


def _configure(args: argparse.Namespace, directory: Path, mode: str) -> ModelCatalog:
    config = AgentConfig.load(args.config_path)
    args.config = config = config.select(args.provider or config.provider)
    args.workspace = config.workspace()
    args.service = mode in ("serve", "docker")
    args.sandbox = args.sandbox or os.environ.get("AGENT_COOK_SANDBOX", "").strip() or config.sandbox.get("backend")
    if args.service:
        if args.sandbox == "native":
            args.sandbox = None
        if args.sandbox_network is None:
            args.sandbox_network = config.sandbox.get("network", False)
        args.release_image = release_image()
        args.docker_image = (
            args.docker_image or config.sandbox.get("docker_image") or args.release_image or DEFAULT_DOCKER_IMAGE
        )
    elif args.sandbox in ("docker", "e2b"):
        # Docker-era user settings are still useful to serve. Local tasks use native isolation.
        args.sandbox = "native"
    if args.max_turns is None:
        args.max_turns = config.run.get("max_turns", DEFAULT_MAX_MODEL_TURNS)
    if mode == "serve":
        for name, default in (("host", "127.0.0.1"), ("port", 8000), ("concurrency", DEFAULT_RUN_CONCURRENCY)):
            if getattr(args, name) is None:
                setattr(args, name, config.server.get(name, default))
        data_dir = Path(config.server.get("data_dir") or ".agent-cook/server").expanduser()
        args.data_dir = args.data_dir or directory / data_dir
    return model_catalog(args.models_config).for_provider(config.provider) if args.models_config is not None else config.catalog()


def _request(args: argparse.Namespace, task: str) -> RunRequest:
    if args.request is not None:
        return RunRequest.from_file(args.request)
    return RunRequest(
        task=task, plugins=tuple(args.plugin), skill_directories=tuple(args.skills_dir),
        mounted_skills=tuple(args.skill) if args.skill is not None else None,
        mcp_tools=tuple(args.mcp_tool) if args.mcp_tool is not None else None,
    )


def _set_sandbox(args: argparse.Namespace, selected: str | None) -> None:
    backends = ("docker", "e2b", "none") if args.service else ("native", "none")
    if selected is not None and selected not in backends:
        raise ValueError("Choose a task sandbox from " + ", ".join(backends) + ".")
    args.sandbox = None if selected == "none" else selected or (None if args.service else "native")


def _execute(args, prepared, task, api_key, inputs, *, local_session=None, observer=None, **extra):
    if inputs and prepared[1] is None:
        raise ValueError("Input files require the local workspace.")
    spec, factory, options = prepared
    run_id = extra["recovery"].run if extra.get("recovery") else uuid4().hex
    session_date = local_session.created_on if local_session else date.today().isoformat()
    session_id = local_session.id if local_session else run_id
    trace = args.trace or args.workspace / session_date / session_id / f"{run_id}.jsonl"
    result = asyncio.run(_run(
        spec, task, api_key, trace, run_id, factory, inputs,
        observer=observer, model_trace=args.model_trace, **options, **extra,
    ))
    delivered = publish_results(trace, result)
    if not getattr(args, "json", False):
        print(result.text)
    print(f"Trace written to {trace}", file=sys.stderr)
    if delivered is not None:
        print(f"Results: {delivered}", file=sys.stderr)
    return result, trace, delivered


def _prepare_workspace(args: argparse.Namespace, *, start: bool = False) -> None:
    source = source_workspace() if args.docker_image == DEFAULT_DOCKER_IMAGE else None
    prepare_docker(args.docker_image, pull=args.docker_image == args.release_image, source=source, start=start)


def _failure(error: Exception) -> None:
    if isinstance(error, ModuleNotFoundError):
        message = f"Install the project dependency '{error.name}' before running."
    elif isinstance(error, (AgentRunError, OSError, SandboxError, ValueError, sqlite3.Error)):
        message = str(error)
    else:
        message = f"The provider or runtime failed ({type(error).__name__})."
    print(message, file=sys.stderr)


def _open_directory(path: Path) -> None:
    if not path.is_dir():
        raise ValueError(f"Could not find the results directory '{path}'.")
    if sys.platform == "win32":
        os.startfile(path)
    else:
        command = "open" if sys.platform == "darwin" else "xdg-open"
        if run([command, str(path)]).returncode:
            raise ValueError(f"Could not open '{path}'.")


def _example(workspace: Path) -> Path:
    examples = workspace / "examples"
    examples.mkdir(parents=True, exist_ok=True)
    parent = Path(mkdtemp(prefix="sample-", dir=examples))
    source = DATA / "资料 样例"
    return copytree(source, parent / source.name)


def _show_key(config: AgentConfig, provider: str) -> None:
    _, source = config.key_with_source(provider)
    print(f"{provider} key  {f'configured via {source}' if source else 'not configured'}")


def _interactive(args: argparse.Namespace, directory: Path, catalog: ModelCatalog, resume: bool) -> int:
    store = LocalSessions.resume_store(args.workspace, directory, args.session_id if resume else None)
    saved = store.resume(args.session_id) if resume else LocalSession()
    selected = args.sandbox or ("native" if saved.sandbox in ("docker", "e2b") else saved.sandbox)
    _set_sandbox(args, selected)
    args.session_model = saved.model
    args.session_image_model = saved.image_model
    terminal = sys.stdin.isatty() and sys.stdout.isatty()
    read = prompt_reader(directory) if terminal else input
    pending = list(args.input)
    if terminal:
        if args.config.provider == "openrouter":
            args.config = args.config.ensure(catalog).select("openrouter")
        if args.models_config is None:
            catalog = args.config.catalog()

    def persist(**changes) -> None:
        nonlocal catalog
        args.config = args.config.update(catalog=catalog, **changes).select(args.config.provider)
        if args.models_config is None:
            catalog = args.config.catalog()

    def setup() -> None:
        if not terminal:
            raise ValueError("Open agent-cook in a terminal to run setup.")
        if args.config.provider != "openrouter":
            from agent_cook.model.direct import discover_direct
            keys = {}
            if args.config.provider == "chatgpt":
                accounts = Accounts(args.config.path.parent)
                slot = accounts.login(args.config.chatgpt_account)
                args.config = args.config.select("chatgpt", slot)
                credential = _api_key(args.config)
            else:
                credential = _api_key(args.config, required=False)
                if not credential:
                    credential = keys["openai"] = read_key("openai", optional=False)
            choices = discover_direct(args.config.provider, credential)["chats"]
            print("Available models:", ", ".join(choices), file=sys.stderr)
            model = read(f"Model [{choices[0]}]: ").strip() or choices[0]
            if model not in choices:
                raise ValueError("Choose a listed model.")
            persist(keys=keys, model=model, activate=True, secure=True)
            args.model = model
            return
        keys, model = connect(
            read, catalog.chat, api_key=_api_key(args.config, required=False),
            exa_key=args.config.api_key("exa"), model=_chat_model(args, catalog),
        )
        persist(keys=keys, model=model, activate=True)
        args.model = model
        for provider in keys:
            _show_key(args.config, provider)
        print("Settings saved. Type /example for a sample folder task.", file=sys.stderr)

    print(f"Session {saved.id} in {directory}. Type /help for commands.", file=sys.stderr)
    if terminal and (not _api_key(args.config, required=False) or not _chat_model(args, catalog)):
        try:
            setup()
        except (KeyboardInterrupt, EOFError):
            print("Setup paused. Type /setup to continue.", file=sys.stderr)
        except (OSError, ValueError, sqlite3.Error) as error:
            _failure(error)
    while True:
        try:
            line = read("cook> ").strip()
        except EOFError:
            return 0
        except KeyboardInterrupt:
            continue
        if not line:
            continue
        if line.startswith("/"):
            command, _, value = line.partition(" ")
            value = value.strip()
            if command == "/exit":
                return 0
            if command == "/new":
                store = LocalSessions.for_directory(args.workspace, directory)
                saved = LocalSession()
                args.session_model = None
                args.session_image_model = None
                pending.clear()
                print(f"Session {saved.id}", file=sys.stderr)
            elif command == "/files":
                names = dict.fromkeys((*saved.inputs, *saved.results, *(path.name for path in pending)))
                print("\n".join(names) or "No files selected.")
            elif command == "/sandbox":
                if value:
                    try:
                        _set_sandbox(args, value)
                        selected = value
                        if args.sandbox is None:
                            args.image_model = None
                            args.session_image_model = None
                    except ValueError as error:
                        _failure(error)
                else:
                    print(selected or "native")
            elif command in ("/setup", "/key", "/model", "/config", "/example", "/open", "/update"):
                try:
                    if command == "/setup":
                        setup()
                    elif command == "/key":
                        if not terminal:
                            raise ValueError("Open agent-cook in a terminal to enter an API key.")
                        provider = (value or read("Choose openrouter, openai or exa [Enter to cancel]: ")).strip().lower()
                        if not provider:
                            continue
                        if provider not in ("openrouter", "openai", "exa"):
                            raise ValueError("Choose openrouter, openai or exa.")
                        active = args.config.api_key(provider)
                        if key := read_key(provider, optional=True, configured=bool(active)):
                            persist(keys={provider: key}, secure=provider == "openai")
                        _show_key(args.config, provider)
                    elif command == "/model":
                        if value:
                            persist(model=value)
                            args.model = value
                        else:
                            print(f"Current model  {_chat_model(args, catalog) or 'not configured'}")
                            print("\n".join(catalog.chat.available) or "Set a model with /model <id>.")
                    elif command == "/config":
                        if not args.config.path.is_file():
                            persist()
                        print(f"Configuration  {args.config.path}")
                        print(f"Workspace  {args.workspace}")
                        print(f"Current model  {_chat_model(args, catalog) or 'not configured'}")
                        print("Provider ", args.config.provider)
                        _show_key(args.config, "openrouter")
                        _show_key(args.config, "openai")
                        _show_key(args.config, "exa")
                    elif command == "/example":
                        path = _example(args.workspace)
                        quoted = json.dumps(path.as_posix(), ensure_ascii=False)
                        print(f"Example: Summarize the sales table in @{quoted} and submit a short report.")
                    elif command == "/update":
                        if value not in ("", "--check", "--rollback"):
                            raise ValueError("Usage: /update [--check|--rollback]")
                        manage_source_install(
                            check=value == "--check", rollback=value == "--rollback",
                            config=args.config_path, models=args.models_config,
                        )
                    elif saved.result_dir is None:
                        print("This session has no results directory yet.")
                    else:
                        _open_directory(Path(saved.result_dir))
                except (KeyboardInterrupt, EOFError):
                    print("Command cancelled.", file=sys.stderr)
                except (OSError, ValueError, sqlite3.Error, DockerSetupError) as error:
                    _failure(error)
            elif command == "/help":
                print(
                    "Use @path or @\"path with spaces\" for a file or folder. "
                    "Commands: /setup, /key [openrouter|openai|exa], /model [id], /config, "
                    "/example, /open, /files, /sandbox [native|none], /update [--check|--rollback], /new, /exit."
                )
            else:
                print(f"Unknown command {command}. Use /help.", file=sys.stderr)
            continue
        try:
            task, mentions = file_mentions(line, directory)
            paths = list(dict.fromkeys((*pending, *mentions)))
            added = collect_inputs(paths)
            _set_sandbox(args, selected)
            if paths and args.sandbox is None:
                raise ValueError("Selected files and folders require the local workspace.")
            request = _request(args, task)
            if terminal and (not _api_key(args.config, required=False) or not _chat_model(args, catalog, request.model)):
                setup()
            prepared = _prepare(args, request, catalog)
            spec, _, options = prepared
            history = saved.continue_history(spec.model)
            journal, supplied = store.begin(saved, spec.model, selected, options["image_model"], history, added)
            inputs = {**saved.inputs, **supplied}
            staged = journal.workspace.inputs
            _stage(staged)
            result, trace, delivered = _execute(
                args, prepared, request.task, _api_key(args.config), staged,
                local_session=saved, observer=show_progress, session=history, recovery=journal,
            )
            snapshots = {name: data for name, data in saved.results.items() if name not in supplied}
            if delivered is not None:
                try:
                    snapshots = _resume_results(trace, result, inputs)
                    _stage({**inputs, **snapshots})
                except (OSError, ValueError) as error:
                    print(f"{error} Use @ to select files from the results directory for your next task.", file=sys.stderr)
                    snapshots = {}
            saved = store.save(replace(
                saved, history=history, model=spec.model, sandbox=selected,
                image_model=options["image_model"], inputs=inputs, results=snapshots,
                result_dir=str(delivered) if delivered else saved.result_dir,
            ), journal=journal)
            args.session_model = spec.model
            args.session_image_model = options["image_model"]
            args.trace = None
            pending.clear()
        except (KeyboardInterrupt, asyncio.CancelledError):
            print("Run cancelled.", file=sys.stderr)
        except EOFError:
            return 0
        except Exception as error:
            _failure(error)


def _doctor(args: argparse.Namespace, catalog: ModelCatalog) -> int:
    checks = {
        "Python OpenAI SDK": bool(find_spec("openai")),
        f"{args.config.provider} credentials configured": bool(_api_key(args.config, required=False)),
        "Chat model configured": bool(_chat_model(args, catalog)),
    }
    if args.sandbox == "native":
        try:
            asyncio.run(NativeSandboxFactory().probe(runtime=args.runtime))
        except SandboxError as error:
            checks["Native process isolation"] = False
            print(error, file=sys.stderr)
        else:
            checks["Native process isolation"] = True
    for label, available in checks.items():
        print(f"{'OK' if available else 'Missing'}  {label}")
    return 0 if all(checks.values()) else 1


def _serve(args, catalog: ModelCatalog) -> int:
    token = os.environ.get("AGENT_COOK_SERVER_TOKEN", "").strip() or (args.config.server.get("token") or "").strip()
    if not token:
        raise ValueError(f"Set server.token in '{args.config.path}' or AGENT_COOK_SERVER_TOKEN for the HTTP service.")
    api_key = _api_key(args.config)
    spec, factory, options = _prepare(args, _request(args, "Service defaults"), catalog)
    try:
        import uvicorn

        from agent_cook.server.app import create_app
    except ModuleNotFoundError as error:
        raise ValueError("Install agent-cook[server] or use ./cook serve.") from error

    from agent_cook.extensions.manager import ExtensionManager
    embedded = args.local and args.port == 0 and os.getenv("AGENT_COOK_DESKTOP_READY") == "port-v1"
    root = (args.config.path.parent if embedded else args.data_dir) / "extensions"
    manager = ExtensionManager(root, options, local=embedded)

    async def execute(job, inputs, events, artifact_dir):
        control = getattr(events, "control", None)
        extra = control.instructions if control else ""
        limits = replace(spec, model=job.model, planning=job.planning and not control.restricted, instructions=(spec.instructions + "\n" + extra).strip(),
                         require_submission=(control.workflow_file if control and control.workflow_file is not None
                                             else bool(job.file_ids)))
        if control and control.budget:
            limits = replace(limits, max_model_turns=min(spec.max_model_turns or control.budget, control.budget))
        override = {}
        if job.extensions is not None and not (control and control.restricted):
            try:
                from agent_cook.extensions.versions import pinned
                manager.reload()
                override = pinned(manager,job.extensions)
            except ValueError as error:
                raise AgentRunError("请检查任务的扩展授权。" + str(error)) from error
        # A per-turn selection must never mutate another job or the saved catalog.
        # Background notification checks keep the provider defaults.
        efforts = {} if control and control.restricted else dict(catalog.chat_efforts)
        if job.reasoning_effort == "default":
            efforts.pop(job.model, None)
        elif job.reasoning_effort:
            efforts[job.model] = job.reasoning_effort
        override["model_efforts"] = efforts
        # Jobs queued before a provider change must never spend on a different service.
        job_image = job.image_model
        if job_image and job_image != options["image_model"] and job_image not in catalog.image.available:
            job_image = None
        return await run_task(
            limits, job.task, api_key, factory, inputs,
            events=events, artifact_dir=artifact_dir,
            session=control.history if control else None,
            **{**options, **override, "image_model": job_image},
        )

    async def reflect(system, payload):
        from agent_cook.runner import model_connection
        from agent_cook.state.session import Message
        async with AsyncExitStack() as resources:
            adapter, _ = await model_connection(resources, args.config.provider, api_key,
                                                 api=options["model_api"], apis=options["model_apis"], seconds=80)
            result = await adapter.next_turn(model=spec.model, tools=(), messages=[
                Message("system",system),Message("user",payload)])
            result.usage["model"] = spec.model
            return result

    app = create_app(
        args.data_dir, token=token, execute=execute, memory_complete=reflect, concurrency=args.concurrency,
        local_workspace=args.workspace if args.local else None,
        client_dir=args.client_dir, preview_factory=factory if not args.sandbox_network else None,
        chat_default=spec.model, image_default=options["image_model"] if factory is not None else None,
        chat_choices=catalog.chat.available, image_choices=catalog.image.available,
        extension_manager=manager,
        capabilities={
            "extensions": True, "image_opt_out": True, "sandbox": args.sandbox, "skills": options["skills"].names if options["skills"] else (),
            "plugins": [p.name for p in options["plugins"]], "mcp": options["mcp_tools"] or (),
            "search": bool(options["exa_api_key"]),
        },
        workspace=factory is not None, reclaim=factory.reclaim if isinstance(factory, DockerSandboxFactory) else None,
    )
    # Authorization codes and OAuth state travel through the callback query string.
    logging_options = {"access_log": False} if args.local or os.getenv("AGENT_COOK_GOOGLE_REDIRECT_URI") else {}
    if args.local and args.port == 0 and os.environ.pop("AGENT_COOK_DESKTOP_READY", "") == "port-v1":
        # Emit only the OS-assigned port after the listener and lifespan are ready.
        # Never infer readiness from a localized or colorized Uvicorn log message.
        class DesktopServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    port = self.servers[0].sockets[0].getsockname()[1]
                    print(f"COOK_READY {port}", flush=True)

        DesktopServer(uvicorn.Config(app, host="127.0.0.1", port=0, access_log=False)).run()
    else:
        uvicorn.run(app, host=args.host, port=args.port, workers=1, **logging_options)
    return 0


def main(argv: list[str] | None = None) -> int:
    if sys.platform == "win32":
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if not stream.isatty() and (configure := getattr(stream, "reconfigure", None)):
                configure(encoding="utf-8")
    words = list(sys.argv[1:] if argv is None else argv)
    if revision := os.environ.pop("AGENT_COOK_DESKTOP_REVISION", ""):
        from agent_cook.managed_launch import is_revision, version_lease
        from agent_cook.updates import installation_directory
        if is_revision(revision):
            with version_lease(installation_directory(), revision):
                return main(words)
    if words[:1] == ["publish"]:
        from agent_cook.publishing.cli import main as publish_cli
        return publish_cli(words[1:])
    if words[:1] == ["skill"]:
        from agent_cook.extensions.versions import main as skill_cli
        return skill_cli(words[1:])
    if words == ["__desktop"]:
        from agent_cook.desktop import main as desktop
        return desktop()
    if words and words[0] in ("update", "install-global"):
        return update_command(words[0], words[1:])
    if sys.platform == "win32" and words[:1] == ["__chromium_appcontainer"]:
        from agent_cook.sandbox.native.windows import chromium_process

        return chromium_process(words[1:])
    modes = ("exec", "resume", "doctor", "setup-runtime", "docker", "serve")
    mode = words.pop(0) if words and words[0] in modes else "local"
    parser = _parser(mode)
    args = parser.parse_args(words)
    if mode == "setup-runtime" or (args.app and not args.list_models and not args.list_plugins):
        try:
            asyncio.run(prepare_runtime())
        except (OSError, SandboxError) as error:
            _failure(error)
            return 1
        except KeyboardInterrupt:
            print("Setup cancelled.", file=sys.stderr)
            return 130
        if mode == "setup-runtime":
            print("The native workspace runtime is ready.", file=sys.stderr)
            return 0
    try:
        if args.list_plugins:
            print(json.dumps([{
                "name": plugin.name, "description": plugin.description, "skills": plugin.skill_refs,
            } for plugin in bundled_plugins()], indent=2))
            return 0
        directory = args.cd
        if directory is None:
            directory = Path.home() / "Agent Cook" if args.app else Path.cwd()
            if args.app:
                directory.mkdir(exist_ok=True)
        directory = directory.expanduser().resolve(strict=True)
        if not directory.is_dir():
            raise ValueError("--cd must name a directory.")
        _paths(args, directory)
        catalog = _configure(args, directory, mode)
        if args.list_models:
            configured_models = asdict(catalog)
            for optional in ("chat_apis", "chat_efforts"):
                if not configured_models[optional]:
                    del configured_models[optional]
            print(json.dumps(configured_models, indent=2))
            return 0
        interactive = mode == "resume" or (mode == "local" and args.task is None and args.request is None)
        if interactive:
            if args.request:
                raise ValueError("Use exec --request to start a one-off JSON task.")
            if getattr(args, "json", False):
                raise ValueError("Use exec --json for machine-readable output.")
            return _interactive(args, directory, catalog, mode == "resume")
        _set_sandbox(args, args.sandbox)
        if args.request is not None and (
            getattr(args, "task", None) is not None or args.plugin or args.skills_dir or args.skill or args.mcp_tool
        ):
            raise ValueError("Specify the task and extension selections in the JSON file when using --request.")
        if mode == "doctor":
            return _doctor(args, catalog)
        if mode == "docker":
            try:
                _prepare_workspace(args, start=True)
            except DockerSetupError as error:
                _failure(error)
                return 1
            except KeyboardInterrupt:
                return 130
            print("The Docker workspace is ready.")
            return 0
        if mode == "serve":
            if args.local:
                args.host, args.sandbox, args.sandbox_network = "127.0.0.1", "native", False
            if args.input or args.trace:
                raise ValueError("The server accepts files and records traces per submitted run.")
            return _serve(args, catalog)
        api_key = _api_key(args.config)
        task = sys.stdin.read() if mode == "exec" and args.task == "-" else (args.task or "")
        request = _request(args, task)
        prepared = _prepare(args, request, catalog)
        if args.input and prepared[1] is None:
            raise ValueError("Selected files and folders require the local workspace.")
        inputs = collect_inputs(args.input)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))

    try:
        observer = partial(write_jsonl, sys.stdout) if args.json else None
        history = Session()
        store = LocalSessions.for_directory(args.workspace, directory)
        pending = LocalSession()
        journal, _ = store.begin(pending, prepared[0].model, args.sandbox, prepared[2]["image_model"],
                                 history, inputs, run_id=pending.id)
        result, trace, delivered = _execute(args, prepared, request.task, api_key, inputs, observer=observer,
                                            session=history, recovery=journal)
        try:
            snapshots = _resume_results(trace, result, inputs) if delivered else {}
            _stage({**inputs, **snapshots})
            store.save(LocalSession(
                id=result.run_id, history=history, model=prepared[0].model, image_model=prepared[2]["image_model"],
                sandbox=args.sandbox, inputs=inputs, results=snapshots, result_dir=str(delivered) if delivered else None,
            ), journal=journal)
        except (ValueError, OSError, sqlite3.Error):
            print("Unable to index this run for local resume. Original results are unchanged.", file=sys.stderr)
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("Run cancelled.", file=sys.stderr)
        return 130
    except Exception as error:
        _failure(error)
        return 1
    return 0
