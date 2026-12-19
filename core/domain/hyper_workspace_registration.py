"""The original user's directory instruction and the registered host identity."""

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field, PrivateAttr, StrictBool

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_source_text import unquoted_ranges
from zeekagent.domain.hyper_target_exclusions import explicitly_excluded, workspace_exclusions
from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import NonemptyString


class HyperWorkspaceRegistration(StrictModel):
    database_epoch: NonemptyString
    source_input_id: NonemptyString
    root_path: str = Field(min_length=1, max_length=32767)
    base_path: str | None = Field(default=None, min_length=1, max_length=32767)
    create_directory: StrictBool = False


class WorkspaceRegistrationJobResult(StrictModel):
    kind: Literal["workspace_registration"] = "workspace_registration"
    outcome: Literal["registered", "created", "reused"]
    root_path: NonemptyString
    workspace_id: NonemptyString
    source_input_id: NonemptyString
    _identity: tuple[int, int] | None = PrivateAttr(default=None)
    _vcs: Literal["git", "none"] = PrivateAttr(default="none")


class HyperWorkspaceRegistrationState(StrictModel):
    root_path: NonemptyString
    status: Literal[
        "queued", "running", "cancelling", "cancelled", "failed", "recovery_required", "succeeded"
    ]
    job_id: NonemptyString | None = Field(default=None, exclude_if=lambda v: v is None)
    outcome: Literal["registered", "created", "reused"] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    workspace_id: NonemptyString | None = Field(default=None, exclude_if=lambda v: v is None)
    reason: str | None = Field(default=None, exclude_if=lambda v: v is None)
    message: str | None = Field(default=None, exclude_if=lambda v: v is None)


def directory_error(reason: str, message: str, status: int) -> ServiceError:
    code = {403: ErrorCode.PERMISSION_DENIED, 409: ErrorCode.DEPENDENCY_CONFLICT}.get(
        status, ErrorCode.INVALID_REQUEST
    )
    return ServiceError(code, message, status, details={"reason": reason})


@dataclass(frozen=True, slots=True)
class DirectoryInstruction:
    root_path: str
    base_path: str | None
    create: bool


def _operand(name: str) -> str:
    quoted = r""""[^"\r\n]+"|'[^'\r\n]+'|\x60[^\x60\r\n]+\x60|\u201c[^\u201d\r\n]+\u201d"""
    unquoted = r"""[^\s"'<>|?!*\x60\u3002\uff01\uff0c\uff1b]+?"""
    return rf"(?P<{name}>{quoted}|{unquoted})"


_ROOT, _BASE = _operand("root"), _operand("base")
_FOLDER = r"(?:\u5de5\u4f5c\u533a|\u76ee\u5f55|\u6587\u4ef6\u5939)"
_NEW = r"(?:\u521b\u5efa|\u65b0\u5efa)(?:\u4e00\u4e2a)?(?:\u7a7a)?"
_COMMANDS = (
    (
        True,
        r"(?:please\s+)?(?:create|make)\s+(?:(?:an?|the)\s+)?(?:new\s+)?(?:empty\s+)?"
        rf"(?:workspace|directory|folder)(?:\s+(?:at|in|named))?\s+{_ROOT}",
    ),
    (
        False,
        r"(?:please\s+)?(?:register|use|open)\s+(?:(?:an?|the|existing)\s+)*"
        rf"(?:workspace|directory|folder)(?:\s+(?:at|in|named))?\s+{_ROOT}",
    ),
    (True, rf"(?:\u8bf7)?{_NEW}{_FOLDER}\s*{_ROOT}"),
    (True, rf"(?:\u8bf7)?\u5728\s*{_ROOT}\s*{_NEW}{_FOLDER}"),
    (False, rf"(?:\u8bf7)?(?:\u6ce8\u518c|\u4f7f\u7528|\u6253\u5f00){_FOLDER}\s*{_ROOT}"),
)
_SUFFIX = rf"(?:\s*(?:relative to|under|\u76f8\u5bf9\u4e8e|\u57fa\u51c6\u76ee\u5f55)\s+{_BASE})?"
_PATTERNS = tuple((create, re.compile(rule + _SUFFIX, re.I)) for create, rule in _COMMANDS)
_PROJECT_VERB = (
    r"(?:build|implement|fix|inspect|review|check|test|work|update|write|create|develop|add)\b"
    r"|(?:\u5728|\u68c0\u67e5|\u6838\u5bf9|\u5b9e\u73b0|\u5f00\u53d1|\u4fee\u590d"
    r"|\u9a8c\u8bc1|\u6574\u7406|\u6dfb\u52a0|\u7f16\u5199|\u5236\u4f5c|\u66f4\u65b0|\u5b8c\u6210)"
)
_CONTINUATION = (
    r"(?:\s*(?:[,;]\s*|\.\s+|\s+)(?:and\s+then|and|then)\s+(?=\S)"
    r"|\s*[,;\uff0c\uff1b\u3002]\s*(?:\u7136\u540e|\u5e76\u4e14|\u5e76|\u518d|\u63a5\u7740)\s*(?=\S)"
    rf"|\s*[,;\uff0c\uff1b\u3002]\s*(?=(?:{_PROJECT_VERB})))"
)
_PROJECT_PATTERNS = tuple(
    (create, re.compile(rule + _SUFFIX + _CONTINUATION, re.I)) for create, rule in _COMMANDS
)
_PROJECT_START = re.compile(
    r"^\s*(?:please\s+)?(?:build|implement|fix|inspect|review|check|test|work|update)\b"
    r"|^\s*(?:\u8bf7)?\u5728",
    re.I,
)
_EXAMPLE_PREFIX = re.compile(
    r"""(?:\b(?:example|for instance|sample (?:sentence|instruction)|quoted? (?:text|sentence))\b"""
    r"""|[\x22\x60\u201c\u300c:\uff1a]|\u4f8b\u5982|\u793a\u4f8b|\u6bd4\u5982)""",
    re.I,
)


def _unquote(value: str) -> str:
    closing = {'"': '"', "'": "'", "\x60": "\x60", "\u201c": "\u201d"}
    return value[1:-1] if closing.get(value[0]) == value[-1] else value


def project_directory_clause(message: str) -> DirectoryInstruction | None:
    for create, pattern in _PROJECT_PATTERNS:
        if match := pattern.match(message.lstrip()):
            base = _unquote(match["base"]) if match["base"] else None
            return DirectoryInstruction(_unquote(match["root"]), base, create)
    return None


def directory_instruction(message: str, *, standalone: bool = False) -> DirectoryInstruction | None:
    original = message.strip().rstrip(".!\u3002\uff01").rstrip()
    for create, pattern in _PATTERNS:
        if match := pattern.fullmatch(original):
            if project_directory_clause(original):
                return None
            root = _unquote(match["root"])
            base = _unquote(match["base"]) if match["base"] else None
            if standalone and not create and base is None and not Path(root).is_absolute():
                # A named workspace in a placement instruction is resolved by the directory planner.
                register = re.match(
                    r"(?:please\s+)?register\b|(?:\u8bf7)?\u6ce8\u518c", original, re.I
                )
                if not register and not any(separator in root for separator in ("/", "\\")):
                    return None
            return DirectoryInstruction(root, base, create)
    return None


def authorized_path(body: HyperWorkspaceRegistration, text: str) -> Path:
    """Bind management to one directory and creation to an affirmative instruction."""
    root = Path(body.root_path)
    base = Path(body.base_path) if body.base_path is not None else None
    if (
        any(
            char in value for value in (body.root_path, body.base_path or "") for char in "\x00\r\n"
        )
        or root.is_absolute() == (base is not None)
        or base is not None
        and (not base.is_absolute() or root.drive or root.root or ".." in root.parts)
    ):
        raise directory_error(
            "invalid_root", "Use a full path or name an explicit absolute base.", 422
        )
    command = directory_instruction(text) or project_directory_clause(text)
    if command and Path(command.root_path) == root:
        if (Path(command.base_path) if command.base_path else None) != base:
            raise directory_error(
                "base_not_in_user_input", "The user did not designate this base directory.", 403
            )
        if (command.create or not body.create_directory) and not explicitly_excluded(
            workspace_exclusions(text), body.root_path, str(base / root if base else root)
        ):
            return base / root if base is not None else root
    # A project request can also designate an existing workspace. Only a positive placement
    # in the user's own action is eligible; a quoted example or a prohibited action is not.
    term = re.escape(os.path.normcase(body.root_path))
    operand = rf"""(?:\x22{term}\x22|'{term}'|\x60{term}\x60|\u201c{term}\u201d|{term})"""
    boundary = r"(?=$|[\s,;!?\u3002\uff0c\uff1b]|\.(?=\s|$))"
    original = os.path.normcase(text)
    if not re.search(rf"(?<![\w./\\:\-]){operand}{boundary}", original):
        raise directory_error(
            "path_not_in_user_input", "The user did not designate this directory.", 403
        )
    if body.create_directory:
        raise directory_error(
            "directory_creation_not_authorized",
            "Creating this directory requires an explicit user instruction naming it.",
            403,
        )
    placement = re.compile(
        rf"(?:\b(?:in|inside|within|under|at)\s+"
        rf"(?:the\s+)?(?:workspace\s+)?|\u5728\s*){operand}{boundary}",
        re.I,
    )
    placed = any(
        _PROJECT_START.match(line)
        and (match := placement.search(line))
        and not _EXAMPLE_PREFIX.search(line[: match.start()])
        for begin, end in unquoted_ranges(original)
        for line in original[begin:end].splitlines()
    )
    if (
        not placed
        or base is not None
        or explicitly_excluded(workspace_exclusions(text), body.root_path)
    ):
        raise directory_error(
            "path_not_in_user_input",
            "The user did not designate this workspace for registration.",
            403,
        )
    return root


class DirectorySnapshot(StrictModel):
    requested: str
    canonical: str
    parent: str
    parent_identity: tuple[int, int]
    identity: tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class DirectoryInspection:
    request: HyperWorkspaceRegistration
    binding: DirectorySnapshot | None
    refusal: HyperWorkspaceRegistrationState | None


class RegistrationPayload(StrictModel):
    request: HyperWorkspaceRegistration
    binding: DirectorySnapshot
    activation_epoch: int


def changed() -> ServiceError:
    return directory_error(
        "directory_changed", "The requested directory or its parent changed.", 409
    )


class DirectoryIdentityUnknown(Exception):
    """The host created the directory but could not obtain its identity."""


@contextmanager
def observe_directory(created: bool) -> Iterator[None]:
    try:
        yield
    except (OSError, ServiceError) as error:
        if created:
            raise DirectoryIdentityUnknown("Creation preceded identity confirmation.") from error
        raise


def verify_binding(expected: DirectorySnapshot, current: DirectorySnapshot) -> None:
    if (
        current.canonical != expected.canonical
        or current.parent != expected.parent
        or current.parent_identity != expected.parent_identity
        or expected.identity is not None
        and current.identity != expected.identity
    ):
        raise changed()
