"""Repair only malformed assertion sites while retaining the original review facts."""

from collections.abc import Awaitable, Callable
from copy import deepcopy
from typing import Annotated, Any

from pydantic import Field, ValidationError

from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import VerificationReport
from zeekagent.domain.verification_coverage import AssertionReference
from zeekagent.modules.agent.internal.verification.evidence_index import EvidenceIndex
from zeekagent.modules.agent.internal.verification.regression_coverage import is_test_source
from zeekagent.modules.agent.internal.verification.report_local_references import LocalReferences
from zeekagent.modules.agent.internal.verification.report_receipt_guard import (
    PROCESS_ID,
    ReceiptLookup,
)
from zeekagent.modules.agent.internal.verification.report_references import (
    complete_verification_references,
)

CommandInputs = Callable[[frozenset[str]], Awaitable[dict[str, list[str]]]]


class _CitationSite(StrictModel):
    item_index: Annotated[int, Field(strict=True, ge=0)]
    assertion_index: Annotated[int, Field(strict=True, ge=0)]
    reference: Any


class AssertionCitationReplacement(_CitationSite):
    reference: AssertionReference | None = Field(
        description="A corrected reference to an actual assertion, using one of this item's "
        "already declared process IDs. Prefer an allowed short receipt reference (receipt:1) "
        "in process_id; the service resolves it within this report only. "
        "Null removes only this malformed reference; it never "
        "establishes coverage. With no remaining assertion the item becomes blocked."
    )


class _CitationBatch[T](StrictModel):
    replacements: Annotated[list[T], Field(min_length=1, max_length=128)]


class AssertionCitationPatch(_CitationBatch[AssertionCitationReplacement]):
    """Corrections to the assertion sites listed by the service."""


class ReportAssertionGuard:
    def __init__(self) -> None:
        self.original: dict[str, Any] | None = None
        self.sites: frozenset[tuple[int, int]] = frozenset()
        self.corrected: dict[tuple[int, int], AssertionReference | None] = {}
        self.pending = False
        self.references = LocalReferences("receipt", ())
        self.receipt_only: set[str] = set()
        self.confirmations: dict[tuple[int, int], AssertionReference] = {}

    async def offer_index_confirmation(self, issued: EvidenceIndex, lookup: ReceiptLookup) -> None:
        """An unavailable item index may conflict with a *valid* assertion in the same item.

        Ask the original reviewer to confirm that exact citation. Never infer a process
        from a similar ID, discard a known receipt or substitute a sibling's assertion.
        """
        assert self.original is not None
        aggregate = self.original.get("process_ids")
        if not isinstance(aggregate, list) or not issued.references:
            return
        candidates = {}
        for i, j in self.sites:
            item = self.original["acceptance_items"][i]
            ids = item.get("process_ids")
            refs = item["scenario"]["assertions"]
            if not (
                isinstance(ids, list)
                and len(ids) == len(refs) == 1
                and isinstance(ids[0], str)
                and PROCESS_ID.fullmatch(ids[0])
                and ids[0] not in aggregate
            ):
                continue
            try:
                ref = AssertionReference.model_validate(refs[j])
            except ValueError:
                continue
            if (
                ref.process_id not in aggregate
                or ref.model_dump(mode="json", exclude_none=True) not in issued.references.values()
            ):
                continue
            candidates[i, j] = (ids[0], ref)
        if not candidates:
            return
        known = await lookup(frozenset(pid for pid, _ in candidates.values()), False)
        passing = await lookup(frozenset(ref.process_id for _, ref in candidates.values()), True)
        self.confirmations = {
            site: ref
            for site, (pid, ref) in candidates.items()
            if pid not in known and ref.process_id in passing
        }
        if self.confirmations:
            self.references = LocalReferences(
                "receipt",
                [
                    *self.references.aliases,
                    *(ref.process_id for ref in self.confirmations.values()),
                ],
            )

    def _allowed(self, site: tuple[int, int], item: dict[str, Any]) -> dict[str, Any]:
        if ref := self.confirmations.get(site):
            alias = self.references.short(ref.process_id)
            return {
                "allowed_process_references": [alias],
                "confirm_assertion_index": {
                    **ref.model_dump(mode="json", exclude_none=True),
                    "process_id": alias,
                },
            }
        return {
            "allowed_process_references": [
                self.references.short(identifier)
                for identifier in item.get("process_ids", [])
                if identifier not in self.receipt_only
            ]
        }

    async def classify(self, lookup: CommandInputs) -> None:
        """Only consult scoped command metadata for malformed, explicitly listed sites."""
        assert self.original is not None
        items = self.original["acceptance_items"]
        ids = frozenset(pid for i, _ in self.sites for pid in items[i].get("process_ids", []))
        if ids and len(ids) <= 256:
            inputs = await lookup(ids)
            self.receipt_only = {
                pid
                for pid, paths in inputs.items()
                if pid in ids and not any(map(is_test_source, paths))
            }

    def capture(self, candidate: Any, error: ValidationError) -> bool:
        if self.original is not None or not isinstance(candidate, dict):
            return False
        sites = set()
        for detail in error.errors():
            loc = detail["loc"]
            if (
                len(loc) == 2
                and loc[0] == "acceptance_items"
                and isinstance(loc[1], int)
                and detail["type"] == "value_error"
                and detail["msg"].endswith(
                    "Scenario assertions must reference this item's process receipts."
                )
            ):
                item = candidate["acceptance_items"][loc[1]]
                references = item.get("scenario", {}).get("assertions", [])
                invalid = {
                    (loc[1], index)
                    for index, reference in enumerate(references)
                    if reference.get("process_id") not in item.get("process_ids", [])
                }
                if not invalid:
                    return False
                sites.update(invalid)
                continue
            if not (
                len(loc) >= 5
                and loc[0] == "acceptance_items"
                and isinstance(loc[1], int)
                and loc[2:4] == ("scenario", "assertions")
                and isinstance(loc[4], int)
            ):
                return False
            sites.add((loc[1], loc[4]))
        # A malformed child field can prevent Pydantic from running the parent scope
        # validator. Include those independently invalid sites in the same bounded patch.
        for item_index, item in enumerate(candidate.get("acceptance_items", [])):
            if not isinstance(item, dict) or not isinstance(item.get("scenario"), dict):
                continue
            references = item["scenario"].get("assertions", [])
            if not isinstance(references, list) or not isinstance(item.get("process_ids"), list):
                continue
            for index, reference in enumerate(references):
                if (
                    isinstance(reference, dict)
                    and isinstance(reference.get("process_id"), str)
                    and reference["process_id"] not in item["process_ids"]
                ):
                    sites.add((item_index, index))
        if not sites or len(sites) > 128:
            return False
        self.original = deepcopy(candidate)
        self.references = LocalReferences(
            "receipt",
            (
                identifier
                for item in candidate["acceptance_items"]
                for identifier in item.get("process_ids", [])
            ),
        )
        self.sites = frozenset(sites)
        self.pending = True
        return True

    def context(self) -> dict[str, Any]:
        assert self.original is not None
        items = self.original["acceptance_items"]
        return {
            "status": self.original["status"],
            "references": self.references.references,
            "sites": [
                {
                    "item_index": i,
                    "assertion_index": j,
                    "requirement": items[i]["requirement"],
                    "evidence": items[i]["evidence"],
                    **self._allowed((i, j), items[i]),
                    "receipt_only_references": [
                        self.references.short(identifier)
                        for identifier in items[i].get("process_ids", [])
                        if identifier in self.receipt_only
                    ],
                    "malformed_reference": items[i]["scenario"]["assertions"][j],
                    "retained_assertions": [
                        ref
                        for index, ref in enumerate(items[i]["scenario"]["assertions"])
                        if (i, index) not in self.sites
                    ]
                    + [
                        ref.model_dump(mode="json")
                        for (owner, _), ref in self.corrected.items()
                        if owner == i and ref is not None
                    ],
                }
                for i, j in sorted(self.sites - self.corrected.keys())
            ],
        }

    def patch(self, candidate: Any) -> VerificationReport:
        if self.original is None:
            raise ValueError("No assertion citation correction is pending.")
        if isinstance(candidate, AssertionCitationPatch):
            candidate = candidate.model_dump()
        # Validate the entire address set before retaining anything. A malformed reference
        # in one cell cannot authorize changes to a duplicate, missing or unlisted site.
        changes = _CitationBatch[_CitationSite].model_validate(candidate).replacements
        mapping = {(item.item_index, item.assertion_index): item.reference for item in changes}
        if len(mapping) != len(changes) or mapping.keys() != self.sites - self.corrected.keys():
            raise ValueError(
                "Correct each listed malformed assertion once; valid sites cannot change."
            )
        accepted: dict[tuple[int, int], AssertionReference | None] = {}
        unsupported: set[tuple[int, int]] = set()
        first_error: ValueError | None = None
        for site, value in mapping.items():
            try:
                reference = None
                item = self.original["acceptance_items"][site[0]]
                # A repeated bare receipt cannot become an assertion by changing its
                # spelling. Preserve the measurement and block this outcome for repair.
                if (
                    isinstance(value, dict)
                    and isinstance(value.get("process_id"), str)
                    and all(
                        value.get(k) is None for k in ("test_name", "test_path", "browser_step")
                    )
                    and value.keys() <= {"process_id", "browser_step", "test_name", "test_path"}
                    and (pid := self.references.resolve(value["process_id"])) in self.receipt_only
                    and item.get("process_ids") == [pid]
                    and item["scenario"]["assertions"] == [{"process_id": pid}]
                ):
                    # This is not an explicit null correction. Keep it in the address
                    # set until the batch is complete, so a later complete patch cannot
                    # invalidate a sibling's actual test citation by repeating it.
                    unsupported.add(site)
                    continue
                if value is not None:
                    parsed = AssertionReference.model_validate(value)
                    identifier = self.references.resolve(parsed.process_id)
                    reference = parsed.model_copy(update={"process_id": identifier})
                    if site in self.confirmations:
                        if reference != self.confirmations[site]:
                            raise ValueError(
                                "Confirm the original issued assertion exactly or return null."
                            )
                    elif identifier not in item.get("process_ids", []):
                        raise ValueError(
                            "An assertion correction cannot borrow another item's process."
                        )
                    if identifier in self.receipt_only:
                        raise ValueError("This command has no test source. Return null for it.")
                accepted[site] = reference
            except ValueError as error:
                if first_error is None:
                    first_error = error
        if first_error is not None:
            self.corrected.update(accepted)
            raise first_error
        accepted.update(dict.fromkeys(unsupported))
        result = deepcopy(self.original)
        blocked = False
        for (i, j), reference in sorted((self.corrected | accepted).items(), reverse=True):
            item = result["acceptance_items"][i]
            if (i, j) in self.confirmations:
                item["process_ids"] = [reference.process_id] if reference is not None else []
            if reference is not None:
                item["scenario"]["assertions"][j] = reference.model_dump(mode="json")
            else:
                del item["scenario"]["assertions"][j]
            if not item["scenario"]["assertions"]:
                item.pop("scenario")
                if item["status"] == "passed":
                    item["status"] = "blocked"
                    blocked = True
                reason = " No valid assertion reference remains for this outcome."
                if item.get("process_ids") and self.receipt_only.issuperset(item["process_ids"]):
                    reason += " The command lacks a named test in its fixed input snapshot."
                item["evidence"] = (item["evidence"] + reason)[:4096]
        if blocked:
            if result["status"] not in {"failed", "blocked"}:
                result["status"] = "blocked"
            result["user_answer"] = None
        report = VerificationReport.model_validate(complete_verification_references(result))
        self.pending = False
        return report

    def block_unselectable(self) -> VerificationReport | None:
        """With no legal receipt for any site a model can only remove the references."""
        if not self.pending or self.original is None or not self.sites or self.confirmations:
            return None
        rows = self.original["acceptance_items"]
        if any(
            self._allowed(site, rows[site[0]])["allowed_process_references"] for site in self.sites
        ):
            return None
        if self.original.get("status") == "passed" and not any(
            all((i, k) in self.sites for k in range(len(rows[i]["scenario"]["assertions"])))
            for i, _ in self.sites
        ):
            # Do not infer a pass from silently discarding part of the proposed proof.
            return None
        return self._remove_pending()

    def _remove_pending(self) -> VerificationReport:
        return self.patch(
            {
                "replacements": [
                    {"item_index": i, "assertion_index": j, "reference": None}
                    for i, j in sorted(self.sites - self.corrected.keys())
                ]
            }
        )

    def incomplete(self) -> VerificationReport | None:
        """Keep the captured facts usable after bounded formatter failure, never grant a pass."""
        if self.original is None:
            return None
        # Corrections are checked independently, even when a sibling site is
        # malformed. Only pending sites need the conservative fallback.
        pending = self.sites - self.corrected.keys()
        affected = {index for index, _ in pending}
        report = self._remove_pending()
        items = [
            item.model_copy(
                update={
                    "status": "failed" if item.status == "failed" else "blocked",
                    "evidence": (item.evidence + " Assertion citation repair remains unresolved.")[
                        :4096
                    ],
                }
            )
            if index in affected
            else item
            for index, item in enumerate(report.acceptance_items)
        ]
        return report.model_copy(
            update={
                "status": "failed" if report.status == "failed" else "blocked",
                "acceptance_items": items,
                "user_answer": None,
                "summary": (
                    report.summary + "\nUnresolved assertion references were removed after "
                    "bounded formatting retries. Their outcomes remain unverified; "
                    "unchanged observations and original findings are retained."
                )[:32768],
            }
        )
