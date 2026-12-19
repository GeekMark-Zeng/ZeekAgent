"""Short local references resolve exactly without changing facts or evidence authority."""

import json

import pytest
from langchain.agents.middleware import ModelResponse
from langchain_core.messages import AIMessage

from tests.runtime.test_goal_report_identity import follow_up
from tests.runtime.test_report_receipt_correction import available, corrected_report, request
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.verification.goal_criterion_references import (
    GoalCriterionGuard,
)
from zeekagent.modules.agent.internal.verification.report_receipt_guard import ReportReceiptGuard
from zeekagent.modules.agent.internal.verification.verification_output import (
    VerificationOutputFormat,
)


@pytest.mark.parametrize("identity", ["damaged_hash", "local_id", "viewport_label"])
async def test_exact_service_identity_recovers_a_report_on_its_first_submission(identity):
    report, criteria = follow_up()
    first, second = criteria
    criteria[first] += " [Viewport: narrow, at most 480 CSS px.]"
    report["acceptance_items"][0].update(criterion_id=first, requirement=criteria[first])
    report["acceptance_items"][1].update(criterion_id=second, requirement=criteria[second])
    item = report["acceptance_items"][0]
    if identity == "damaged_hash":
        item["criterion_id"] = first[:-4]
    elif identity == "local_id":
        item["criterion_id"] = f"criterion:{sorted(criteria).index(first) + 1}"
        del item["requirement"]
    else:
        item["requirement"] = criteria[first].split(" [Viewport:")[0] + " [narrow]"
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        return ModelResponse(
            result=[AIMessage(content=json.dumps(report))], structured_response=report
        )

    result = await VerificationOutputFormat(
        receipt_lookup=available, require_items=True, required_criteria=criteria
    ).awrap_model_call(request(), handle)
    original = report["acceptance_items"]
    assert result.structured_response == {
        **report,
        "acceptance_items": [
            {**original[0], "criterion_id": first, "requirement": criteria[first]},
            original[1],
        ],
    }
    assert calls == 1


@pytest.mark.parametrize("case", ["ambiguous_text", "wrong_viewport", "changed_text", "conflict"])
def test_exact_resolution_never_changes_an_ambiguous_or_conflicting_binding(case):
    report, criteria = follow_up()
    first, second = criteria
    criteria[first] += " [Viewport: narrow, at most 480 CSS px.]"
    item = report["acceptance_items"][0]
    item.update(criterion_id=first[:-4], requirement=criteria[first])
    if case == "ambiguous_text":
        criteria[second] = criteria[first]
    elif case == "wrong_viewport":
        item.update(criterion_id=first, requirement=criteria[first].split(" [")[0] + " [desktop]")
    elif case == "changed_text":
        item["requirement"] = "Similar but weaker"
    else:
        item["criterion_id"] = second
    formatter = VerificationOutputFormat(require_items=True, required_criteria=criteria)
    if case in {"ambiguous_text", "changed_text"}:
        with pytest.raises(ValueError):
            formatter.validate_report(report)
    else:
        retained = formatter.validate_report(report)
        with pytest.raises(ValueError):
            GoalCriterionGuard(criteria).check(retained)


async def test_first_report_can_use_short_requirement_references_without_copying_hashes():
    report, criteria = follow_up()
    original = list(criteria.items())
    for item, (identifier, _) in zip(report["acceptance_items"], original, strict=True):
        item["requirement"] = "criterion:" + str(sorted(criteria).index(identifier) + 1)
    calls = 0

    async def handle(actual):
        nonlocal calls
        calls += 1
        return ModelResponse(
            result=[AIMessage(content=json.dumps(report))], structured_response=report
        )

    result = await VerificationOutputFormat(
        receipt_lookup=available, require_items=True, required_criteria=criteria
    ).awrap_model_call(request(), handle)
    items = result.structured_response["acceptance_items"]
    assert [(item["criterion_id"], item["requirement"]) for item in items] == original
    assert [item["evidence"] for item in items] == [
        item["evidence"] for item in report["acceptance_items"]
    ]
    assert calls == 1


def test_explicit_local_slots_disambiguate_equal_display_labels_without_guessing():
    report, criteria = follow_up()
    first, second = criteria
    criteria[second] = criteria[first]
    for item, key in zip(report["acceptance_items"], criteria, strict=True):
        item["criterion_id"] = f"criterion:{sorted(criteria).index(key) + 1}"
        item.pop("requirement")
    formatter = VerificationOutputFormat(require_items=True, required_criteria=criteria)
    bound = GoalCriterionGuard(criteria).check(formatter.validate_report(report))
    assert [(v.criterion_id, v.requirement) for v in bound.acceptance_items] == list(
        criteria.items()
    )
    assert [v.evidence for v in bound.acceptance_items] == [
        v["evidence"] for v in report["acceptance_items"]
    ]


def test_goal_patch_uses_stable_short_references_and_retains_original_requirements():
    report, criteria = follow_up()
    guard = GoalCriterionGuard(criteria)
    with pytest.raises(ValueError):
        guard.check(VerificationReport.model_validate(report))
    context = guard.context()
    alias = next(
        key for key, value in context["required"].items() if value == list(criteria.values())[1]
    )
    assert alias.startswith("criterion:") and len(alias) < 16
    fixed = guard.patch({"bindings": [{"criterion_id": alias, "item_index": 1}]})
    assert fixed.status == "passed"
    assert [item.requirement for item in fixed.acceptance_items] == list(criteria.values())
    assert [item.criterion_id for item in fixed.acceptance_items] == list(criteria)


async def test_receipt_correction_resolves_short_aliases_then_rechecks_authority():
    report = corrected_report()
    report["process_ids"].append("mistyped-receipt")
    report["acceptance_items"][0]["process_ids"].append("mistyped-receipt")
    guard = ReportReceiptGuard(available)
    assert await guard.check(VerificationReport.model_validate(report))
    context = guard.patch_context()
    aliases = context["references"]
    missing = next(key for key, value in aliases.items() if value == "mistyped-receipt")
    good = next(key for key, value in aliases.items() if value == "process-browser")
    fixed = guard.patch({"replacements": [{"unavailable_id": missing, "process_ids": [good]}]})
    assert fixed.process_ids == ["process-tests", "process-browser"]
    assert fixed.acceptance_items[0].process_ids == ["process-browser"]
    assert await guard.check(fixed) is None
    with pytest.raises(ValueError, match="Unknown"):
        guard.patch({"replacements": [{"unavailable_id": missing, "process_ids": ["receipt:999"]}]})
