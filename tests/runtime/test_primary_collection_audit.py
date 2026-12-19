"""Report presentation must not erase original tool provenance or broaden authority."""

import json

from langchain.agents.middleware import ModelRequest, ModelResponse
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_primary_collection import outcome
from tests.runtime.test_retained_review_handoff import reviewed_task
from tests.runtime.test_review_read_context import SOURCE, artifact_exchange
from zeekagent.adapters.engines.langgraph.context.api.final_response_context import (
    FinalResponseContext,
)
from zeekagent.adapters.engines.langgraph.context.api.run_delivery_context import RunDeliveryContext
from zeekagent.adapters.engines.langgraph.verification.primary_collection import (
    PrimaryEvidenceCollector,
)
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.tool_permissions import RunExecutionLimit
from zeekagent.domain.verification import VerificationReport


async def test_collection_preserves_original_tool_audit(execution, tmp_path, monkeypatch):
    import zeekagent.adapters.engines.langgraph.verification.primary_collection as module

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
    assert result.messages[-1].model_dump(exclude={"additional_kwargs"}) == final.model_dump(
        exclude={"additional_kwargs"}
    )
    assert result.messages[-1].additional_kwargs == {
        "zeek_runtime_context": "verification_collection"
    }
    assert final.additional_kwargs == {}
    assert result.envelope is None


async def test_sim_collection_reuses_only_artifact_bytes_still_visible_in_this_request(
    execution, tmp_path, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.verification.primary_collection as module

    parent, snapshot, _, _, _, _ = await reviewed_task(execution, tmp_path, monkeypatch)
    parent.configuration = parent.configuration.model_copy(
        update={"harness": HarnessPolicy.select("sim", {}, {}, ())}
    )
    history = [
        *artifact_exchange("page", SOURCE[:1200]),
        *artifact_exchange("other", SOURCE[:1200], artifact_id="another-artifact"),
        *artifact_exchange("whole"),
    ]
    original = [m.model_dump() for m in history]
    observed = []

    async def invoke(graph, state):
        observed.extend(state["messages"])
        return {
            "messages": state["messages"],
            "structured_response": VerificationReport.model_validate(outcome("blocked")),
        }

    monkeypatch.setattr(module, "create_agent", lambda *args, **kwargs: object())
    monkeypatch.setattr(module, "invoke_agent", invoke)
    collected = await PrimaryEvidenceCollector(parent, object(), [])(
        {"baseline": snapshot, "checks": [], "reports": {}, "intent": {}}, history
    )
    page, other, whole = json.loads(observed[0].text.split("\n", 1)[1])["tool_evidence"]
    ref = json.loads(page["result"])
    assert ref.get("retained_read_tool_call_id") == whole["tool_call_id"] == "whole"
    assert (ref["offset"], ref["end_offset"]) == (0, 1200) and "text" not in ref
    assert page["result_digest"] == content_digest(history[1].text)
    assert other["result"] == history[3].text and whole["result"] == history[5].text
    assert [m.model_dump() for m in collected.messages] == original


async def test_managed_primary_collection_receives_the_current_registration(
    execution, tmp_path, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.verification.primary_collection as module

    parent, snapshot, _, _, _, _ = await reviewed_task(execution, tmp_path, monkeypatch)
    parent.run = parent.run.model_copy(
        update={
            "execution_limit": RunExecutionLimit(
                id="limit",
                work_item_id="work-item",
                mandate_id="mandate",
                mandate_revision=1,
                permission_level="workspace_full",
                source_passages_verified=True,
            )
        }
    )
    registration = '{"registered_workspace":{"work_item_id":"work-item","name":"North"}}'
    observed = []

    async def delivery(self, *, check_name, include_history):
        assert self.run.id == parent.run.id and check_name == "acceptance"
        assert not include_history
        return registration, []

    async def invoke(graph, state):
        observed.extend(message.text for message in state["messages"])
        return {
            "messages": state["messages"],
            "structured_response": VerificationReport.model_validate(outcome("blocked")),
        }

    monkeypatch.setattr(RunDeliveryContext, "outcomes", delivery)
    monkeypatch.setattr(module, "create_agent", lambda *args, **kwargs: object())
    monkeypatch.setattr(module, "invoke_agent", invoke)
    collected = await PrimaryEvidenceCollector(parent, object(), [])(
        {"baseline": snapshot, "checks": [], "reports": {}, "intent": {}}, []
    )
    assert any(registration in message for message in observed)
    assert collected.report.status == "blocked" and collected.envelope is None


async def test_sim_main_collection_keeps_the_original_assignment_slot_for_source_bindings(
    execution, tmp_path, monkeypatch
):
    from unittest.mock import AsyncMock

    import zeekagent.adapters.engines.langgraph.verification.primary_collection as module
    from tests.runtime.test_evidence_index import PID, command
    from zeekagent.adapters.storage.api.delivery_context import RunDeliveryQueries
    from zeekagent.domain.acceptance_outcomes import AssignedOutcome

    parent, snapshot, _, _, _, _ = await reviewed_task(execution, tmp_path, monkeypatch)
    parent.configuration = parent.configuration.model_copy(
        update={"harness": HarnessPolicy.select("sim", {}, {}, ())}
    )
    parent.run = parent.run.model_copy(
        update={
            "execution_limit": RunExecutionLimit(
                id="limit",
                work_item_id="work-item",
                mandate_id="mandate",
                mandate_revision=1,
                permission_level="workspace_full",
                source_passages_verified=True,
            )
        }
    )
    original = "Create an offline ledger. Confirm a restart keeps the records."
    assigned = AssignedOutcome("request", 0, len(original), original)
    old = outcome("blocked")
    old["acceptance_items"][0].update(criterion_id=assigned.criterion_id, requirement=original)
    seen = []

    def agent(*args, **kwargs):
        seen.extend(
            m for m in kwargs["middleware"] if isinstance(m, module.VerificationOutputFormat)
        )

    async def invoke(graph, state):
        return {"messages": state["messages"], "structured_response": old}

    monkeypatch.setattr(RunDeliveryQueries, "assigned_outcomes", AsyncMock(return_value=[assigned]))
    monkeypatch.setattr(RunDeliveryContext, "outcomes", AsyncMock(return_value=("", [])))
    row = {**command(), "snapshot_digest": snapshot["digest"]}
    monkeypatch.setattr(module, "reusable_processes", AsyncMock(return_value={PID: row}))
    monkeypatch.setattr(module, "create_agent", agent)
    monkeypatch.setattr(module, "invoke_agent", invoke)
    collection = await PrimaryEvidenceCollector(parent, object(), [])(
        {
            "baseline": snapshot,
            "checks": [],
            "reports": {"acceptance": {"report": old}},
            "intent": {},
        },
        [],
    )
    (output,) = seen
    assert output.required_criteria == {assigned.criterion_id: original}
    assert "source_bindings" in output.schema["properties"]
    assert collection.envelope is None


async def test_collection_format_repair_cannot_replace_the_user_delivery_request(
    execution, tmp_path, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.verification.primary_collection as module

    parent, snapshot, _, _, _, _ = await reviewed_task(execution, tmp_path, monkeypatch)
    user = HumanMessage(
        content="Build the guide and explain any unverified requirements.", id="user"
    )
    original = [user, AIMessage(content="The guide is saved.", id="handoff")]
    retry = HumanMessage(content="Return only AssertionCitationPatch: INTERNAL_PATCH_INSTRUCTION.")
    correction = AIMessage(content='{"patches": ["INTERNAL_PATCH_PAYLOAD"]}', id="correction")
    audit = ToolMessage(content="Original receipt content.", tool_call_id="receipt", id="audit")
    report = VerificationReport.model_validate(outcome("blocked"))

    async def invoke(graph, state):
        # Context replacement may return its own format-repair prompt with the report.
        return {
            "messages": [*state["messages"], audit, retry, correction],
            "structured_response": report,
        }

    monkeypatch.setattr(module, "create_agent", lambda *args, **kwargs: object())
    monkeypatch.setattr(module, "invoke_agent", invoke)
    collected = await PrimaryEvidenceCollector(parent, object(), [])(
        {"baseline": snapshot, "checks": [], "reports": {}, "intent": {}}, original
    )
    assert collected.messages[:2] == original
    assert [message.content for message in collected.messages[2:]] == [
        audit.content,
        retry.content,
        correction.content,
    ]
    assert collected.messages[-1].id == correction.id
    assert retry.additional_kwargs == correction.additional_kwargs == {}
    assert collected.report == report
    assert collected.envelope is None
    verdict = {"reports": {"acceptance": {"report": report.model_dump(mode="json")}}}
    kickoff = HumanMessage(
        content="Explain the saved result and remaining evidence gap.",
        additional_kwargs={"zeek_runtime_context": "final_response"},
    )

    async def deliver(request):
        assert request.messages == [user]
        assert "INTERNAL_PATCH" not in request.system_message.text
        assert "blocked" in request.system_message.text
        assert report.summary in request.system_message.text
        assert not request.tools
        return ModelResponse(result=[AIMessage(content="Saved; verification remains incomplete.")])

    delivered = await FinalResponseContext().awrap_model_call(
        ModelRequest(
            model=FakeListChatModel(responses=[]),
            messages=[*collected.messages, kickoff],
            state={"verification_evidence": verdict},
        ),
        deliver,
    )
    assert delivered.result[-1].text == "Saved; verification remains incomplete."
