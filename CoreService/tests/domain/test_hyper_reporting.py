import pytest

from zeekagent.domain.hyper_reporting import HyperDeliveryReporting, project_text, report_passages


@pytest.mark.parametrize(
    "text, fields",
    [
        (
            "Please list file versions and limitations in the final report.",
            ["versions", "limitations"],
        ),
        (
            "\u8bf7\u5728\u6700\u7ec8\u6c47\u603b\u4e2d\u5217\u51fa\u6587\u4ef6\u7248\u672c\u3001"
            "\u9a8c\u6536\u7ed3\u679c\u548c\u9650\u5236\u3002",
            ["versions", "verification", "limitations"],
        ),
    ],
)
def test_explicit_reporting_clauses_in_both_languages_retain_the_requested_fields(text, fields):
    passages = report_passages(text)
    assert HyperDeliveryReporting.combined(p.request for p in passages).fields == fields
    assert not project_text(text, [(p.start, p.end) for p in passages]).strip()


@pytest.mark.parametrize(
    "text",
    [
        'Write "In the final report, list versions." to README.',
        "> In the final report, list versions.\nWrite a final report in README.",
        "~~~\nIn the final report, list versions.\n~~~",
        "For North: in the final report, list versions.",
        "In the final report, list versions and change the parser.",
        "In the final report, list versions?",
    ],
)
def test_examples_questions_and_substantive_project_instructions_stay_with_their_original_scope(
    text,
):
    assert not report_passages(text)


@pytest.mark.parametrize(
    "instruction",
    [
        "\u5341\u4e8c\u6708\u5173\u8d26\u6f14\u7ec3\uff1a\u8bf7\u5b9e\u9645\u6d3e\u5de5\u5b8c\u6210\u53ea\u8bfb\u5ba1\u8ba1\uff0c\u7ed9\u503c\u73ed\u8d1f\u8d23\u4eba\u4e00\u4efd\u53ef\u636e\u4ee5\u51b3\u7b56\u7684\u9a8c\u6536\u62a5\u544a\u3002"
        "\u8ba9\u4ee5\u4e0b\u56db\u4e2a\u5de5\u4f5c\u533a\u5206\u522b\u8bfb\u53d6\u81ea\u5df1\u7684\u539f\u59cb\u6750\u6599\uff0c\u62a5\u544a\u5217\u51fa\u53d1\u73b0\u3001\u6570\u5b57\u53ca\u6587\u4ef6\u4f9d\u636e\u3002",
        "\u5341\u4e8c\u6708\u53d1\u5e03\u59d4\u5458\u4f1a\u8bf7\u4f60\u7ec4\u7ec7\u4e00\u6b21\u8de8\u5de5\u4f5c\u533a\u5019\u9009\u7248\u672c\u8bc4\u5ba1\u3002\u73b0\u5728\u6d3e\u5de5\uff0c\u4fdd\u6301\u53ea\u8bfb\uff0c\u7528\u53ef\u590d\u6838\u7684\u4e8b\u5b9e\u7ed9\u51fa\u4e0a\u7ebf\u6216\u6682\u7f13\u5efa\u8bae\u3002"
        "\u5728\u5404\u81ea\u5de5\u4f5c\u533a\u5b8c\u6210\u4e0b\u5217\u6838\u5bf9\u5e76\u6b63\u5f0f\u9a8c\u6536\u3002",
        "Coordinate the release review. "
        "Give the release manager a go/no-go recommendation based on the findings.",
    ],
)
def test_cross_workspace_decision_is_owned_by_the_coordinator_without_masking_project_work(
    instruction,
):
    local = 'In "C:/qa/accounts" audit the ledger against the policy.'
    extra = "Compare the two services by actually restoring a backup."
    source = instruction + "\n" + local + "\n" + extra
    passages = report_passages(source)
    work = project_text(source, [(p.start, p.end) for p in passages])
    assert work.strip() == local + "\n" + extra
    assert HyperDeliveryReporting.combined(p.request for p in passages).synthesis


def test_a_local_deliverable_with_decision_language_stays_with_the_workspace():
    source = (
        'In "C:/qa/ops" audit the policy.\n'
        "Write the final go/no-go recommendation to release.md and execute the rollback rehearsal."
    )
    assert not report_passages(source)
