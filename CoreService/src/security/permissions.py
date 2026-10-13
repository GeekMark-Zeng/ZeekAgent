"""Evaluate trusted executor facts without treating model arguments as permission evidence."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

PermissionLevel = Literal["workspace_readonly", "workspace_full", "full"]
EffectKind = Literal[
    "file_read",
    "file_write",
    "file_delete",
    "network",
    "shell",
    "git",
    "mcp",
    "configuration",
    "system",
]


@dataclass(frozen=True)
class HardLimit:
    source: str
    permission: PermissionLevel = "full"
    allowed_tools: frozenset[str] | None = None
    plan_write_exception: bool = False


@dataclass(frozen=True)
class ActionFacts:
    """Produced by a trusted tool adapter, never deserialized from an LLM tool call."""

    tool: str
    kind: EffectKind
    paths: tuple[Path, ...] = ()
    read_only: bool = False
    high_risk: bool = False
    target_authorized: bool = False
    explicit_instruction: bool = False


@dataclass(frozen=True)
class PermissionDecision:
    disposition: Literal["allow", "deny", "ask"]
    reason: str
    high_risk: bool = False
    reusable: bool = False
    resolved_paths: tuple[Path, ...] = ()


def within(path: Path, root: Path) -> bool:
    return path == root or path.is_relative_to(root)


def resolve_target(path: Path, root: Path | None, *, unlink: bool) -> Path:
    if not path.is_absolute():
        if root is None:
            raise ValueError("A relative target requires a workspace boundary.")
        path = root / path
    # Unlinking the final link affects the link entry, not its referent. Ancestors still resolve.
    if unlink and (path.is_symlink() or path.is_junction()):
        return path.parent.resolve(strict=True) / path.name
    return path.resolve(strict=False)


class PermissionPolicy:
    """Pure policy result, not an execution lease or a filesystem sandbox.

    Executors must reacquire facts and check live grants immediately before dispatch.
    Path resolution alone cannot close a check/use race with another host process.
    """

    def evaluate(
        self,
        action: ActionFacts,
        *,
        workspace: Path | None,
        automatic: PermissionLevel = "workspace_full",
        limits: tuple[HardLimit, ...] = (),
        mode: Literal["build", "plan"] = "build",
    ) -> PermissionDecision:
        try:
            root = workspace.resolve(strict=True) if workspace is not None else None
            if root is not None and not root.is_dir():
                raise ValueError("A workspace must be a directory.")
            paths = tuple(
                resolve_target(path, root, unlink=action.kind == "file_delete")
                for path in action.paths
            )
        except (OSError, RuntimeError, ValueError):
            return PermissionDecision("deny", "The filesystem target cannot be resolved safely.")
        file_action = action.kind in {"file_read", "file_write", "file_delete"}
        if file_action and not paths:
            return PermissionDecision("deny", "A file action requires concrete targets.")
        inside = root is not None and bool(paths) and all(within(path, root) for path in paths)
        read_only = action.kind == "file_read" or (not file_action and action.read_only)
        plan_write = (
            inside
            and action.kind == "file_write"
            and action.tool == "write_file"
            and root is not None
            and all(path != root / ".plan" and within(path, root / ".plan") for path in paths)
        )

        def result(
            disposition: Literal["allow", "deny", "ask"], reason: str, *, high_risk: bool = False
        ) -> PermissionDecision:
            return PermissionDecision(
                disposition, reason, high_risk, disposition == "ask" and not high_risk, paths
            )

        for limit in limits:
            if limit.allowed_tools is not None and action.tool not in limit.allowed_tools:
                return result("deny", f"The tool is excluded by {limit.source}.")
            if limit.permission != "full" and (file_action or paths) and not inside:
                return result(
                    "deny", f"The target exceeds the workspace bound from {limit.source}."
                )
            if (
                limit.permission == "workspace_readonly"
                and not read_only
                and not (limit.plan_write_exception and plan_write)
            ):
                return result("deny", f"Writing is prohibited by {limit.source}.")
        if mode == "plan" and (action.kind == "mcp" or (not read_only and not plan_write)):
            return result(
                "deny", "Plan mode permits read-only actions and write_file under .plan only."
            )
        if action.kind == "git" and not read_only and not action.explicit_instruction:
            return result("deny", "Git mutation requires an explicit user instruction.")
        # D47 covers all workspace file content, including configuration and recursive deletion.
        if file_action and inside and automatic in {"workspace_full", "full"}:
            return result(
                "allow", "The workspace file action is within the automatic permission scope."
            )
        if action.high_risk:
            return result(
                "ask",
                "This high-risk action requires an operation-specific decision.",
                high_risk=True,
            )
        if file_action:
            if inside and (read_only or plan_write):
                return result("allow", "The file action is within the read or plan-write scope.")
            if automatic == "full":
                return result("allow", "The file action is within full automatic permission.")
            return result("ask", "The file action exceeds the automatic permission scope.")
        if action.kind in {"network", "mcp"}:
            if action.target_authorized:
                return result("allow", "The exact target and purpose are already authorized.")
            return result("ask", "The external target and purpose require explicit authorization.")
        if action.kind == "configuration":
            return result(
                "ask", "Configuration activation requires its separate authorization decision."
            )
        if automatic == "full" or (inside and read_only):
            return result("allow", "The action is within the automatic permission scope.")
        return result("ask", "This action requires an explicit authorization decision.")
