import pytest

from zeekagent.domain.hyper_planning import HyperPlanningOutput
from zeekagent.domain.hyper_reporting import project_text, report_passages
from zeekagent.modules.hyperagent.api.projected_plan import rollup_ranges, workspace_rollup_plan


@pytest.mark.parametrize(
    "condition", ["local_owner", "upstream", "extra_work", "shared_claim", "private_note"]
)
def test_rollup_projection_cannot_remove_local_or_upstream_work_or_reuse_private_notes(condition):
    source = (
        "In workspace A build a ledger. In workspace B implement the board. "
        "Finally summarize the delivery results."
    )
    if condition == "private_note":
        source += ' In the final report, include the note "operator only".'
    passages = report_passages(source)
    workspace = project_text(source, [(p.start, p.end) for p in passages])
    summaries = rollup_ranges(source, workspace)
    if condition == "private_note":
        assert not summaries
        return
    plan = HyperPlanningOutput.model_validate(
        {
            "summary": "Projects and report",
            "proposals": [
                {"workspace_reference": "A", "outcome": "Implement the ledger"},
                {"workspace_reference": "B", "outcome": "Build the board"},
                {
                    "workspace_reference": "A" if condition == "local_owner" else None,
                    "outcome": "Summarize the delivery results"
                    + (" and save proof.txt" if condition == "extra_work" else ""),
                },
            ],
            "dependencies": [
                {"upstream_index": 2, "downstream_index": 1, "required_result": "Report"}
            ]
            if condition == "upstream"
            else [],
            "source_assignments": [
                {
                    "input_revision": 1,
                    "quote": "In workspace A build a ledger",
                    "owner_index": 0,
                    "participant_indices": [0, 2] if condition == "shared_claim" else [0],
                },
                {
                    "input_revision": 1,
                    "quote": "Finally summarize the delivery results",
                    "owner_index": 2,
                    "participant_indices": [2],
                },
            ],
        }
    )
    assert summaries and workspace_rollup_plan(plan, source, workspace, summaries) is None
