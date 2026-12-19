"""Check public module dependencies without importing or starting the application."""

import argparse
import ast
import importlib.util
import json
import tomllib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from tooling.python_layout import package_roots
from tooling.python_layout import sources as package_sources

LEGACY_PACKAGES = frozenset(
    {
        "application",
        "runtime",
        "integrations",
        "persistence",
        "configuration",
        "api",
        "modules",
        "builtin",
    }
)


@dataclass(frozen=True)
class Violation:
    path: str
    line: int
    code: str
    target: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.code}: {self.target}"


def module_owner(name: str) -> str | None:
    parts = name.split(".")
    if parts[0] != "zeekagent" or len(parts) < 2:
        return None
    if parts[1:3] == ["adapters", "engines"]:
        if len(parts) < 5 or parts[4] not in {
            "agent",
            "context",
            "execution",
            "memory",
            "ports",
            "verification",
            "workflows",
        }:
            return "agent"
        return "agent" if parts[4] in {"verification", "workflows"} else parts[4]
    area = parts[1]
    if area == "adapters":
        if len(parts) < 3 or parts[2] in {"api", "internal", "bootstrap"}:
            return "capabilities"
        if parts[2] == "storage":
            return "storage"
        return "capabilities." + parts[2]
    if area == "workflows":
        return "workflows"
    if area in {"agent", "kernel", "verification", "harnesses"}:
        return "agent"
    if area in {"context", "memory", "coordination", "execution", "service", "ports", "security"}:
        return area
    return None


def _imports(tree: ast.AST, package: str, available: set[str]) -> list[tuple[int, str, bool]]:
    type_only: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and (
            isinstance(node.test, ast.Name)
            and node.test.id == "TYPE_CHECKING"
            or isinstance(node.test, ast.Attribute)
            and node.test.attr == "TYPE_CHECKING"
        ):
            for child in node.body:
                type_only.update(id(item) for item in ast.walk(child))
    result = []
    for node in ast.walk(tree):
        targets: list[str] = []
        if isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                base = importlib.util.resolve_name("." * node.level + base, package)
            targets = [
                base + "." + alias.name if base + "." + alias.name in available else base
                for alias in node.names
            ]
        elif isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.Call) and (
            isinstance(node.func, ast.Name)
            and node.func.id in {"import_module", "__import__"}
            or isinstance(node.func, ast.Attribute)
            and node.func.attr == "import_module"
        ):
            if node.args:
                targets = [
                    item.value
                    for item in ast.walk(node.args[0])
                    if isinstance(item, ast.Constant) and isinstance(item.value, str)
                ]
        for target in targets:
            if target.startswith(
                ("zeekagent.", "langgraph", "langchain", "langsmith", "sqlalchemy", "fastapi")
            ):
                result.append((node.lineno, target.rstrip("."), id(node) in type_only))
    return result


def storage_access(tree: ast.AST) -> set[str]:
    result = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom):
            continue
        name = node.module or ""
        if (
            name.startswith("sqlalchemy")
            or name == "langgraph.store.sqlite"
            or name.startswith("zeekagent.adapters.storage.api.")
            and name.endswith(("_tables", ".tables", ".transactions"))
        ):
            result.add(name + ":" + ",".join(sorted(alias.name for alias in node.names)))
    return result


def check_tree(
    root: Path,
    rules: dict[str, list[str]],
    *,
    storage_imports: dict[str, list[str]] | None = None,
    capability_rules: dict[str, list[str]] | None = None,
) -> list[Violation]:
    """Reject private imports, undeclared edges, stale paths and runtime dependency cycles."""
    packages = package_roots(Path(__file__).resolve().parents[1])
    sources = dict(package_sources(root, packages))
    available = set(sources)
    violations = []
    edges: dict[str, set[str]] = defaultdict(set)
    capability_edges: dict[str, set[str]] = defaultdict(set)
    for name, path in sorted(sources.items()):
        relative = path.relative_to(root).as_posix()
        owner = module_owner(name)
        if owner and owner.split(".")[0] not in rules:
            violations.append(Violation(relative, 1, "unknown_module", owner))
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=relative)
        if storage_imports is not None and owner and owner != "storage":
            for target in sorted(storage_access(tree) - set(storage_imports.get(relative, []))):
                violations.append(Violation(relative, 1, "unregistered_storage_adapter", target))
        package = name if path.name == "__init__.py" else name.rsplit(".", 1)[0]
        for line, target, type_only in _imports(tree, package, available):
            if relative.startswith(("core/", "harnesses/")) and (
                not target.startswith("zeekagent.")
                or target.startswith(
                    ("zeekagent.adapters.", "zeekagent.service.", "zeekagent.config")
                )
            ):
                violations.append(Violation(relative, line, "implementation_dependency", target))
            if relative.startswith("core/kernel/") and target.startswith("zeekagent.harnesses"):
                violations.append(Violation(relative, line, "kernel_engine_dependency", target))
            if not target.startswith("zeekagent."):
                continue
            parts = target.split(".")
            if parts[1] in LEGACY_PACKAGES:
                violations.append(Violation(relative, line, "legacy_import", target))
            other = module_owner(target)
            if other is None:
                continue
            if relative.startswith("core/domain/") and other != "ports":
                violations.append(Violation(relative, line, "foundation_dependency", target))
            if target not in available:
                violations.append(Violation(relative, line, "missing_module", target))
            if owner == other:
                continue
            if "internal" in parts or parts[1] in {"kernel", "harnesses", "verification"}:
                violations.append(Violation(relative, line, "private_import", target))
            if "bootstrap" in parts and owner != "service":
                violations.append(Violation(relative, line, "assembly_import", target))
            if owner is None:
                continue
            source_root, target_root = owner.split(".")[0], other.split(".")[0]
            if source_root == target_root == "capabilities" and not type_only:
                capability_edges[owner].add(other)
                if capability_rules is not None and other.removeprefix("capabilities.") not in (
                    capability_rules.get(owner.removeprefix("capabilities."), [])
                ):
                    violations.append(
                        Violation(relative, line, "forbidden_capability_dependency", target)
                    )
            if source_root == target_root:
                continue
            if type_only and source_root != "ports":
                continue
            edges[source_root].add(target_root)
            if target_root not in rules.get(source_root, []):
                violations.append(Violation(relative, line, "forbidden_dependency", target))

    completed: set[str] = set()

    def visit(name: str, parents: tuple[str, ...]) -> None:
        if name in parents:
            cycle = " -> ".join((*parents[parents.index(name) :], name))
            violations.append(Violation("modules", 1, "dependency_cycle", cycle))
            return
        if name in completed:
            return
        for target in sorted(edges[name]):
            visit(target, (*parents, name))
        completed.add(name)

    for name in sorted(rules):
        visit(name, ())
    edges = capability_edges
    completed.clear()
    for name in sorted(set(edges) | {item for values in edges.values() for item in values}):
        visit(name, ())
    if storage_imports is not None:
        for relative in storage_imports:
            if not (root / relative).is_file():
                violations.append(Violation(relative, 1, "stale_storage_adapter", relative))
    return violations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    with (args.root / "module-boundaries.toml").open("rb") as stream:
        configuration = tomllib.load(stream)
    bridges = json.loads((args.root / "storage-adapters.json").read_text(encoding="utf-8"))
    violations = check_tree(
        args.root,
        configuration["modules"],
        storage_imports=bridges["imports"],
        capability_rules=configuration["capabilities"],
    )
    for violation in violations:
        print(violation)
    if not violations:
        print(
            "Module boundaries passed: public interfaces, declared dependencies, no runtime cycles."
        )
    return int(bool(violations))


if __name__ == "__main__":
    raise SystemExit(main())
