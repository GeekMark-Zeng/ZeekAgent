"""Report presentation must not erase original tool provenance or broaden authority."""

from langchain_core.messages import AIMessage, ToolMessage

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_primary_collection import outcome
from tests.runtime.test_retained_review_handoff import reviewed_task
from zeekagent.domain.verification import VerificationReport
from zeekagent.modules.agent.internal.runtime.primary_collection import PrimaryEvidenceCollector


async def test_collection_preserves_original_tool_audit(execution, tmp_path, monkeypatch):
    import zeekagent.modules.agent.internal.runtime.primary_collection as module

    parent, snapshot, _, _, _, _ = await reviewed_task(execution, tmp_path, monkeypatch)
    original = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "id": "external",
                    "name": "run_shell",
                    "args": {"network_targets": ["example.com"]},
                }
            ],
        ),
        ToolMessage(
            content="Completed",
            tool_call_id="external",
            name="run_shell",
            additional_kwargs={"zeek_tool_observation": {"run_id": parent.run.id}},
        ),
    ]
    final = AIMessage(content="Collected current evidence.", id="collected-final")

    async def invoke(graph, state):
        return {
            "messages": [*state["messages"], final],
            "structured_response": VerificationReport.model_validate(outcome("blocked")),
        }

    monkeypatch.setattr(module, "create_agent", lambda *args, **kwargs: object())
    monkeypatch.setattr(module, "invoke_agent", invoke)
    result = await PrimaryEvidenceCollector(parent, object(), [])(
        {
            "baseline": snapshot,
            "checks": [],
            "reports": {},
            "intent": {},
        },
        original,
    )
    assert result.messages[:2] == original
    assert result.messages[-1] == final
    assert result.envelope is None
