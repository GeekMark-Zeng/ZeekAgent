"""Derive small counterexamples from Python input operations without running project code."""

import ast
import re
from collections.abc import Iterator
from typing import Any

# Recognize a flat sequence of digit fields. Never compile a project pattern or
# evaluate a callback. Unknown flags, character classes and groups are skipped.
_FIELD = re.compile(r"\\d(?:\{([0-9]{1,2})\}|[+*])?|[ T:/_-]")
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_SCOPE = (*_FUNCTIONS, ast.ClassDef, ast.Lambda)
_MAX_PROBES = 4
Probe = dict[str, Any]


def _digits(pattern: str) -> list[str]:
    if len(pattern) > 128:
        return []
    pattern = pattern.removeprefix("^").removesuffix("$")
    value = ""
    offset = 0
    while offset < len(pattern):
        match = _FIELD.match(pattern, offset)
        if not match:
            return []
        offset = match.end()
        token = match[0]
        if token.startswith("\\"):
            value += "1" * int(match[1] or 1)
        else:
            value += token
        if len(value) > 48:
            return []
    if "1" not in value:
        return []
    return [value, value.replace("1", "\uff11", 1)]


def _block(root: ast.AST) -> Iterator[ast.AST]:
    pending = [root]
    while pending:
        node = pending.pop()
        yield node
        pending.extend(n for n in ast.iter_child_nodes(node) if not isinstance(n, _SCOPE))


def _name(expr: ast.expr) -> str:
    if isinstance(expr, ast.Name):
        return expr.id
    return expr.attr if isinstance(expr, ast.Attribute) else ""


def _integer(node: ast.expr) -> int | None:
    negative = isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub)
    if isinstance(node, ast.UnaryOp) and negative:
        node = node.operand
    if isinstance(node, ast.Constant) and type(node.value) is int and node.value.bit_length() < 54:
        return -node.value if negative else node.value
    return None


def _integer_edges(test: ast.Compare) -> list[int]:
    """Produce integer neighbors of each endpoint, including reversed comparisons."""
    if len(test.ops) != 2 or not isinstance(test.comparators[0], ast.Name):
        return []
    left, right = _integer(test.left), _integer(test.comparators[1])
    if left is None or right is None:
        return []
    first, last = test.ops
    if isinstance(first, (ast.Gt, ast.GtE)) and isinstance(last, (ast.Gt, ast.GtE)):
        left, right, first, last = right, left, last, first
    elif not (isinstance(first, (ast.Lt, ast.LtE)) and isinstance(last, (ast.Lt, ast.LtE))):
        return []
    low = left + int(isinstance(first, (ast.Lt, ast.Gt)))
    high = right - int(isinstance(last, (ast.Lt, ast.Gt)))
    return sorted({low - 1, low, high, high + 1}) if low <= high else []


def _raw_iso_inputs(call: ast.Call) -> list[str]:
    if not isinstance(call.func, ast.Attribute):
        return []
    receiver = _name(call.func.value)
    if receiver == "date":
        return ["2024-01-02", "20240102"]
    if receiver == "datetime":
        return ["2024-01-02T03:04", "2024-01-02 03:04"]
    return []


def _handles(node: ast.AST, parents: dict[ast.AST, ast.AST], errors: set[str]) -> bool:
    while node in parents:
        child, node = node, parents[node]
        if isinstance(node, _SCOPE):
            break
        if isinstance(node, ast.Try) and child in node.body:
            for handler in node.handlers:
                if any(
                    isinstance(n, ast.Raise)
                    and (n.exc is None or isinstance(n.exc, ast.Name) and n.exc.id == handler.name)
                    for n in ast.walk(handler)
                ):
                    continue
                if handler.type is None:
                    return True
                caught = {t.id for t in ast.walk(handler.type) if isinstance(t, ast.Name)}
                if caught.intersection({"Exception", "BaseException"}):
                    return True
                if "ArithmeticError" in caught:
                    caught.add("OverflowError")
                if "LookupError" in caught:
                    caught.add("KeyError")
                errors.difference_update(caught)
                if not errors:
                    return True
    return False


def _decodes_json(value: ast.expr) -> bool:
    return (
        isinstance(value, ast.Call)
        and isinstance(value.func, ast.Attribute)
        and isinstance(value.func.value, ast.Name)
        and value.func.value.id == "json"
        and value.func.attr in {"loads", "load"}
        and not value.keywords
    )


def _decoded_lookups(nodes: list[ast.AST], parents: dict[ast.AST, ast.AST]) -> Iterator[Probe]:
    """Only follow a direct access or a single local assignment. No project data is quoted."""
    assigned: dict[str, list[ast.Name]] = {}
    guarded: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            assigned.setdefault(node.id, []).append(node)
        if isinstance(node, ast.Compare):
            for op, target in zip(node.ops, node.comparators, strict=True):
                if isinstance(op, (ast.In, ast.NotIn)) and isinstance(target, ast.Name):
                    guarded.add(target.id)
    decoded = {}
    for name, writes in assigned.items():
        if len(writes) != 1 or name in guarded:
            continue
        stmt = parents[writes[0]]
        if isinstance(stmt, ast.Assign) and _decodes_json(stmt.value):
            decoded[name] = stmt.lineno
    for node in nodes:
        if not (
            isinstance(node, ast.Subscript)
            and isinstance(node.ctx, ast.Load)
            and isinstance(node.slice, ast.Constant)
            and isinstance(node.slice.value, str)
        ):
            continue
        source = node.value
        if not (
            _decodes_json(source)
            or (isinstance(source, ast.Name) and decoded.get(source.id, node.lineno) < node.lineno)
        ):
            continue
        if not _handles(node, parents, {"KeyError", "TypeError"}):
            yield {
                "kind": "decoded_shape",
                "line": node.lineno,
                "inputs": [{}, [], None],
                "check": "Valid JSON can lack required fields or have the wrong shape. "
                "Check clean rejection, rollback with no partial output and the next valid call.",
            }
            return


def _scope_probes(
    root: ast.AST, parents: dict[ast.AST, ast.AST], *, tests: bool
) -> Iterator[Probe]:
    nodes = list(_block(root))
    calls = [node for node in nodes if isinstance(node, ast.Call)]
    methods = {_name(c.func) for c in calls}
    if not tests and methods.intersection({"loads", "load"}):
        yield from _decoded_lookups(nodes, parents)
    comparisons = any(isinstance(n, ast.Compare) for n in nodes)
    returned = {
        n.value.id for n in nodes if isinstance(n, ast.Return) and isinstance(n.value, ast.Name)
    }
    closed = {
        c.func.value.id
        for c in calls
        if isinstance(c.func, ast.Attribute)
        and c.func.attr == "close"
        and isinstance(c.func.value, ast.Name)
    }
    ascii_only = {
        c.func.value.id
        for c in calls
        if isinstance(c.func, ast.Attribute)
        and c.func.attr == "isascii"
        and isinstance(c.func.value, ast.Name)
    }
    excludes_bool = {
        c.args[0].id
        for c in calls
        if _name(c.func) == "isinstance"
        and len(c.args) == 2
        and isinstance(c.args[0], ast.Name)
        and _name(c.args[1]) == "bool"
    }
    for node in nodes:
        if isinstance(node, ast.With):
            for item in node.items:
                c = item.context_expr
                if (
                    isinstance(c, ast.Call)
                    and isinstance(c.func, ast.Attribute)
                    and c.func.attr == "connect"
                    and _name(c.func.value) == "sqlite3"
                    and not (
                        isinstance(item.optional_vars, ast.Name) and item.optional_vars.id in closed
                    )
                ):
                    yield {
                        "kind": "open_connection",
                        "line": c.lineno,
                        "check": "sqlite3 connection context exits the transaction but leaves the "
                        "file open. Close on both paths before temporary directory cleanup.",
                    }
        if tests:
            continue
        if isinstance(node, ast.Try):
            for stmt in node.finalbody:
                if (
                    isinstance(stmt, ast.Expr)
                    and isinstance(stmt.value, ast.Call)
                    and isinstance(stmt.value.func, ast.Attribute)
                    and stmt.value.func.attr == "commit"
                ):
                    yield {
                        "kind": "commit_on_error",
                        "line": stmt.lineno,
                        "check": "Finally runs even on failure. Inject a failure between writes, "
                        "reopen and compare with prior state, then retry a valid operation.",
                    }
        if isinstance(node, ast.Compare) and (edges := _integer_edges(node)):
            yield {
                "kind": "range_edges",
                "line": node.lineno,
                "inputs": edges,
                "check": "Integer neighbors of both limits. Check accepted and rejected inputs "
                "through the entry point and inspect the next dependent operation.",
            }
        if not isinstance(node, ast.Call):
            continue
        name, args = _name(node.func), node.args
        if (
            name == "fromisoformat"
            and len(args) == 1
            and isinstance(args[0], ast.Name)
            and args[0].id in returned
            and not methods.intersection({"fullmatch", "strftime", "isoformat"})
            and (inputs := _raw_iso_inputs(node))
        ):
            yield {
                "kind": "raw_identity",
                "line": node.lineno,
                "inputs": inputs,
                "check": "Both parse to the same value. Check whether returning the original "
                "text produces inconsistent ordering, equality or persistence.",
            }
        digits = []
        if (
            name in {"compile", "match", "fullmatch"}
            and isinstance(node.func, ast.Attribute)
            and _name(node.func.value) == "re"
            and len(args) == (1 if name == "compile" else 2)
            and not node.keywords
            and isinstance(args[0], ast.Constant)
            and isinstance(args[0].value, str)
            and (len(args) == 1 or _name(args[1]) not in ascii_only)
        ):
            digits = _digits(args[0].value)
        elif (
            name in {"isdigit", "isdecimal", "isnumeric"}
            and isinstance(node.func, ast.Attribute)
            and _name(node.func.value) not in ascii_only
        ):
            digits = ["1", "\uff11"]
        if digits:
            yield {
                "kind": "digit_identity",
                "line": node.lineno,
                "inputs": digits,
                "check": "Unicode decimal digits match but sort differently as text. Test both "
                "spellings at entry. Reject noncanonical forms or normalize before comparison, "
                "storage and lookup according to the contract.",
            }
        if (
            name == "isinstance"
            and len(args) == 2
            and isinstance(args[0], ast.Name)
            and args[0].id not in excludes_bool
            and _name(args[1]) == "int"
        ):
            yield {
                "kind": "boolean_integer",
                "line": node.lineno,
                "inputs": [True, 1],
                "check": "Both satisfy isinstance(value, int). Check the external type contract.",
            }
        if (
            name == "float"
            and args
            and not isinstance(args[0], ast.Constant)
            and "isfinite" not in methods
            and comparisons
        ):
            yield {
                "kind": "nonfinite_range",
                "line": node.lineno,
                "inputs": ["NaN", "1e999"],
                "check": "float accepts non-finite data. NaN fails both < and >. "
                "Check rejection before mutation and a valid value at each limit.",
            }
        if (
            name == "timedelta"
            and isinstance(parents.get(node), ast.BinOp)
            and methods.intersection({"fromisoformat", "strptime", "date", "datetime"})
            and not _handles(node, parents, {"OverflowError"})
        ):
            yield {
                "kind": "date_limit",
                "line": node.lineno,
                "inputs": ["0001-01-01", "9999-12-31"],
                "check": "Date arithmetic can overflow after successful parsing. "
                "Check both endpoints and the next operation after rejection.",
            }


def input_probes(source: str, *, tests: bool) -> list[Probe]:
    """Bounded advisory observations only. No assertion or verification credit."""
    if len(source) > 128 * 1024 or (tests and "sqlite3" not in source):
        return []
    try:
        tree = ast.parse(source)
    except (SyntaxError, RecursionError, ValueError, OverflowError):
        return []
    parents = {child: n for n in ast.walk(tree) for child in ast.iter_child_nodes(n)}
    found: dict[str, Probe] = {}
    for scope in [tree, *(n for n in parents if isinstance(n, _SCOPE))]:
        for probe in _scope_probes(scope, parents, tests=tests):
            found.setdefault(probe["kind"], probe)
            if len(found) >= _MAX_PROBES:
                return list(found.values())
    return list(found.values())
