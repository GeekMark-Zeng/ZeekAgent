"""User-scoped restrictions are intersected with existing execution authority."""

from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from zeekagent.domain.models import StrictModel
from zeekagent.domain.steering import SteeringState

FileEffect = Literal["create", "write", "delete"]


def relative_target(value: str) -> str:
    if (
        not value
        or len(value) > 4096
        or any(char in value for char in "\\:\x00*?[]")
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise ValueError("Use an exact, workspace-relative path without wildcards or aliases.")
    return value


class ScopeTarget(StrictModel):
    kind: Literal["file", "subtree"]
    path: str

    _relative = field_validator("path")(relative_target)

    def matches(self, path: str, *, fold_case: bool = False) -> bool:
        target, root = (
            PurePosixPath(path.casefold() if fold_case else path),
            PurePosixPath(self.path.casefold() if fold_case else self.path),
        )
        return target == root or (self.kind == "subtree" and root in target.parents)


class ScopeAllow(ScopeTarget):
    operations: Annotated[list[FileEffect], Field(min_length=1, max_length=3)]


class WriteScope(StrictModel):
    allow: list[ScopeAllow] = Field(max_length=256)
    deny: list[ScopeTarget] = Field(max_length=256)

    def permits(
        self,
        path: str,
        operation: FileEffect,
        *,
        recursive: bool = False,
        fold_exclusions: bool = False,
    ) -> bool:
        relative_target(path)
        if any(
            item.matches(path, fold_case=fold_exclusions)
            or PurePosixPath(item.path.casefold() if fold_exclusions else item.path)
            in PurePosixPath(path.casefold() if fold_exclusions else path).parents
            for item in self.deny
        ):
            return False
        if recursive and any(
            PurePosixPath(path.casefold() if fold_exclusions else path)
            in PurePosixPath(item.path.casefold() if fold_exclusions else item.path).parents
            for item in self.deny
        ):
            return False
        return any(
            item.matches(path)
            and operation in item.operations
            and (item.kind != "subtree" or path != item.path or recursive)
            and (not recursive or item.kind == "subtree")
            for item in self.allow
        )


class TaskConstraintProposal(StrictModel):
    action: Literal["keep", "restrict", "release", "clarify"]
    evidence: str = Field(max_length=4096)
    write_scope: WriteScope | None
    release_ids: list[int] = Field(max_length=256)
    question: str = Field(max_length=4000)

    @model_validator(mode="after")
    def coherent(self) -> "TaskConstraintProposal":
        if self.action == "restrict" and self.write_scope is None:
            raise ValueError("Restrict requires an explicit write scope.")
        if self.action in {"restrict", "release"} and not self.evidence.strip():
            raise ValueError("Changing scope requires verbatim user evidence.")
        if self.action != "release" and self.release_ids:
            raise ValueError("Only release can remove existing restrictions.")
        if self.action == "clarify" and not self.question.strip():
            raise ValueError("Ambiguous scope requires a focused question.")
        if self.action in {"keep", "clarify"} and self.write_scope is not None:
            raise ValueError("Keep and clarify cannot grant a write scope.")
        return self


class TaskRestriction(StrictModel):
    id: int
    source_ids: list[str]
    evidence: str
    write_scope: WriteScope


class ScopeInput(StrictModel):
    kind: Literal["turn", "input", "user_excerpt"]
    id: str
    run_id: str


class TaskConstraintState(StrictModel):
    scope_id: str
    revision: int = 0
    sequence: int = 0
    processed: int = 0
    inputs: list[ScopeInput] = Field(default_factory=list)
    restrictions: list[TaskRestriction] = Field(default_factory=list)
    question: str = ""
    question_sequence: int = 0
    question_id: str = ""
    steering: SteeringState | None = Field(default=None, exclude_if=lambda value: value is None)
    steering_tasks: dict[str, int] = Field(default_factory=dict, exclude_if=lambda value: not value)
    acceptance_revision: int = Field(default=0, exclude_if=lambda value: not value)

    @property
    def pending(self) -> bool:
        return self.processed != self.sequence or bool(self.question)

    def permits(
        self,
        path: str,
        operation: FileEffect,
        *,
        recursive: bool = False,
        fold_exclusions: bool = False,
    ) -> bool:
        return not self.pending and all(
            item.write_scope.permits(
                path, operation, recursive=recursive, fold_exclusions=fold_exclusions
            )
            for item in self.restrictions
        )
