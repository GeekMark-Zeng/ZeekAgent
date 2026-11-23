"""Resolve host-observed workspace identities without inspecting project contents."""

import os
import re
from dataclasses import dataclass
from typing import Literal

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_source_text import addressed_ranges
from zeekagent.domain.hyper_targets import TargetBasis
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.workspace_profile import label_key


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
    folded = label_key(term)
    reason: Literal["id", "path", "alias"] = "id"
    matches = tuple(c for c in candidates if c.id == term)
    if not matches and os.path.isabs(term):
        matches = tuple(
            c for c in candidates if os.path.normcase(c.root_path) == os.path.normcase(term)
        )
        reason = "path"
    if not matches:
        matches = tuple(c for c in candidates if any(label_key(a) == folded for a in c.aliases))
        reason = "alias"
        if matches and any(c not in matches and label_key(c.name) == folded for c in candidates):
            return WorkspaceMatch("clarify", candidates)
    if len(matches) == 1:
        if bound_workspace_id and bound_workspace_id != matches[0].id:
            return WorkspaceMatch("reassignment", matches)
        return WorkspaceMatch(reason, matches)
    if not matches:
        matches = tuple(
            c for c in candidates if any(folded in label_key(s) for s in (c.name, *c.aliases))
        )
    return WorkspaceMatch("clarify" if matches else "unavailable", matches)


def answer_workspace_choice(
    answer_text: str,
    offered: tuple[WorkspaceCandidate, ...],
    current: tuple[WorkspaceCandidate, ...],
) -> WorkspaceCandidate | None:
    """The answer applies to this frozen choice, not a fresh directory search."""
    answer = answer_text.strip()
    match: WorkspaceCandidate | None
    if answer.isascii() and answer.isdecimal():
        if len(answer) > len(str(len(offered))):
            return None
        ordinal = int(answer)
        if not 1 <= ordinal <= len(offered):
            return None
        match = offered[ordinal - 1]
    else:
        match = resolve_workspace(answer, offered).selected
        if match is None and answer:
            key = label_key(answer)
            named = tuple(
                c
                for c in offered
                if label_key(c.name) == key or any(label_key(a) == key for a in c.aliases)
            )
            if len(named) == 1:
                match = named[0]
    if match is None:
        return None
    live = next((c for c in current if c.id == match.id), None)
    if live is None or live != match:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The workspace choice changed.", 409)
    return live


class WorkspaceTargetSelection:
    """Model-suggested references are hints. Only host identities can register work."""

    def mentioned(
        self, reference: str, message: str, *, identity: bool, alias: bool = False
    ) -> bool:
        if os.path.isabs(reference):
            reference, message = os.path.normcase(reference), os.path.normcase(message)
        if not identity:
            return label_key(reference) in label_key(message)
        if alias:
            reference, message = label_key(reference), label_key(message)
            directed = r"(?:\u5728|\u8ba9|\u7ed9|\u7531|\u4ea4\u7ed9|\u5de5\u4f5c\u533a)"
            action = (
                r"(?=(?:\u4e2d)?(?:\u4fee\u590d|\u6838\u5bf9|\u68c0\u67e5"
                r"|\u5b9e\u73b0|\u9a8c\u8bc1|\u5b8c\u6210|\u5f00\u53d1))"
            )
            if re.search(directed + r"\s*" + re.escape(reference) + r"\s*" + action, message):
                return True
        # A path or identity prefix inside a longer token does not name that workspace.
        boundary = r"[\w./\\:\-]"
        if re.search(
            rf"(?<!{boundary}){re.escape(reference)}(?=$|[.,:](?:\s|$)|(?!{boundary}))", message
        ):
            return True
        # An explicit address can end an ID or path even without a space before the instruction.
        return any(
            label_key(label) == reference if alias else label == reference
            for _, _, label in addressed_ranges(message)
        )

    @staticmethod
    def candidates(offered: list[HyperWorkspaceSummary]) -> tuple[WorkspaceCandidate, ...]:
        return tuple(
            WorkspaceCandidate(c.id, c.version, c.name, c.root_path, tuple(c.aliases))
            for c in offered
        )

    def exact(
        self, reference: str, offered: list[HyperWorkspaceSummary]
    ) -> tuple[HyperWorkspaceSummary, TargetBasis] | None:
        match = resolve_workspace(reference, self.candidates(offered))
        selected = match.selected
        if selected and match.reason in ("path", "id", "alias"):
            return next(row for row in offered if row.id == selected.id), match.reason
        return None

    def answer(
        self, text: str, offered: list[HyperWorkspaceSummary]
    ) -> HyperWorkspaceSummary | None:
        candidates = self.candidates(offered)
        answer = text.strip()
        if len(offered) == 2:
            answer = {"former": "1", "latter": "2", "\u524d\u8005": "1", "\u540e\u8005": "2"}.get(
                answer.casefold(), answer
            )
        result = answer_workspace_choice(answer, candidates, candidates)
        return next((row for row in offered if result and row.id == result.id), None)
