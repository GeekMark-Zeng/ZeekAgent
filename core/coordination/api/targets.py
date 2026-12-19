"""Resolve host-observed workspace identities without inspecting project contents."""

import os
import re
from dataclasses import dataclass
from typing import Literal

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_batch_orders import batch_sections
from zeekagent.domain.hyper_source_text import addressed_ranges
from zeekagent.domain.hyper_targets import TargetBasis
from zeekagent.domain.hyper_workspace_reply import (
    described_position,
    reference_forms,
    reserved_position,
)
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


def _literal_choices(
    term: str, offered: tuple[WorkspaceCandidate, ...]
) -> set[tuple[WorkspaceCandidate, str | None]]:
    position = reserved_position(term, len(offered))
    if position is not None:
        return {(offered[position - 1], None)} if 1 <= position <= len(offered) else set()
    matches: set[tuple[WorkspaceCandidate, str | None]] = {
        (c, None) for c in offered if c.id == term
    }
    if matches:
        return matches
    if os.path.isabs(term):
        path = os.path.normcase(term)
        matches.update((c, None) for c in offered if os.path.normcase(c.root_path) == path)
        if matches:
            return matches
    key = label_key(term)
    for candidate in offered:
        alias = next((name for name in candidate.aliases if label_key(name) == key), None)
        if alias is not None or key == label_key(candidate.name):
            matches.add((candidate, alias))
    return matches


def _frozen_answer(
    text: str, offered: tuple[WorkspaceCandidate, ...]
) -> tuple[WorkspaceCandidate, tuple[str, ...]] | None:
    raw = text.strip()
    matches = _literal_choices(raw, offered)
    if not matches and reserved_position(raw, len(offered)) is None:
        for term in reference_forms(raw):
            literal = _literal_choices(term, offered)
            if literal:
                matches.update(literal)
            elif (
                position := described_position(term, len(offered))
            ) is not None and 1 <= position <= len(offered):
                matches.add((offered[position - 1], None))
    candidates = {workspace for workspace, _ in matches}
    if len(candidates) != 1:
        return None
    return candidates.pop(), tuple(sorted({alias for _, alias in matches if alias is not None}))


def answer_workspace_choice(
    answer_text: str,
    offered: tuple[WorkspaceCandidate, ...],
    current: tuple[WorkspaceCandidate, ...],
) -> WorkspaceCandidate | None:
    """The answer applies to this frozen choice, not a fresh directory search."""
    choice = _frozen_answer(answer_text, offered)
    if choice is None:
        return None
    match, _ = choice
    live = next((c for c in current if c.id == match.id), None)
    if live is None or live != match:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The workspace choice changed.", 409)
    return live


_IDENTITY_CHAR = r"[\w./\\:\-]"
_BEFORE_IDENTITY = re.compile(rf"(?<!{_IDENTITY_CHAR})")
_AFTER_IDENTITY = re.compile(rf"(?=$|[.,:](?:\s|$)|(?!{_IDENTITY_CHAR}))")


def _contains_identity(reference: str, message: str) -> bool:
    # Check literal occurrences without compiling and retaining a regex per workspace path.
    start = message.find(reference)
    while start >= 0:
        if _BEFORE_IDENTITY.match(message, start) and _AFTER_IDENTITY.match(
            message, start + len(reference)
        ):
            return True
        start = message.find(reference, start + 1)
    return False


class WorkspaceTargetSelection:
    """Model-suggested references are hints. Only host identities can register work."""

    def mentioned(
        self, reference: str, message: str, *, identity: bool, alias: bool = False
    ) -> bool:
        if identity and alias and (":" in message or "\uff1a" in message):
            # Check the intact headings before normalizing whitespace and fullwidth punctuation.
            if any(label_key(name) == label_key(reference) for name in batch_sections(message)):
                return True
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
        if _contains_identity(reference, message):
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
    ) -> tuple[HyperWorkspaceSummary, tuple[str, ...]] | None:
        result = _frozen_answer(text, self.candidates(offered))
        if result is None:
            return None
        selected, aliases = result
        return next(row for row in offered if row.id == selected.id), aliases
