"""Keep fixed-input verification on its authoritative scheduling path."""

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Literal

from zeekagent.domain.agent_tasks import AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError

_reserved_checks: ContextVar[frozenset[str]] = ContextVar(
    "verification_checks", default=frozenset()
)
primary_finalization: ContextVar[Literal["repair", "collection"] | None] = ContextVar(
    "primary_verification_finalization", default=None
)
_repair_checks: ContextVar[tuple[Mapping[str, Any], ...] | None] = ContextVar(
    "verification_repair_definitions", default=None
)


def active_repair_checks() -> tuple[Mapping[str, Any], ...]:
    return _repair_checks.get() or ()


def primary_report_owner() -> Literal["repair", "collection", "independent"] | None:
    finalization = primary_finalization.get()
    if finalization is not None:
        return finalization
    # Restored repairs may have no inline check definitions. The scheduler still owns follow-up.
    return "independent" if _repair_checks.get() is not None else None


@contextmanager
def primary_finalization_scope(*, collect_report: bool = False) -> Iterator[None]:
    token = primary_finalization.set("collection" if collect_report else "repair")
    try:
        yield
    finally:
        primary_finalization.reset(token)


@contextmanager
def verification_repair_scope(checks: Sequence[Mapping[str, Any]]) -> Iterator[None]:
    identifiers = _reserved_checks.get() | frozenset(
        " ".join(str(item.get("instructions", "")).casefold().split())
        for item in checks
        if item.get("enabled", True) and str(item.get("instructions", "")).strip()
    )
    token = _reserved_checks.set(identifiers)
    definitions = _repair_checks.set(tuple(checks))
    try:
        yield
    finally:
        _reserved_checks.reset(token)
        _repair_checks.reset(definitions)


def ensure_verification_dispatch_allowed(
    contract: AgentTaskContract, *, managed_by: str = "coordinator", logical_key: str | None = None
) -> None:
    if (
        managed_by == "verification"
        and logical_key is not None
        and logical_key.startswith(("verify:", "module-check:"))
    ):
        return
    if contract.purpose != "verification" or not _reserved_checks.get():
        return
    question = " ".join(contract.task.casefold().split())
    if not any(
        question == reserved or question.startswith(reserved + " ")
        for reserved in _reserved_checks.get()
    ):
        return
    raise ServiceError(
        ErrorCode.PERMISSION_DENIED,
        "Fixed-input verification already owns this follow-up. Repair the demonstrated defects "
        "and return existing evidence; the authoritative checks will resume on the new version.",
        403,
        details={
            "reason": "verification_followup_owned",
            "allowed_actions": ["repair_original_owner", "return_verification_evidence"],
        },
    )
