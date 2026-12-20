"""Read a real unittest run's CLI scenario from its owned snapshot and passing test output."""

import ast
import asyncio
import re
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any, Protocol

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.processes import Process, validation_launch_ref
from zeekagent.domain.unittest_results import passing_unittest_spans
from zeekagent.domain.verification import VerificationReport
from zeekagent.ports.api.snapshots import SnapshotWriter


class CommandReceipts(Protocol):
    async def command_test_inputs(
        self, identifiers: frozenset[str]
    ) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]: ...


_ENTRY = re.compile(
    r"(?<![A-Za-z0-9_])(?:CLI|command[- ]line (?:tool|program|utility))"
    r"\s+(?:(?:in|named)\s+)?[\x60'\"]?([A-Za-z0-9_-]+\.py)(?![\w./\\-])",
    re.I,
)
_CLI = re.compile(r"\b(?:CLI|command[- ]line)\b|\u547d\u4ee4\u884c", re.I)
_UI = re.compile(
    r"\b(?:browser|webpage|HTML|desktop UI|front[- ]end|web UI)\b|\u6d4f\u89c8\u5668"
    r"|\u7f51\u9875|\u56fe\u5f62\u754c\u9762",
    re.I,
)
Witnesses = dict[tuple[str, str, str], tuple[str, int]]


@dataclass(frozen=True)
class LaunchProof:
    """Match an already owned, complete stderr record to one actual CLI entry."""

    process: Process
    digest: str
    refs: frozenset[str]

    def count(self, entry: str, name: str) -> int:
        for n in (2, 1):
            if validation_launch_ref(self.process, self.digest, name, entry, n) in self.refs:
                return n
        return 0


def launch_proof(
    process: Process, digest: str, origin: Mapping[str, Any], action: Mapping[str, Any]
) -> LaunchProof | None:
    refs = origin.get("unittest_launch_refs")
    snapshot = action.get("before_snapshot_id")
    if (
        isinstance(refs, list)
        and 0 < len(refs) <= 1024
        and all(isinstance(code, str) for code in refs)
        and process.status == "exited"
        and process.termination_reason == "completed"
        and process.exit_code == 0
        and "reconciled_from" not in origin
        and isinstance(snapshot, str)
        and snapshot == action.get("after_snapshot_id")
        and _verbose_unittest(action)
    ):
        return LaunchProof(process, digest, frozenset(refs))
    return None


def plans_cli(requirements: Sequence[str]) -> bool:
    """A planning hint only. Admission separately requires an assigned and bound entry."""
    return any(_CLI.search(text) for text in requirements) and not any(
        _UI.search(text) for text in requirements
    )


def assigned_cli_entry(
    sources: Sequence[AssignedOutcome], changed: Sequence[str] = ()
) -> str | None:
    """Only resolve an unnamed CLI from the frozen task changes, never from a proposed citation."""
    from zeekagent.verification.regression_coverage import is_test_source

    if any(_UI.search(item.text) for item in sources) or any(
        PurePosixPath(path).suffix.lower() in {".html", ".htm", ".jsx", ".tsx", ".vue", ".svelte"}
        for path in changed
    ):
        return None
    entries = {match[1] for item in sources for match in _ENTRY.finditer(item.text)}
    if entries:
        return entries.pop() if len(entries) == 1 else None
    if not any(_CLI.search(item.text) for item in sources) or any(
        re.search(r"\.py(?![a-z0-9_])", item.text, re.I) for item in sources
    ):
        return None
    candidates = {path for path in changed if path.endswith(".py") and not is_test_source(path)}
    if len(candidates) == 1:
        return candidates.pop()
    # A package may split the CLI from its business logic. Require one conventional
    # entry, with no unrelated Python project outside that package.
    mains = [p for p in map(PurePosixPath, candidates) if p.name == "__main__.py"]
    if len(mains) == 1 and all(
        PurePosixPath(p).is_relative_to(mains[0].parent) for p in candidates
    ):
        return str(mains[0])
    return None


def _unittest_args(action: Mapping[str, Any]) -> list[str] | None:
    """Recognize the runner once for discovery, full method binding and CLI evidence."""
    argv = action.get("argv")
    if (
        action.get("tool") != "run_validation"
        or action.get("execution_scope") != "readonly_snapshot"
        or not isinstance(argv, list)
        or len(argv) < 3
        or not all(isinstance(arg, str) for arg in argv)
        or not re.fullmatch(
            r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?", PureWindowsPath(argv[0]).name, re.I
        )
    ):
        return None
    # -B only suppresses bytecode writes. Do not skip arbitrary interpreter options.
    start = 2 if argv[1] == "-B" else 1
    if argv[start : start + 2] != ["-m", "unittest"]:
        return None
    return argv[start + 2 :]


def observed_unittests(
    action: Mapping[str, Any], receipt: Mapping[str, Any], tests: list[str]
) -> list[dict[str, str]]:
    """Offer copyable candidates, never infer coverage from a test name or output."""
    pid, log = receipt.get("id"), receipt.get("stderr")
    if (
        _unittest_args(action) is None
        or receipt.get("exit_code") != 0
        or receipt.get("stderr_truncated")
        or not isinstance(pid, str)
        or not isinstance(log, str)
    ):
        return []
    result = []
    for path, name in _executed_methods(tests, log.encode("utf-8", "replace")):
        if len(path) <= 256 and len(name) <= 256:
            result.append({"process_id": pid, "test_path": path, "test_name": name})
            if len(result) == 16:
                break
    return result


def _path(node: ast.expr, values: dict[str, PurePosixPath]) -> PurePosixPath | None:
    if isinstance(node, ast.Name):
        return values.get(node.id)
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        if PureWindowsPath(node.value).drive or PurePosixPath(node.value).is_absolute():
            return None
        return PurePosixPath(node.value)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id in {"str", "Path"} and len(node.args) == 1:
            return _path(node.args[0], values)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        if node.func.attr == "resolve" and not node.args:
            return _path(node.func.value, values)
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        base = _path(node.value, values)
        return base.parent if base else None
    if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute):
        if node.value.attr == "parents" and isinstance(node.slice, ast.Constant):
            base = _path(node.value.value, values)
            i = node.slice.value
            if base and type(i) is int and 0 <= i < len(base.parents):
                return base.parents[i]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left, right = _path(node.left, values), _path(node.right, values)
        if left is not None and right is not None:
            return left / right
    return None


def _immediate_calls(node: ast.AST) -> Iterator[ast.Call]:
    """A deferred callback or conditional branch is not an observed process launch."""
    pending = [node]
    while pending:
        current = pending.pop()
        if isinstance(
            current,
            (
                ast.Lambda,
                ast.IfExp,
                ast.BoolOp,
                ast.comprehension,
                ast.ListComp,
                ast.SetComp,
                ast.DictComp,
                ast.GeneratorExp,
            ),
        ):
            continue
        if isinstance(current, ast.Call):
            yield current
        pending.extend(ast.iter_child_nodes(current))


def _uses_native_subprocess(tree: ast.Module) -> bool:
    native = {"sys", "subprocess"}
    imported = {
        alias.name
        for stmt in tree.body
        if isinstance(stmt, ast.Import)
        for alias in stmt.names
        if alias.asname is None
    }
    if not native <= imported:
        return False
    # Admit ordinary stdlib integration tests. Unit tests using mocks need another receipt.
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module in {"mock", "unittest.mock"}:
            return False
        if isinstance(node, ast.alias) and (
            node.name in {"mock", "unittest.mock"} or node.asname in native
        ):
            return False
        if (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, (ast.Store, ast.Del))
            and node.id in native
        ):
            return False
        if (
            isinstance(node, ast.Attribute)
            and isinstance(node.ctx, (ast.Store, ast.Del))
            and isinstance(node.value, ast.Name)
            and node.value.id in native
        ):
            return False
    return True


def _bindings(method: ast.FunctionDef | ast.Module) -> Counter[str] | None:
    bindings: Counter[str] = Counter()
    for node in ast.walk(method):
        if isinstance(node, (ast.Yield, ast.YieldFrom)) and isinstance(method, ast.FunctionDef):
            return None
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            bindings[node.id] += 1
        elif isinstance(node, ast.arg):
            bindings[node.arg] += 1
        elif isinstance(node, ast.alias):
            bindings[node.asname or node.name.split(".")[0]] += 1
        elif isinstance(node, (ast.ClassDef, ast.AsyncFunctionDef, ast.FunctionDef)):
            bindings[node.name] += 1
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            bindings[node.name] += 1
    return bindings


def _interpreter(expr: ast.expr, aliases: set[str]) -> bool:
    if isinstance(expr, ast.Name):
        return expr.id in aliases
    return (
        isinstance(expr, ast.Attribute)
        and expr.attr == "executable"
        and isinstance(expr.value, ast.Name)
        and expr.value.id == "sys"
    )


def _resolved_base(node: ast.expr) -> ast.expr:
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "resolve"
        and not node.args
        and not node.keywords
    ):
        return node.func.value
    return node


def _sibling_script(node: ast.expr, test_path: str) -> PurePosixPath | None:
    """Resolve only Path(__file__).with_name(<literal sibling>), without executing code."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "str"
        and len(node.args) == 1
        and not node.keywords
    ):
        node = node.args[0]
    node = _resolved_base(node)
    if not (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "with_name"
        and not node.keywords
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Constant)
        and isinstance(name := node.args[0].value, str)
        and name.endswith(".py")
        and not any(char in name for char in "/\\:\x00")
    ):
        return None
    base = _resolved_base(node.func.value)
    if (
        isinstance(base, ast.Call)
        and isinstance(base.func, ast.Name)
        and base.func.id == "Path"
        and not base.keywords
        and len(base.args) == 1
        and isinstance(base.args[0], ast.Name)
        and base.args[0].id == "__file__"
    ):
        return (PurePosixPath("/") / test_path).with_name(name)
    return None


def _reflects_on_bindings(method: ast.FunctionDef) -> bool:
    # A local list can escape without a syntactic read of its name.
    return any(
        (isinstance(node, ast.Name) and node.id in {"vars", "locals", "eval", "exec"})
        or (isinstance(node, ast.Attribute) and node.attr in {"f_locals", "_getframe"})
        for node in ast.walk(method)
    )


def _list_tail_receiver(statement: ast.AST) -> ast.Name | None:
    """Recognize only a direct append to a local list or an extension by a literal sequence."""
    if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
        return None
    call = statement.value
    if (
        not isinstance(call.func, ast.Attribute)
        or not isinstance(call.func.value, ast.Name)
        or call.keywords
        or len(call.args) != 1
        or isinstance(call.args[0], ast.Starred)
    ):
        return None
    if call.func.attr == "append" or (
        call.func.attr == "extend" and isinstance(call.args[0], (ast.List, ast.Tuple))
    ):
        return call.func.value
    return None


def _command_prefixes(
    method: ast.FunctionDef, bindings: Counter[str]
) -> dict[ast.expr, list[ast.expr]]:
    """Index local command lists with a fixed prefix and append-only literal tails."""
    appends = Counter(
        node.target.id
        for node in ast.walk(method)
        if isinstance(node, ast.AugAssign)
        and isinstance(node.op, ast.Add)
        and isinstance(node.target, ast.Name)
        and isinstance(node.value, ast.List)
    )
    prefixes = {
        target.id: stmt.value
        for stmt in method.body
        if isinstance(stmt, ast.Assign)
        and isinstance(stmt.value, ast.List)
        and len(stmt.value.elts) >= 2
        and len(stmt.targets) == 1
        and isinstance(target := stmt.targets[0], ast.Name)
        and bindings[target.id] == 1 + appends[target.id]
    }
    if not prefixes or _reflects_on_bindings(method):
        return {}
    uses: dict[ast.Name, ast.expr] = {
        node.left: node
        for node in ast.walk(method)
        if isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Add)
        and isinstance(node.left, ast.Name)
        and node.left.id in prefixes
        and node.lineno > prefixes[node.left.id].lineno
        and isinstance(node.right, ast.List)
    }
    uses.update(
        {
            arg: arg
            for node in ast.walk(method)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "subprocess"
            and node.func.attr in {"run", "Popen", "check_call", "check_output"}
            and node.args
            and isinstance(arg := node.args[0], ast.Name)
            and arg.id in prefixes
            and node.lineno > prefixes[arg.id].lineno
        }
    )
    diagnostics = _launch_diagnostics(method, uses)
    # Exempt the receiver alone. Reads in the argument (including nested mutations)
    # still invalidate the whole prefix, as do aliases and reassignments.
    receivers = {
        receiver
        for node in ast.walk(method)
        if (receiver := _list_tail_receiver(node))
        and receiver.id in prefixes
        and receiver.lineno > prefixes[receiver.id].lineno
    }
    for node in ast.walk(method):
        if (
            isinstance(node, ast.Name)
            and isinstance(node.ctx, ast.Load)
            and node not in uses
            and node not in diagnostics
            and node not in receivers
        ):
            prefixes.pop(node.id, None)
    # Do not allow a list to be passed to another helper, indexed, or rebound.
    return {expr: prefixes[name.id].elts for name, expr in uses.items() if name.id in prefixes}


def _launch_diagnostics(method: ast.FunctionDef, uses: dict[ast.Name, ast.expr]) -> set[ast.Name]:
    """A subsequent top-level unittest failure message cannot change an earlier launch."""
    if not uses:
        return set()
    last_use = max(name.lineno for name in uses)
    return {
        entry
        for statement in method.body
        if statement.lineno > last_use
        and isinstance(statement, ast.Expr)
        and isinstance(call := statement.value, ast.Call)
        and isinstance(call.func, ast.Attribute)
        and isinstance(call.func.value, ast.Name)
        and call.func.value.id == "self"
        and call.func.attr == "assertEqual"
        and len(call.args) == 3
        and isinstance(call.args[2], ast.Tuple)
        for entry in call.args[2].elts
        if isinstance(entry, ast.Name)
    }


def _returned_prefix(
    method: ast.FunctionDef, *, observed: bool = False, list_shadowed: bool = False
) -> list[ast.expr] | None:
    """Accept one fresh list, optional literal list extensions and one final return."""
    if not isinstance(last := method.body[-1], ast.Return) or _reflects_on_bindings(method):
        return None
    if len(method.body) == 1 and isinstance(last.value, (ast.List, ast.Tuple)):
        return last.value.elts
    returned = last.value
    if isinstance(returned, ast.BinOp):
        # A tuple of positional arguments can only add a tail to this fresh list.
        # Require matching native launch records even when the prefix is literal.
        suffix = returned.right
        rest = method.args.vararg
        if not (
            observed
            and not list_shadowed
            and isinstance(returned.op, ast.Add)
            and isinstance(suffix, ast.Call)
            and isinstance(suffix.func, ast.Name)
            and suffix.func.id == "list"
            and not suffix.keywords
            and len(suffix.args) == 1
            and isinstance(suffix.args[0], ast.Name)
            and rest is not None
            and suffix.args[0].id == rest.arg
            and not any(
                isinstance(node, ast.Name)
                and node.id == rest.arg
                and not isinstance(node.ctx, ast.Load)
                for node in ast.walk(method)
            )
        ):
            return None
        returned = returned.left
    first = method.body[0]
    if not (
        isinstance(returned, ast.Name)
        and isinstance(first, ast.Assign)
        and len(first.targets) == 1
        and isinstance(first.targets[0], ast.Name)
        and first.targets[0].id == returned.id
        and isinstance(first.value, ast.List)
    ):
        return None
    name = returned.id
    receivers = set()
    for statement in method.body[1:-1]:
        if isinstance(statement, ast.If) and not statement.orelse and len(statement.body) == 1:
            statement = statement.body[0]
        elif isinstance(statement, ast.For):
            # A **kwargs loop may add a suffix but neither target may rebind the command.
            iterator = statement.iter
            if not (
                method.args.kwarg
                and isinstance(iterator, ast.Call)
                and not iterator.args
                and not iterator.keywords
                and isinstance(iterator.func, ast.Attribute)
                and iterator.func.attr == "items"
                and isinstance(iterator.func.value, ast.Name)
                and iterator.func.value.id == method.args.kwarg.arg
                and isinstance(statement.target, ast.Tuple)
                and len(statement.target.elts) == 2
                and all(isinstance(t, ast.Name) and t.id != name for t in statement.target.elts)
                and not statement.orelse
                and len(statement.body) == 1
            ):
                return None
            statement = statement.body[0]
        receiver = _list_tail_receiver(statement)
        if receiver and receiver.id == name:
            receivers.add(receiver)
            continue
        if not (
            isinstance(statement, ast.AugAssign)
            and isinstance(statement.target, ast.Name)
            and statement.target.id == name
            and isinstance(statement.op, ast.Add)
            and isinstance(statement.value, ast.List)
        ):
            return None
    if any(
        isinstance(node, ast.NamedExpr)
        or (
            isinstance(node, ast.Name)
            and node.id == name
            and isinstance(node.ctx, ast.Load)
            and node is not returned
            and node not in receivers
        )
        for node in ast.walk(method)
    ):
        return None
    return first.value.elts


def _argv_builders(
    tree: ast.Module,
    methods: dict[str, ast.FunctionDef],
    defined: Counter[str],
    protected: set[str],
    witnessed: bool,
) -> dict[str, list[ast.expr]]:
    """Only inline a fresh, unconditional argv literal from an unmodified instance method."""
    candidates = {}
    list_shadowed = bool(defined["list"] or defined["*"])
    for name, method in methods.items():
        positional = method.args.posonlyargs + method.args.args
        if (
            method.decorator_list
            or not positional
            or positional[0].arg != "self"
            or not (
                prefix := _returned_prefix(method, observed=witnessed, list_shadowed=list_shadowed)
            )
            or len(prefix) < 2
        ):
            continue
        bindings = _bindings(method)
        # Function-local bindings (e.g. "args" inside self.args) do not replace the method.
        if (
            bindings
            and defined[name] == bindings[name]
            and bindings["self"] == 1
            and protected.isdisjoint(bindings)
        ):
            candidates[name] = prefix
    if not candidates:
        return {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load):
            candidates.pop(node.attr, None)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"setattr", "delattr"}
        ):
            return {}
    return candidates


def _fixture_prefixes(
    tree: ast.Module,
    owner: ast.ClassDef,
    defined: Counter[str],
    protected: set[str],
) -> dict[ast.expr, list[ast.expr]]:
    """Only fresh setUp lists used exclusively as the left side of list addition."""
    if len(owner.bases) != 1 or owner.keywords or defined["unittest"] != 1:
        return {}
    base = owner.bases[0]
    if not (
        isinstance(base, ast.Attribute)
        and base.attr == "TestCase"
        and isinstance(base.value, ast.Name)
        and base.value.id == "unittest"
        and any(
            isinstance(s, ast.Import)
            and any(a.name == "unittest" and not a.asname for a in s.names)
            for s in tree.body
        )
    ):
        return {}
    setups = [s for s in owner.body if isinstance(s, ast.FunctionDef) and s.name == "setUp"]
    if len(setups) != 1 or defined["setUp"] != 1:
        return {}
    setup = setups[0]
    bindings = _bindings(setup)
    if (
        not bindings
        or bindings["self"] != 1
        or setup.decorator_list
        or not protected.isdisjoint(bindings)
        or any(not isinstance(s, (ast.Expr, ast.Assign)) for s in setup.body)
    ):
        return {}
    fields = {
        target.attr: (target, statement.value.elts)
        for statement in setup.body
        if isinstance(statement, ast.Assign)
        and len(statement.targets) == 1
        and isinstance(target := statement.targets[0], ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == "self"
        and isinstance(statement.value, ast.List)
        and len(statement.value.elts) >= 2
    }
    if not fields:
        return {}
    reads = {
        node.left: node
        for node in ast.walk(owner)
        if isinstance(node, ast.BinOp)
        and isinstance(node.op, ast.Add)
        and isinstance(node.left, ast.Attribute)
        and node.left.attr in fields
        and isinstance(node.left.value, ast.Name)
        and node.left.value.id == "self"
        and isinstance(node.right, ast.List)
    }
    attributes = {node.value for node in ast.walk(owner) if isinstance(node, ast.Attribute)}
    if any(
        isinstance(node, ast.Name) and node.id == "self" and node not in attributes
        for node in ast.walk(owner)
    ):
        return {}
    hooks = {"__dict__", "__getattribute__", "__setattr__", "__delattr__", "__class__"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if node.attr in hooks or (node.attr == "setUp" and not isinstance(node.ctx, ast.Load)):
                return {}
            if node.attr in fields and node is not fields[node.attr][0] and node not in reads:
                fields.pop(node.attr)
        elif isinstance(node, ast.Name) and node.id in {
            "getattr",
            "setattr",
            "delattr",
            "vars",
            "exec",
            "eval",
        }:
            return {}
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            node.name in fields or node.name in hooks
        ):
            return {}
    return {expr: fields[left.attr][1] for left, expr in reads.items() if left.attr in fields}


def _launch_args(
    expr: ast.expr,
    prefixes: dict[ast.expr, list[ast.expr]],
    builders: dict[str, list[ast.expr]],
) -> list[ast.expr]:
    if isinstance(expr, (ast.List, ast.Tuple)):
        return expr.elts
    if (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and isinstance(expr.func.value, ast.Name)
        and expr.func.value.id == "self"
    ):
        return builders.get(expr.func.attr, [])
    return prefixes.get(expr, [])


def _matches_entry(
    args: list[ast.expr], variables: dict[str, PurePosixPath], entry: str, witnessed: bool
) -> bool:
    # Only a literal -B is safe to skip. An unknown expression may switch the entry.
    index = 2 if isinstance(args[1], ast.Constant) and args[1].value == "-B" else 1
    if index >= len(args):
        return False
    argument = args[index]
    path = _path(argument, variables)
    if path is not None:
        return path in {PurePosixPath(entry), PurePosixPath("/") / entry}
    return witnessed and isinstance(
        argument, (ast.Name, ast.Call, ast.BinOp, ast.Attribute, ast.Subscript)
    )


def _test_body(method: ast.FunctionDef, native_tempfile: bool) -> Iterator[ast.stmt]:
    """Follow a single unconditional stdlib scratch-directory scope, never arbitrary contexts."""
    statements = method.body
    if native_tempfile and len(method.body) == 1 and isinstance(scope := method.body[0], ast.With):
        if len(scope.items) == 1:
            manager = scope.items[0].context_expr
            if (
                isinstance(manager, ast.Call)
                and isinstance(manager.func, ast.Attribute)
                and manager.func.attr == "TemporaryDirectory"
                and isinstance(manager.func.value, ast.Name)
                and manager.func.value.id == "tempfile"
            ):
                statements = scope.body
    for statement in statements:
        yield statement
        # A successful test can return before the following assertion or second launch.
        # A nested helper's own return never exits the enclosing test.
        if not isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and any(
            isinstance(node, ast.Return) for node in ast.walk(statement)
        ):
            return


def _stable_methods(tree: ast.Module, owner: ast.ClassDef) -> dict[str, ast.FunctionDef]:
    """Only follow self.method calls that still refer to the analyzed definition."""
    functions = [node for node in owner.body if isinstance(node, ast.FunctionDef)]
    counts = Counter(node.name for node in functions)
    methods = {node.name: node for node in functions if counts[node.name] == 1}
    for statement in owner.body:
        if isinstance(statement, ast.FunctionDef):
            continue
        for node in ast.walk(statement):
            if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
                methods.pop(node.id, None)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and not isinstance(node.ctx, ast.Load):
            methods.pop(node.attr, None)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"setattr", "delattr"}
        ):
            if len(node.args) < 2 or not isinstance(node.args[1], ast.Constant):
                return {}
            if isinstance(name := node.args[1].value, str):
                methods.pop(name, None)
    return methods


class UnittestIndex:
    """Resolve a single receipt once across multiple preflight probes."""

    def __init__(self, action: Mapping[str, Any], log: str) -> None:
        paths = action.get("closed_input_paths") or []
        self.names = _method_index(paths, log.encode("utf-8", "replace"))
        self.analyze = lru_cache(maxsize=2)(_class_launches)


def unittest_witness(
    entry: str,
    path: str,
    name: str,
    source: str,
    output: str | UnittestIndex,
    action: Mapping[str, Any],
    *,
    proof: LaunchProof | None = None,
) -> tuple[str, int] | None:
    index = UnittestIndex(action, output) if isinstance(output, str) else output
    canonical = index.names.get((path, name))
    if not canonical:
        return None
    return _witness(entry, path, canonical, source, action, index.analyze, proof)


def _witness(
    entry: str,
    path: str,
    canonical: str,
    source: str,
    action: Mapping[str, Any],
    analyze: Callable[[str, str, str, str, bool], Callable[[str], int] | None],
    proof: LaunchProof | None,
) -> tuple[str, int] | None:
    closed = action.get("closed_input_paths") or []
    if _unittest_args(action) is None or entry not in closed or path not in closed:
        return None
    short = canonical.rsplit(".", 1)[-1]
    owner = canonical.split(".")[-2]
    lookup = analyze(entry, path, source, owner, False)
    count = lookup(short) if lookup else 0
    # Runtime evidence can resolve a dynamic entry, never replace a reachable,
    # unmocked launch and business assertion in this same test.
    if proof and (actual := proof.count(entry, canonical)):
        if actual > count:
            observed = analyze(entry, path, source, owner, True)
            if observed:
                count = max(count, observed(short))
        count = min(count, actual)
    return (entry, count) if count else None


def _class_launches(
    entry: str, path: str, source: str, owner: str, witnessed: bool = False
) -> Callable[[str], int] | None:
    """Only the syntax analysis is reusable, never a verdict or receipt."""
    try:
        tree = ast.parse(source)
    except (ValueError, SyntaxError, RecursionError):
        return None
    if not _uses_native_subprocess(tree):
        return None
    defined = _bindings(tree)
    if not defined:
        return None
    helpers = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and defined[node.name] == 1
    }
    interpreters: set[str] = set()
    variables = {"__file__": PurePosixPath("/") / path}
    pathlib_import = (
        defined["Path"] == 1
        and not defined["__file__"]
        and not defined["str"]
        and any(
            isinstance(stmt, ast.ImportFrom)
            and not stmt.level
            and stmt.module == "pathlib"
            and any(v.name == "Path" and not v.asname for v in stmt.names)
            for stmt in tree.body
        )
    )
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            var = statement.targets[0]
            if not isinstance(var, ast.Name) or defined[var.id] != 1:
                continue
            if _interpreter(statement.value, interpreters):
                interpreters.add(var.id)
            elif (value := _path(statement.value, variables)) is not None:
                variables[var.id] = value
            elif pathlib_import and (sibling := _sibling_script(statement.value, path)):
                variables[var.id] = sibling
    classes = [s for s in tree.body if isinstance(s, ast.ClassDef) and s.name == owner]
    if len(classes) != 1 or classes[0].decorator_list:
        return None
    methods = _stable_methods(tree, classes[0])
    counts: dict[ast.FunctionDef, int] = {}
    protected = {"subprocess", "sys", "str", "Path", *variables, *interpreters}
    builders = _argv_builders(tree, methods, defined, protected, witnessed)
    fixtures = _fixture_prefixes(tree, classes[0], defined, protected)
    native_tempfile = (
        defined["tempfile"] == 1
        and any(
            isinstance(stmt, ast.Import)
            and any(a.name == "tempfile" and not a.asname for a in stmt.names)
            for stmt in tree.body
        )
        and not any(
            isinstance(node, ast.Attribute)
            and node.attr == "TemporaryDirectory"
            and not isinstance(node.ctx, ast.Load)
            for node in ast.walk(tree)
        )
    )

    def launches(method: ast.FunctionDef, visiting: set[ast.FunctionDef]) -> int:
        if method in counts:
            return counts[method]
        if method in visiting or method.decorator_list or len(visiting) >= 16:
            return 0
        bindings = _bindings(method)
        if bindings is None or not protected.isdisjoint(bindings):
            return 0
        local: dict[str, ast.FunctionDef] = {}
        prefixes = _command_prefixes(method, bindings)
        params = method.args.posonlyargs + method.args.args
        bound = (
            methods.get(method.name) is method
            and params
            and params[0].arg == "self"
            and bindings["self"] == 1
        )
        total = 0
        if bound:
            prefixes.update(fixtures)
        for stmt in _test_body(method, native_tempfile):
            if isinstance(stmt, ast.FunctionDef):
                # A declaration, callback, or rebound name proves no process launch.
                if bindings[stmt.name] == 1:
                    local[stmt.name] = stmt
                continue
            if not isinstance(stmt, (ast.Expr, ast.Assign, ast.Return, ast.Assert)):
                continue
            for call in _immediate_calls(stmt):
                if isinstance(call.func, ast.Name):
                    target = call.func.id
                    helper = local.get(target) if target in bindings else helpers.get(target)
                    if helper is not None:
                        total += launches(helper, visiting | {method})
                    continue
                if not isinstance(call.func, ast.Attribute):
                    continue
                func = call.func
                if isinstance(func.value, ast.Name) and func.value.id == "self":
                    if bound and func.attr in methods:
                        total += launches(methods[func.attr], visiting | {method})
                elif (
                    isinstance(func.value, ast.Name)
                    and func.value.id == "subprocess"
                    and func.attr in {"run", "Popen", "check_call", "check_output"}
                    and call.args
                    and len(args := _launch_args(call.args[0], prefixes, builders if bound else {}))
                    > 1
                    and _interpreter(args[0], interpreters)
                    and _matches_entry(args, variables, entry, witnessed)
                    and not any(k.arg in {None, "shell", "executable"} for k in call.keywords)
                ):
                    total += 1
        counts[method] = min(2, total)
        return counts[method]

    def lookup(short: str) -> int:
        if short not in methods or not any(
            isinstance(stmt, ast.Assert)
            or isinstance(stmt, ast.Expr)
            and isinstance(stmt.value, ast.Call)
            and isinstance(stmt.value.func, ast.Attribute)
            and stmt.value.func.attr.startswith("assert")
            for stmt in _test_body(methods[short], native_tempfile)
        ):
            return 0
        counts.clear()
        return launches(methods[short], set())

    return lookup


def _verbose_unittest(action: Mapping[str, Any]) -> bool:
    args = _unittest_args(action)
    return args is not None and any(arg == "--verbose" or re.fullmatch("-v+", arg) for arg in args)


def _executed_methods(paths: Sequence[str], log: bytes) -> Iterator[tuple[str, str]]:
    modules: dict[str, list[str]] = {}
    for path in paths:
        file = PurePosixPath(path)
        if file.suffix == ".py":
            modules.setdefault(file.stem, []).append(path)
    for full in passing_unittest_spans(log):
        candidates = modules.get(full.rsplit(".", 3)[-3], [])
        if len(candidates) == 1:
            yield candidates[0], full


def _method_index(paths: Sequence[str], log: bytes) -> dict[tuple[str, str], str | None]:
    """Index the full receipt, not the small list of suggestions sent to the model."""
    names: dict[tuple[str, str], str | None] = {}
    for path, full in _executed_methods(paths, log):
        parts = full.rsplit(".", 3)
        module, cls, method = parts[-3:]
        for alias in {full, method, f"{cls}.{method}", f"{module}.{method}", ".".join(parts[-3:])}:
            key = path, alias
            names[key] = full if names.get(key, full) == full else None
    return names


def _bind_methods(
    report: VerificationReport, indexes: dict[str, dict[tuple[str, str], str | None]]
) -> VerificationReport:
    """Resolve aliases before either user-outcome or distinct behavior evidence is counted."""
    if not indexes:
        return report
    items = list(report.acceptance_items)
    errors: list[str] = []
    for index, item in enumerate(items):
        scenario = item.scenario
        if item.status != "passed" or not scenario:
            continue
        assertions = list(scenario.assertions)
        for position, ref in enumerate(assertions):
            if not ref.test_path or not ref.test_name or ref.process_id not in indexes:
                continue
            full = indexes[ref.process_id].get((ref.test_path, ref.test_name))
            if not full:
                error = (
                    f"{ref.test_name[:160]!r} does not identify one passing unittest in "
                    f"{ref.test_path[:160]!r} for this receipt. Cite the exact executed "
                    "module.Class.method from its complete verbose output."
                )
                errors.append(error)
                items[index] = item.model_copy(update={"status": "blocked", "evidence": error})
                break
            assertions[position] = ref.model_copy(update={"test_name": full})
        else:
            if assertions != scenario.assertions:
                items[index] = item.model_copy(
                    update={"scenario": scenario.model_copy(update={"assertions": assertions})}
                )
    if not errors:
        return report.model_copy(update={"acceptance_items": items})
    return report.model_copy(
        update={
            "acceptance_items": items,
            "status": "failed" if report.status == "failed" else "blocked",
            "summary": (report.summary + "\n" + " ".join(dict.fromkeys(errors)))[:32768],
            "user_answer": None,
        }
    )


async def command_evidence(
    queries: CommandReceipts,
    store: SnapshotWriter | None,
    entry: str | None,
    report: VerificationReport,
    records: list[Process],
    actions: dict[str, dict[str, Any]],
) -> tuple[VerificationReport, Witnesses]:
    verbose = {
        ref.process_id
        for item in report.acceptance_items
        if item.status == "passed" and item.scenario
        for ref in item.scenario.assertions
        if ref.test_path and _verbose_unittest(actions.get(ref.process_id, {}))
    }
    indexes: dict[str, dict[tuple[str, str], str | None]] = {pid: {} for pid in verbose}
    if store is None:
        return _bind_methods(report, indexes), {}
    refs = {
        (ref.process_id, ref.test_path, ref.test_name)
        for item in report.acceptance_items
        if item.status == "passed" and item.scenario
        for ref in item.scenario.assertions
        if entry
        and ref.test_path
        and ref.test_name
        and entry in item.dependency_paths
        and ref.test_path in item.dependency_paths
        and ref.process_id in item.process_ids
        and ref.process_id in actions
        and entry in (actions[ref.process_id].get("closed_input_paths") or [])
        and ref.test_path in (actions[ref.process_id].get("closed_input_paths") or [])
    }
    if not refs and not verbose:
        return report, {}
    native_ids = {pid for pid, _, _ in refs}
    wanted = {
        p.id: p for p in records if (p.id in native_ids or p.id in verbose) and p.stderr_artifact_id
    }
    metadata = await queries.command_test_inputs(frozenset(wanted))
    launches: dict[str, LaunchProof] = {}
    for pid, (_, log) in metadata.items():
        origin, process = log.get("origin", {}), wanted[pid]
        if (
            log.get("status") != "ready"
            or log.get("id") != process.stderr_artifact_id
            or origin.get("kind") != "process"
            or origin.get("process_id") != process.id
            or origin.get("run_id") != process.run_id
            or origin.get("stream") != "stderr"
            or origin.get("complete") is not True
        ):
            continue
        try:
            data = await asyncio.to_thread(store.blobs.read, log["digest"], log["byte_length"])
        except (OSError, ValueError, ServiceError):
            continue
        indexes[pid] = await asyncio.to_thread(
            _method_index, actions[pid].get("closed_input_paths") or [], data
        )
        if pid in native_ids:
            if proof := launch_proof(process, log["digest"], origin, actions[pid]):
                launches[pid] = proof
    report = _bind_methods(report, {pid: indexes[pid] for pid in verbose})
    if not entry:
        return report, {}
    results: Witnesses = {}
    files: dict[tuple[str, str], str] = {}
    # Keep only the latest static and witnessed analyses within this validation.
    analyze = lru_cache(maxsize=2 if launches else 1)(_class_launches)
    for pid, path, name in sorted(refs, key=lambda ref: (ref[1], ref[2], ref[0])):
        snapshot = actions[pid].get("before_snapshot_id")
        canonical = indexes.get(pid, {}).get((path, name))
        if (
            not canonical
            or (pid, path, canonical) in results
            or not isinstance(snapshot, str)
            or snapshot != actions[pid].get("after_snapshot_id")
        ):
            continue
        if (snapshot, path) not in files:
            try:
                raw = await asyncio.to_thread(
                    store.read_file, SnapshotBlob.model_validate(metadata[pid][0]), path
                )
                files[snapshot, path] = raw.decode("utf-8-sig")
            except (OSError, ValueError, ServiceError):
                continue
        if witness := await asyncio.to_thread(
            _witness,
            entry,
            path,
            canonical,
            files[snapshot, path],
            actions[pid],
            analyze,
            launches.get(pid),
        ):
            results[pid, path, canonical if pid in verbose else name] = witness
    return report, results
