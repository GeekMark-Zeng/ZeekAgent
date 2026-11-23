"""Align explicit native recipients with the coordinator's proposed outcomes."""

from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

from pydantic import Field

from zeekagent.domain.hyper_planning import HyperPlan, HyperSourceAssignment
from zeekagent.domain.hyper_source_text import addressed_ranges, source_passages
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.models import StrictModel
from zeekagent.modules.contracts.api.permissions import PermissionLevel


class SessionDestination(StrictModel):
    binding_digest: str
    permission_ceiling: PermissionLevel


class NativeReference(StrictModel):
    reference: str
    workspace: HyperWorkspaceSummary
    session_id: str
    development_id: str | None = None
    run_id: str | None = None
    source_version: str | None = None
    new_session_task: SessionDestination | None = Field(
        default=None, exclude_if=lambda v: v is None
    )

    @property
    def specificity(self) -> int:
        return {"session": 0, "development": 1, "turn": 2, "run": 2}[
            self.reference.partition("_")[0]
        ]


@dataclass(frozen=True)
class PendingNativeChoice:
    requirement: str
    capture: str
    pin: NativeReference
    prior_owner: str | None = None


@dataclass
class NativeRecipients:
    by_index: dict[int, NativeReference] = field(default_factory=dict)
    passages: list[tuple[int, int, int]] = field(default_factory=list)
    pending: dict[int, PendingNativeChoice] = field(default_factory=dict)


def addressed_owners(
    text: str, claims: Sequence[HyperSourceAssignment]
) -> Iterator[tuple[int, int, str, set[int]]]:
    """Join ordered source spans to explicit address clauses by character offset."""
    passages = source_passages(text, claims)
    cursor = 0
    for left, right, reference in addressed_ranges(text, keep_execution_line=True):
        while cursor < len(passages) and passages[cursor][1] <= left:
            cursor += 1
        owners = set()
        scan = cursor
        while scan < len(passages) and passages[scan][0] < right:
            claim = passages[scan][2]
            if claim and claim.owner_index is not None:
                owners.add(claim.owner_index)
            scan += 1
        yield left, right, reference, owners


def native_recipients(
    text: str, revision: int, plan: HyperPlan, pins: dict[str, NativeReference]
) -> NativeRecipients | None:
    """A proposed title, list ordering or similarity cannot choose the receiving native task."""
    result = NativeRecipients()
    if not pins:
        return result
    claims = [c for c in plan.source_assignments or [] if c.input_revision == revision]
    by_reference: dict[str, set[int]] = defaultdict(set)
    for index, proposal in enumerate(plan.proposals):
        if proposal.workspace_reference:
            by_reference[proposal.workspace_reference].add(index)
    single_target = (
        len({(p.session_id, p.run_id) for p in pins.values()}) == len(plan.proposals) == 1
    )
    used: dict[str, int] = {}
    seen: set[str] = set()
    fully_addressed, previous_end = True, 0
    for left, right, ref, owners in addressed_owners(text, claims):
        if ref not in pins:
            continue
        seen.add(ref)
        fully_addressed = fully_addressed and not text[previous_end:left].strip()
        previous_end = right
        named = by_reference.get(ref, set())
        if not owners:
            owners = named or ({0} if single_target else set())
        if len(owners) != 1 or (named and owners != named):
            return None
        index = next(iter(owners))
        pin = pins[ref]
        existing = result.by_index.get(index)
        if existing and (existing.session_id, existing.run_id) != (pin.session_id, pin.run_id):
            return None
        identity = pin.run_id or pin.session_id
        if identity in used and used[identity] != index:
            return None
        used[identity] = index
        if not existing or pin.specificity > existing.specificity:
            result.by_index[index] = pin
        result.passages.append((left, right, index))
    if seen != pins.keys():
        return None
    # A fully addressed input authorizes work only at its named destinations.
    if (
        fully_addressed
        and not text[previous_end:].strip()
        and len(result.by_index) != len(plan.proposals)
    ):
        return None
    return result
