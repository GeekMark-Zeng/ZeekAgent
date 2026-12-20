"""Explicit unittest selections from complete, visible and digest-checked file versions."""

import ast
import re
from dataclasses import dataclass, field
from pathlib import PurePath, PurePosixPath
from typing import Any

from zeekagent.ports.api.blob_identity import content_digest
from zeekagent.verification.input_probes import Probe, input_probes
from zeekagent.verification.regression_coverage import is_test_source

MEASURE = re.compile(r"(?:^|_)(?:bench(?:mark)?s?|throughput|load_test|performance)(?:_|$)", re.I)
MAX_SOURCE = 256 * 1024
MAX_SELECTORS = 128


def _groups(module: str, text: str) -> dict[str, list[str]]:
    """Recognize direct unittest cases only. A group can never stand in for a full suite."""
    if not re.search("bench|throughput|load_test|performance", text, re.I):
        return {}
    try:
        tree = ast.parse(text)
    except (SyntaxError, RecursionError, ValueError):
        return {}
    groups: dict[str, list[str]] = {"quick": [], "benchmark": []}
    names: set[str] = set()
    for cls in tree.body:
        if isinstance(cls, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            cls.name == "load_tests" or cls.name.startswith("test")
        ):
            return {}
        if not isinstance(cls, ast.ClassDef):
            continue
        methods = [
            m
            for m in cls.body
            if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test")
        ]
        if not methods:
            continue
        base = cls.bases[0] if len(cls.bases) == 1 else None
        if (
            cls.decorator_list
            or cls.keywords
            or not (
                isinstance(base, ast.Name)
                and base.id == "TestCase"
                or isinstance(base, ast.Attribute)
                and base.attr == "TestCase"
                and isinstance(base.value, ast.Name)
                and base.value.id == "unittest"
            )
            or cls.name in names
        ):
            return {}
        names.add(cls.name)
        for method in methods:
            target = f"{module}.{cls.name}.{method.name}"
            if (
                target in names
                or not target.isascii()
                or len(target) > 160
                or isinstance(method, ast.AsyncFunctionDef)
            ):
                return {}
            names.add(target)
            groups["benchmark" if MEASURE.search(method.name) else "quick"].append(target)
            if len(names) > MAX_SELECTORS:
                return {}
    return groups if all(groups.values()) and len(groups["benchmark"]) <= 8 else {}


def _material(
    previous: tuple[str, str] | None,
    name: str,
    args: dict[str, Any],
    row: dict[str, Any],
) -> str | None:
    snapshot = row.get("file_snapshot")
    text = None
    if isinstance(snapshot, dict):
        text = snapshot.get("text")
    elif name == "write_file" and args.get("encoding", "utf-8") == "utf-8":
        text = args.get("content")
    elif name == "read_file" and row.get("start_line") == 1 and row.get("next_line") is None:
        text = row.get("text")
    elif name == "edit_file" and previous and args.get("expected_digest") == previous[0]:
        text = previous[1]
        edits = args.get("edits")
        if not isinstance(edits, list) or not 1 <= len(edits) <= 64:
            return None
        for edit in edits:
            if not isinstance(edit, dict):
                return None
            old, new = edit.get("old_text"), edit.get("new_text")
            if not isinstance(old, str) or not old or not isinstance(new, str):
                return None
            count = text.count(old)
            if not count or (count != 1 and edit.get("replace_all") is not True):
                return None
            if len(text) + count * (len(new) - len(old)) > MAX_SOURCE:
                return None
            text = text.replace(old, new)
    if not isinstance(text, str) or len(text) > MAX_SOURCE:
        return None
    try:
        return text if content_digest(text.encode("utf-8")) == row["digest"] else None
    except UnicodeError:
        return None


@dataclass
class SuiteOffers:
    """Ephemeral selectors only. The durable call is a normal, fully authorized validation."""

    probe_cache: dict[tuple[str, bool], list[Probe]] = field(default_factory=dict)
    reported: dict[PurePath, list[Probe]] = field(default_factory=dict)
    bodies: dict[PurePath, tuple[str, str]] = field(default_factory=dict)
    current: dict[PurePath, dict[str, dict[str, Any]]] = field(default_factory=dict)
    scopes: dict[str, list[str]] = field(default_factory=dict)

    def invalidate(self, name: str, args: dict[str, Any]) -> None:
        """A later effect without a verified replacement invalidates the affected selection."""
        paths = args.get("write_paths") if name == "run_shell" else [args.get("path")]
        if not isinstance(paths, list) or not all(isinstance(p, str) and p for p in paths):
            self.bodies.clear()
            self.reported.clear()
            self.current.clear()
            return
        roots = [PurePath(p) for p in paths]
        for path in tuple(self.bodies):
            if any(path.is_relative_to(root) for root in roots):
                self.current.pop(path, None)
                self.reported.pop(path, None)
                del self.bodies[path]

    def validated(self, inputs: list[str], assertions: Any, invocation: str) -> None:
        """Only a successful native assertion can identify an affected check."""
        if not inputs or not isinstance(assertions, dict) or assertions.get("owner") != invocation:
            return
        refs = assertions.get("references")
        if not isinstance(refs, dict):
            return
        for ref in refs.values():
            if (
                isinstance(ref, dict)
                and ref.get("test_name")
                and isinstance(pid := ref.get("process_id"), str)
            ):
                self.scopes[pid] = inputs

    def changed(self, path: str) -> list[str]:
        affected = [
            pid
            for pid, inputs in self.scopes.items()
            if any(p in (".", path) or path.startswith(p + "/") for p in inputs)
        ]
        for pid in affected:
            del self.scopes[pid]
        return affected[-4:]

    def _new_probes(self, path: PurePath, digest: str, text: str) -> list[Probe]:
        # Cross-call memoization never decides visibility. Only earlier visible
        # writes in this projection can suppress a repeated example.
        identity = digest, is_test_source(path.as_posix())
        if identity not in self.probe_cache:
            if len(self.probe_cache) >= 64:
                self.probe_cache.pop(next(iter(self.probe_cache)))
            self.probe_cache[identity] = input_probes(text, tests=identity[1])
        current = self.probe_cache[identity]
        previous = self.reported.get(path, [])
        self.reported[path] = current
        return [
            probe
            for probe in current
            if not any(
                old["kind"] == probe["kind"] and old.get("inputs") == probe.get("inputs")
                for old in previous
            )
        ]

    def observe(self, path: str, name: str, args: dict[str, Any], row: dict[str, Any]) -> None:
        key = PurePath(path)
        previous = self.bodies.pop(key, None)
        self.current.pop(key, None)
        file = PurePosixPath(path)
        if file.suffix != ".py" or any(c in path for c in "*?[]"):
            return
        text = _material(previous, name, args, row)
        if text is None:
            self.reported.pop(key, None)
            return
        self.bodies[key] = row["digest"], text
        if name != "read_file" and row["digest"] != args.get("expected_digest"):
            if findings := self._new_probes(key, row["digest"], text):
                row["input_probes"] = findings
        if (
            file.parent == PurePosixPath(".")
            or not file.stem.startswith("test_")
            or not file.stem.isidentifier()
        ):
            return
        groups = _groups(file.stem, text)
        if not groups:
            return
        suffix = row["revision_ref"].split(":")[1]
        keys = {kind: kind + ":" + suffix for kind in groups}
        self.current[key] = {
            keys[kind]: {
                "cwd": file.parent.as_posix(),
                "program": "python",
                "argv": ["-B", "-m", "unittest", "-v", *sorted(targets)],
            }
            for kind, targets in groups.items()
        }
        row["test_sets"] = {
            **keys,
            "quick_count": len(groups["quick"]),
            "deferred_in_quick": groups["benchmark"],
        }

    def commands(self) -> dict[str, dict[str, Any]]:
        commands: dict[str, dict[str, Any]] = {}
        for row in self.current.values():
            if commands.keys() & row.keys():
                return {}
            commands.update(row)
        return commands


def selection(args: dict[str, Any], issued: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    code = args.get("test_set")
    if (
        not isinstance(code, str)
        or code not in issued
        or args.keys()
        - {"test_set", "input_paths", "cwd", "timeout_seconds", "program", "remeasure"}
    ):
        return None
    command = issued[code]
    if any(k in args and args[k] != command[k] for k in ("program", "cwd")):
        return None
    return {**command, **{k: v for k, v in args.items() if k != "test_set"}}
