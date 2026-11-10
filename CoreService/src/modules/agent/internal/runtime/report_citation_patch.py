"""Small citation corrections cannot regenerate a verifier's established facts."""

from typing import Any

from pydantic import Field

from zeekagent.domain.models import StrictModel
from zeekagent.domain.verification import VerificationReport


class ReceiptCitationReplacement(StrictModel):
    unavailable_id: str = Field(min_length=1)
    process_ids: list[str] = Field(
        description="Existing observed receipt IDs replacing this unavailable ID. Use an empty "
        "list to remove an unsupported citation, never to assert new coverage. Removing a "
        "cited assertion makes its passing requirement unverified even if other assertions remain."
    )


class ReceiptCitationPatch(StrictModel):
    replacements: list[ReceiptCitationReplacement] = Field(
        description="Replace only the listed unavailable IDs. Do not return report text, verdicts, "
        "findings or execution tool calls; the service retains the original report."
    )


def apply_citation_patch(
    original: VerificationReport, unavailable: frozenset[str], candidate: Any
) -> VerificationReport:
    patch = ReceiptCitationPatch.model_validate(candidate)
    mapping = {}
    for replacement in patch.replacements:
        identifier = replacement.unavailable_id
        if identifier not in unavailable or identifier in mapping:
            raise ValueError("Patch each unavailable ID at most once; available IDs cannot change.")
        mapping[identifier] = replacement.process_ids

    def replace(identifiers: list[str]) -> list[str]:
        return list(
            dict.fromkeys(
                new for identifier in identifiers for new in mapping.get(identifier, [identifier])
            )
        )

    value = original.model_dump(mode="json")
    value["process_ids"] = replace(value["process_ids"])
    removed_assertion = False
    for item in value.get("acceptance_items", []):
        item["process_ids"] = replace(item["process_ids"])
        retained = []
        removed = False
        for assertion in item.get("scenario", {}).get("assertions", []):
            replacements = mapping.get(assertion["process_id"], [assertion["process_id"]])
            if not replacements:
                removed = True
                continue
            if len(replacements) != 1:
                raise ValueError(
                    "Scenario assertion receipts require an unambiguous one-to-one correction."
                )
            assertion["process_id"] = replacements[0]
            retained.append(assertion)
        if removed:
            removed_assertion = True
            if retained:
                item["scenario"]["assertions"] = retained
            else:
                item.pop("scenario")
            if item["status"] == "passed":
                item["status"] = "blocked"
    if removed_assertion and value["status"] == "passed":
        value["status"] = "blocked"
        value.pop("user_answer", None)
    return VerificationReport.model_validate(value)
