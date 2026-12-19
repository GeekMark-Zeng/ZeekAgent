"""Independent workspaces verify their share of the common order against local evidence."""

import pytest

from zeekagent.domain.acceptance_outcomes import AssignedOutcome


def source(header):
    return "\n\n".join([header, "North: Build a ledger.", "South: Implement a scheduler."])


@pytest.mark.parametrize("language", ["english", "chinese"])
def test_receiver_contract_localizes_only_the_cohort_and_preserves_product_quantities(language):
    if language == "english":
        header = (
            "Build two offline projects in the following two registered workspaces, "
            "one work order per workspace. Each project must run two recovery checks "
            "and publish its README."
        )
        expected = ("one offline project", "two recovery checks", "README")
        collective = "two offline projects"
    else:
        header = (
            "\u8bf7\u5728 C:/Projects \u4e0b\u5df2\u6ce8\u518c\u7684\u4ee5\u4e0b\u4e24\u4e2a"
            "\u72ec\u7acb\u5de5\u4f5c\u533a\u5b9e\u9645\u5f00\u53d1\u4e24\u4e2a\u79bb\u7ebf\u9879\u76ee"
            "\uff0c\u6bcf\u7ec4\u4e00\u5f20\u5de5\u5355\uff0c\u4ec5\u5728\u5404\u81ea\u7684\u76ee\u5f55\u4ea4\u4ed8\u3002"
            "\u6bcf\u4e2a\u9879\u76ee\u5199 README \u548c\u4e24\u4e2a\u6062\u590d\u6d4b\u8bd5\u3002"
        )
        expected = (
            "\u4e00\u4e2a\u79bb\u7ebf\u9879\u76ee",
            "\u4e24\u4e2a\u6062\u590d\u6d4b\u8bd5",
            "README",
            "C:/Projects",
        )
        collective = "\u4e24\u4e2a\u79bb\u7ebf\u9879\u76ee"
    original = source(header)
    own = AssignedOutcome("input", 0, len(header), header)
    local = own.for_participant(original, "north", 2)
    assert all(word in local.label for word in expected) and collective not in local.label
    assert local.text == header and local.criterion_id != own.criterion_id
    assert local.criterion_id != own.for_participant(original, "south", 2).criterion_id
    assert own.for_participant(original, "north", 1) == own
    assert own.for_participant(original, "north", 3) == own


def test_single_owner_or_unmatched_count_cannot_relabel_an_original_requirement():
    header = (
        "Build five offline projects in the following two registered workspaces, "
        "one work order per workspace."
    )
    raw = source(header)
    own = AssignedOutcome("input", 0, len(header), header)
    assert own.for_participant(raw, "north", 2) == own
    other = "North: Build a ledger."
    start = raw.index(other)
    individual = AssignedOutcome("input", start, start + len(other), other)
    assert individual.for_participant(raw, "north", 2) == individual
