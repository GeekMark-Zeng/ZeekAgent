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
