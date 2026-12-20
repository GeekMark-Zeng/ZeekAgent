"""Present four development tools, retaining native checks and checkpoint identities."""

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain.agents.middleware import AgentMiddleware, AgentState, ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool

from zeekagent.adapters.engines.langgraph.execution.api.model_observer import (
    ModelObserver,
    ModelToolView,
)
from zeekagent.adapters.engines.langgraph.execution.api.write_history import replace_calls
from zeekagent.adapters.engines.langgraph.sim_tools import HELP
from zeekagent.adapters.engines.langgraph.tool_selection import (
    recent_selection,
)
from zeekagent.adapters.engines.langgraph.verification.sim_revisions import (
    RevisionMap,
    offer_revisions,
    project_revisions,
)
from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.harnesses.minimal import WORKSPACE_TOOLS
from zeekagent.verification.input_probes import Probe
from zeekagent.verification.sim_test_sets import SuiteOffers, selection

READ = {"path": "read_file", "directory": "list_directory", "artifact_id": "read_artifact"}
RUN = {"validation": "run_validation", "workspace": "run_shell"}
ALIASES = {
    **dict.fromkeys(READ.values(), "read"),
    **dict.fromkeys(RUN.values(), "run"),
    "write_file": "write",
    "edit_file": "edit",
}
PUBLIC = frozenset(ALIASES.values())
UNADVERTISED = "unavailable_"
SUITE_INPUT = "python [-B] -m unittest [discover] -v in a subdirectory defaults to that cwd tree."


def _read_schema(tools: dict[str, BaseTool]) -> tuple[str, dict[str, Any]]:
    """Publish selectors only for capabilities already in this request."""
    properties: dict[str, Any] = {}
    choices = []
    for selector, target in READ.items():
        if target not in tools:
            continue
        schema = convert_to_openai_tool(tools[target])["function"]["parameters"]
        fields = dict(schema["properties"])
        if target == "list_directory":
            fields["directory"] = fields.pop("path")
            fields["directory"] = {k: v for k, v in fields["directory"].items() if k != "default"}
        for key, value in fields.items():
            properties.setdefault(key, value)
        choices.append(selector)
    description = "Choose exactly one: " + ", ".join(choices) + ". "
    if "read_file" in tools:
        description += "For a file use path and one-based lines. Byte offsets require base64. "
    if "list_directory" in tools:
        description += "For a listing use directory ('.' for root) and optional limit. "
    if "read_artifact" in tools:
        description += "For read_artifact use artifact_id; follow next_offset for text."
    return description.strip(), {
        "type": "object",
        "properties": properties,
        "required": choices if len(choices) == 1 else [],
        "additionalProperties": False,
    }


def _run_schema(tools: dict[str, BaseTool]) -> tuple[str, dict[str, Any]]:
    if "run_shell" not in tools:
        validation = tools["run_validation"]
        return (
            validation.description + " " + SUITE_INPUT,
            convert_to_openai_tool(validation)["function"]["parameters"],
        )
    shell = tools["run_shell"]
    schema = convert_to_openai_tool(shell)["function"]["parameters"]
    modes = [mode for mode, name in RUN.items() if name in tools]
    validation_available = "validation" in modes
    target = {"type": "string", "enum": modes}
    description = "Explicit target='workspace' for shell access. " + shell.description.replace(
        "Prefer run_validation for tests. ", ""
    )
    if validation_available:
        description = (
            "Default target='validation': read-only offline snapshot, scratch writes only. "
            "Declare all dependencies in input_paths. No shell fallback. "
            + SUITE_INPUT
            + " "
            + description
        )
    return description, {
        **schema,
        "properties": {"target": target, **schema["properties"]},
        "required": [] if validation_available else ["target"],
    }


def _public_tool(
    alias: str, tools: dict[str, BaseTool], *, local_references: bool = False
) -> BaseTool:
    first = next(iter(tools.values()))
    if alias in ("write", "edit"):
        if local_references:
            schema = convert_to_openai_tool(first)["function"]["parameters"]
            return first.model_copy(update={"name": alias, "args_schema": offer_revisions(schema)})
        return first.model_copy(update={"name": alias})
    help_text, schema = _read_schema(tools) if alias == "read" else _run_schema(tools)
    if alias == "run" and not local_references and "remeasure" in schema["properties"]:
        # Replay compatibility accepts a legacy flag, but a new client can only
        # request a fresh sample after a local command exposes an actual ID.
        fields = dict(schema["properties"])
        fields.pop("remeasure")
        schema = {**schema, "properties": fields}
    if alias == "run" and local_references and "run_validation" in tools:
        fields = dict(schema["properties"])
        fields["remeasure"] = {
            "type": "string",
            "pattern": "^process_[0-9a-f]{32}$",
            "description": "Identical scoped unittest benchmarks reuse the last successful sample. "
            "Only for a required additional independent measurement, cite its latest process_id.",
        }
        fields["test_set"] = {
            "type": "string",
            "pattern": "^(quick|benchmark):[0-9a-f]{16}$",
            "description": "Only from a current file result, instead of program/argv: "
            "test_sets.quick skips measurements, test_sets.benchmark runs them after fixes. "
            "Defaults to the test directory subtree.",
        }
        schema = {**schema, "properties": fields}
    return first.model_copy(update={"name": alias, "description": help_text, "args_schema": schema})


def _suite_tree(args: dict[str, Any]) -> str | None:
    """Only new Sim validation calls with an explicit local suite directory opt in."""
    if args.keys() - {"cwd", "program", "argv", "timeout_seconds"}:
        return None
    cwd, argv = args.get("cwd"), args.get("argv")
    if (
        not isinstance(cwd, str)
        or any(c in cwd for c in "*?[]")
        or args.get("program") not in ("python", "python3")
        or not isinstance(argv, list)
        or not all(isinstance(arg, str) for arg in argv)
    ):
        return None
    try:
        validate_snapshot_path(cwd)
    except ValueError:
        return None
    argv = argv[1:] if argv[:1] == ["-B"] else argv
    if argv[:2] != ["-m", "unittest"]:
        return None
    tail = argv[3:] if argv[2:3] == ["discover"] else argv[2:]
    if tail[:1] not in (["-v"], ["--verbose"]):
        return None
    if any(not part.isidentifier() for target in tail[1:] for part in target.split(".")):
        return None
    return cwd


def _target(
    alias: str,
    args: dict[str, Any],
    allowed: tuple[str, ...],
    suites: dict[str, dict[str, Any]] | None = None,
) -> tuple[str, dict[str, Any]]:
    if alias == "read":
        selectors = READ.keys() & args.keys()
        if len(selectors) != 1:
            return alias, args
        key = next(iter(selectors))
        name = READ[key]
        if name == "list_directory":
            args = dict(args)
            args["path"] = args.pop("directory")
    elif alias == "run":
        args = dict(args)
        mode = args.pop("target", "validation")
        if not isinstance(mode, str) or mode not in RUN:
            return alias, args
        name = RUN[mode]
        # A loaded shell exposes write_paths on the shared tool. An explicit
        # empty list is redundant only for a scoped, read-only validation.
        if (
            name == "run_validation"
            and name in allowed
            and isinstance(args.get("input_paths"), list)
            and args["input_paths"]
            and args.get("write_paths") == []
        ):
            del args["write_paths"]
        if "test_set" in args:
            selected = selection(args, suites or {})
            if name != "run_validation" or not selected:
                return alias, args
            args = selected
        if name == "run_validation" and name in allowed and (tree := _suite_tree(args)):
            # Freeze before validation, authorization, identity and checkpoint serialization.
            args["input_paths"] = [tree]
    else:
        name = allowed[0]
    # Keep invalid input outside the native namespace. It must reach normal unavailable-tool
    # feedback, never a more privileged fallback or a different tool's validation handler.
    return (name, args) if name in allowed else (alias, args)


def native_message(
    message: AIMessage,
    routes: dict[str, tuple[str, ...]],
    revisions: RevisionMap | None = None,
    suites: dict[str, dict[str, Any]] | None = None,
) -> AIMessage:
    arguments = {}
    names = {}
    for call in message.tool_calls:
        identifier, name, args = call.get("id"), call["name"], call["args"]
        if not identifier:
            continue
        if name in routes:
            if revisions and name in ("edit", "write"):
                path, ref = args.get("path"), args.get("expected_digest")
                if isinstance(path, str) and isinstance(ref, str) and (path, ref) in revisions:
                    args = {**args, "expected_digest": revisions[path, ref]}
            names[identifier], arguments[identifier] = _target(name, args, routes[name], suites)
        elif name in ALIASES:
            # Native names are internal. A direct guess cannot bypass the public selector.
            names[identifier], arguments[identifier] = UNADVERTISED + name, args
    return replace_calls(message, arguments, names=names) if names else message


def public_history(messages: Sequence[AnyMessage]) -> list[AnyMessage]:
    """Translate only tool envelopes. Do not rewrite user input, code or receipt bodies."""
    result: list[AnyMessage] = []
    for message in messages:
        if isinstance(message, AIMessage) and message.tool_calls:
            names = {}
            arguments = {}
            for call in message.tool_calls:
                identifier, name, args = call.get("id"), call["name"], call["args"]
                if not identifier or name not in ALIASES:
                    continue
                if name == "list_directory":
                    args = dict(args)
                    args["directory"] = args.pop("path", ".")
                elif name == "run_shell":
                    args = {**args, "target": "workspace"}
                names[identifier], arguments[identifier] = ALIASES[name], args
            if names:
                message = replace_calls(message, arguments, names=names)
        elif isinstance(message, ToolMessage) and message.name in ALIASES:
            message = message.model_copy(update={"name": ALIASES[message.name]})
        result.append(message)
    return result


def route_hint(name: str, available: list[str]) -> str:
    target = name.removeprefix(UNADVERTISED)
    alias = ALIASES.get(target, target)
    if alias == "read":
        keys = [key for key, op in READ.items() if op in available]
        if keys:
            return " Use read with exactly one of: " + ", ".join(keys) + "."
    if alias == "run":
        modes = [key for key, op in RUN.items() if op in available]
        if modes:
            return " Use run. Available targets: " + ", ".join(modes) + "."
    if target in available and alias in PUBLIC:
        return f" Use {alias}."
    return ""


def current_tool(alias: str, tools: list[BaseTool], visible: tuple[str, ...]) -> BaseTool | None:
    eligible = {
        t.name: t.model_copy(update={"description": HELP[t.name]})
        for t in tools
        if t.name in visible and ALIASES.get(t.name) == alias
    }
    return _public_tool(alias, eligible) if eligible else None


class SimInterface(AgentMiddleware[AgentState[Any], Any]):
    """Run after history projection. Only the provider sees the compact names."""

    def __init__(self, observer: ModelObserver, run_id: str, generation: int):
        self.observer = observer
        self.run_id, self.generation = run_id, generation
        self._probes: dict[tuple[str, bool], list[Probe]] = {}

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        if request.response_format is not None:
            return await handler(request)
        groups: dict[str, dict[str, BaseTool]] = {}
        for tool in request.tools:
            if (
                not isinstance(tool, BaseTool)
                or tool.name in PUBLIC
                or tool.name.startswith(UNADVERTISED)
            ):
                return await handler(request)
            if tool.name in ALIASES:
                groups.setdefault(ALIASES[tool.name], {})[tool.name] = tool
        if not groups:
            return await handler(request)
        routes = {name: tuple(tools) for name, tools in groups.items()}
        deferred = self.observer.discovery.get()
        recent = recent_selection(list(request.messages), self.observer.invocation_id)
        # Wait for actual, restorable groups. The context projector must still see the
        # capability while computing them. Explicitly loaded tools keep their lifetime.
        defer_context = (
            deferred is not None
            and any(getattr(tool, "name", "") == "search_tools" for tool in request.tools)
            and any(getattr(tool, "name", "") == "manage_context" for tool in request.tools)
            and not any(
                d.code == "working_context" and d.details.get("groups")
                for d in self.observer.context_diagnostics
            )
            and "manage_context" not in recent
        )
        messages = request.messages
        revisions: RevisionMap = {}
        offers = (
            SuiteOffers(probe_cache=self._probes)
            if "run_validation" in routes.get("run", ())
            else None
        )
        if "edit" in routes or "write" in routes:
            messages, revisions = await asyncio.to_thread(
                project_revisions,
                messages,
                self.run_id,
                self.generation,
                self.observer.invocation_id,
                suites=offers,
            )
        suites = offers.commands() if offers else {}
        # Publish parameter shapes together once local work begins. Only the actual
        # request-local maps below can resolve a reference, including after restore.
        local = ("write" in routes or "edit" in routes) and bool(
            revisions or recent & WORKSPACE_TOOLS
        )
        projected: list[BaseTool | dict[str, Any]] = [
            _public_tool(name, tools, local_references=local) for name, tools in groups.items()
        ]
        for tool in request.tools:
            if isinstance(tool, BaseTool) and tool.name not in ALIASES:
                if defer_context and tool.name == "manage_context":
                    continue
                if tool.name == "search_tools":
                    tool = tool.model_copy(
                        update={
                            "description": "Discover tools (search_content, ask_user, "
                            "manage_context, run_shell, skills, web, Git). Use an exact "
                            "name and load=true before use next turn. run_shell adds "
                            "target='workspace' to run. include_schema=true for details."
                        }
                    )
                projected.append(tool)
        view = ModelToolView(
            routes, lambda message: native_message(message, routes, revisions, suites)
        )
        token = self.observer.tool_view.set(view)
        discovery = self.observer.discovery.set(
            (deferred or frozenset()) | {"manage_context"} if defer_context else deferred
        )
        try:
            response = await handler(
                request.override(tools=projected, messages=public_history(messages))
            )
        finally:
            self.observer.discovery.reset(discovery)
            self.observer.tool_view.reset(token)
        return ModelResponse(
            result=[view.decode(m) if isinstance(m, AIMessage) else m for m in response.result],
            structured_response=response.structured_response,
        )
