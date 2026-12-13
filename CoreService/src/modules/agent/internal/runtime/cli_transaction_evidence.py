"""Read a real unittest run's CLI scenario from its owned snapshot and passing test output."""

import ast
import asyncio
import re
from collections.abc import Iterator, Mapping, Sequence
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any

from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.processes import Process
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.contracts.api.snapshots import SnapshotWriter
from zeekagent.modules.storage.api.report_receipts import ReportReceiptQueries

_ENTRY = re.compile(
    r"(?<![A-Za-z0-9_])(?:CLI|command[- ]line (?:tool|program|utility))"
    r"\s+(?:(?:in|named)\s+)?[\x60'\"]?([A-Za-z0-9_-]+\.py)(?![\w./\\-])",
    re.I,
)
_UI = re.compile(
    r"\b(?:browser|webpage|HTML|desktop UI|front[- ]end|web UI)\b|\u6d4f\u89c8\u5668"
    r"|\u7f51\u9875|\u56fe\u5f62\u754c\u9762",
    re.I,
)
_RESULT = re.compile(r"^(?P<name>test_\w+) \((?P<owner>[\w.]+)\) \.\.\. ok\s*$", re.M)
# unittest emits the optional short description on a separate line. Only the
# candidate catalog uses it. The native CLI witness still requires its own proof.
_DESCRIBED = re.compile(
    r"^(test_\w+ \([\w.]+\))\r*\n(?!test_\w+ \()[^\r\n]{1,1024} \.\.\. ok\r*$", re.M
)
Witnesses = dict[tuple[str, str, str], tuple[str, int]]


def assigned_cli_entry(sources: Sequence[AssignedOutcome]) -> str | None:
    if any(_UI.search(item.text) for item in sources):
        return None
    entries = {match[1] for item in sources for match in _ENTRY.finditer(item.text)}
    return entries.pop() if len(entries) == 1 else None


def observed_unittests(
    action: Mapping[str, Any], receipt: Mapping[str, Any], tests: list[str]
) -> list[dict[str, str]]:
    """Offer copyable candidates, never infer coverage from a test name or output."""
    argv = action.get("argv") or []
    pid, log = receipt.get("id"), receipt.get("stderr")
    if (
        len(argv) < 3
        or argv[1:3] != ["-m", "unittest"]
        or not re.fullmatch(
            r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?", PureWindowsPath(argv[0]).name, re.I
        )
        or action.get("tool") != "run_validation"
        or action.get("execution_scope") != "readonly_snapshot"
        or receipt.get("exit_code") != 0
        or receipt.get("stderr_truncated")
        or not isinstance(pid, str)
        or not isinstance(log, str)
    ):
        return []
    sources: dict[str, list[str]] = {}
    for path in tests:
        file = PurePosixPath(path)
        if file.suffix == ".py":
            sources.setdefault(file.stem, []).append(path)
    result = []
    for match in _RESULT.finditer(_DESCRIBED.sub(r"\1 ... ok", log)):
        name = match["owner"]
        parts = name.split(".")
        if len(parts) < 3 or parts[-1] != match["name"] or len(name) > 256:
            continue
        paths = sources.get(parts[-3], [])
        if len(paths) == 1 and len(paths[0]) <= 256:
            result.append({"process_id": pid, "test_path": paths[0], "test_name": name})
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


def unittest_witness(
    entry: str, path: str, name: str, source: str, output: str, action: Mapping[str, Any]
) -> tuple[str, int] | None:
    argv = action.get("argv") or []
    closed = action.get("closed_input_paths") or []
    if (
        len(argv) < 3
        or not re.fullmatch(
            r"python(?:\d+(?:\.\d+)*)?(?:\.exe)?", PureWindowsPath(argv[0]).name, re.I
        )
        or argv[1:3] != ["-m", "unittest"]
        or action.get("tool") != "run_validation"
        or action.get("execution_scope") != "readonly_snapshot"
        or entry not in closed
        or path not in closed
    ):
        return None
    stem = PurePosixPath(path).stem
    short = name.rsplit(".", 1)[-1]
    owners = {
        m["owner"]
        for m in _RESULT.finditer(output)
        if m["name"] == short
        and len(m["owner"].split(".")) >= 3
        and m["owner"].split(".")[-3] == stem
        and m["owner"].split(".")[-1] == short
        and name in {short, m["owner"], ".".join(m["owner"].split(".")[-2:])}
    }
    if (
        len(owners) != 1
        or sum(PurePosixPath(p).name == PurePosixPath(path).name for p in closed) != 1
    ):
        return None
    owner = owners.pop().split(".")[-2]
    try:
        tree = ast.parse(source)
    except (ValueError, SyntaxError, RecursionError):
        return None
    if not _uses_native_subprocess(tree):
        return None
    variables = {"__file__": PurePosixPath("/") / path}
    for statement in tree.body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            var = statement.targets[0]
            if (
                isinstance(var, ast.Name)
                and (value := _path(statement.value, variables)) is not None
            ):
                variables[var.id] = value
    classes = [s for s in tree.body if isinstance(s, ast.ClassDef) and s.name == owner]
    if len(classes) != 1 or classes[0].decorator_list:
        return None
    methods = {m.name: m for m in classes[0].body if isinstance(m, ast.FunctionDef)}
    if short not in methods:
        return None
    counts: dict[str, int] = {}

    def launches(method: str, visiting: set[str]) -> int:
        if method in counts:
            return counts[method]
        if method in visiting or method not in methods or methods[method].decorator_list:
            return 0
        total = 0
        for stmt in methods[method].body:
            if not isinstance(stmt, (ast.Expr, ast.Assign, ast.Return, ast.Assert)):
                continue
            for call in _immediate_calls(stmt):
                if not isinstance(call.func, ast.Attribute):
                    continue
                func = call.func
                if isinstance(func.value, ast.Name) and func.value.id == "self":
                    total += launches(func.attr, visiting | {method})
                elif (
                    isinstance(func.value, ast.Name)
                    and func.value.id == "subprocess"
                    and func.attr in {"run", "Popen", "check_call", "check_output"}
                    and call.args
                    and isinstance(call.args[0], (ast.List, ast.Tuple))
                    and len(args := call.args[0].elts) > 1
                    and isinstance(args[0], ast.Attribute)
                    and args[0].attr == "executable"
                    and isinstance(args[0].value, ast.Name)
                    and args[0].value.id == "sys"
                    and _path(args[1], variables)
                    in {PurePosixPath(entry), PurePosixPath("/") / entry}
                    and not any(k.arg in {"shell", "executable"} for k in call.keywords)
                ):
                    total += 1
            if isinstance(stmt, ast.Return):
                break
        counts[method] = min(2, total)
        return counts[method]

    if not any(
        isinstance(stmt, ast.Assert)
        or isinstance(stmt, ast.Expr)
        and isinstance(stmt.value, ast.Call)
        and isinstance(stmt.value.func, ast.Attribute)
        and stmt.value.func.attr.startswith("assert")
        for stmt in methods[short].body
    ):
        return None
    count = launches(short, set())
    return (entry, count) if count else None


async def cli_witnesses(
    queries: ReportReceiptQueries,
    store: SnapshotWriter | None,
    entry: str | None,
    report: VerificationReport,
    records: list[Process],
    actions: dict[str, dict[str, Any]],
) -> Witnesses:
    if not entry or store is None:
        return {}
    refs = {
        (ref.process_id, ref.test_path, ref.test_name)
        for item in report.acceptance_items
        if item.status == "passed" and item.scenario
        for ref in item.scenario.assertions
        if ref.test_path
        and ref.test_name
        and entry in item.dependency_paths
        and ref.test_path in item.dependency_paths
        and ref.process_id in item.process_ids
        and ref.process_id in actions
        and entry in (actions[ref.process_id].get("closed_input_paths") or [])
        and ref.test_path in (actions[ref.process_id].get("closed_input_paths") or [])
    }
    if not refs:
        return {}
    ids = {pid for pid, _, _ in refs}
    wanted = {p.id: p for p in records if p.id in ids and p.stderr_artifact_id}
    metadata = await queries.command_test_inputs(frozenset(wanted))
    output: dict[str, str] = {}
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
        output[process.id] = "\n".join(
            m[0] for m in _RESULT.finditer(data.decode("utf-8", "replace"))
        )
    results: Witnesses = {}
    files: dict[tuple[str, str], str] = {}
    for pid, path, name in refs:
        snapshot = actions[pid].get("before_snapshot_id")
        if (
            pid not in output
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
            unittest_witness, entry, path, name, files[snapshot, path], output[pid], actions[pid]
        ):
            results[pid, path, name] = witness
    return results
