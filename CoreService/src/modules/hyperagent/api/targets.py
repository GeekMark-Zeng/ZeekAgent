"""Resolve host-observed workspace identities without inspecting project contents."""

import os
from dataclasses import dataclass
from typing import Literal

from zeekagent.domain.errors import ErrorCode, ServiceError


@dataclass(frozen=True, slots=True)
class WorkspaceCandidate:
    id: str
    version: int
    name: str
    root_path: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class WorkspaceMatch:
    reason: Literal["id", "path", "alias", "binding", "clarify", "unavailable", "reassignment"]
    candidates: tuple[WorkspaceCandidate, ...]

    @property
    def selected(self) -> WorkspaceCandidate | None:
        if self.reason in {"id", "path", "alias", "binding"} and len(self.candidates) == 1:
            return self.candidates[0]
        return None


def resolve_workspace(
    reference: str | None,
    candidates: tuple[WorkspaceCandidate, ...],
    *,
    bound_workspace_id: str | None = None,
) -> WorkspaceMatch:
    """Only exact host identities or a confirmed alias authorize direct selection."""
    term = (reference or "").strip()
    if not term:
        if bound_workspace_id is None:
            return WorkspaceMatch("clarify", candidates)
        bound = tuple(c for c in candidates if c.id == bound_workspace_id)
        return WorkspaceMatch("binding" if len(bound) == 1 else "unavailable", bound)
    folded = term.casefold()
    reason: Literal["id", "path", "alias"] = "id"
    matches = tuple(c for c in candidates if c.id == term)
    if not matches and os.path.isabs(term):
        matches = tuple(
            c for c in candidates if os.path.normcase(c.root_path) == os.path.normcase(term)
        )
        reason = "path"
    if not matches:
        matches = tuple(c for c in candidates if any(a.casefold() == folded for a in c.aliases))
        reason = "alias"
    if len(matches) == 1:
        if bound_workspace_id and bound_workspace_id != matches[0].id:
            return WorkspaceMatch("reassignment", matches)
        return WorkspaceMatch(reason, matches)
    if not matches:
        matches = tuple(
            c for c in candidates if any(folded in s.casefold() for s in (c.name, *c.aliases))
        )
    return WorkspaceMatch("clarify" if matches else "unavailable", matches)


def answer_workspace_choice(
    answer_text: str,
    offered: tuple[WorkspaceCandidate, ...],
    current: tuple[WorkspaceCandidate, ...],
) -> WorkspaceCandidate | None:
    """The answer applies to this frozen choice, not a fresh directory search."""
    answer = answer_text.strip()
    match = resolve_workspace(answer, offered).selected
    if match is None and answer:
        named = tuple(c for c in offered if c.name.casefold() == answer.casefold())
        if len(named) == 1:
            match = named[0]
        elif answer.isascii() and answer.isdecimal() and len(answer) <= len(str(len(offered))):
            ordinal = int(answer)
            if 1 <= ordinal <= len(offered):
                match = offered[ordinal - 1]
    if match is None:
        return None
    live = next((c for c in current if c.id == match.id), None)
    if live is None or live != match:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The workspace choice changed.", 409)
    return live
