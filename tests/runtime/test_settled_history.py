"""Settled-history indexes preserve requirements, replies and unresolved effects."""

from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import HumanMessage

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_review_read_context import read_exchange
from zeekagent.adapters.engines.langgraph.context.internal.runtime.settled_history import (
    project_settled_history,
)
from zeekagent.adapters.storage.api.context_records import ContextRecord


@pytest.mark.parametrize(
    "kind",
    [
        "settled",
        "current",
        "unknown",
        "failed",
        "failed_process",
        "active_process",
        "timed_out_process",
        "unsettled_turn",
    ],
)
async def test_indexes_only_completed_prior_tool_exchanges(kind):
    original = HumanMessage(content="Keep all eight original requirements.", id="user")
    exchange = read_exchange("read", "source bytes\n" * 1000)
    exchange[0].id, exchange[1].id = "call", "result"
    records = {
        identifier: ContextRecord(
            identifier, 1, "digest", "current" if kind == "current" else "old", []
        )
        for identifier in ["call", "result"]
    }
    if kind == "failed":
        exchange[1].status = "error"
    if kind in {"failed_process", "active_process"}:
        import json

        exchange[1].content = json.dumps(
            {
                "status": "exited" if kind == "failed_process" else "running",
                "exit_code": 1 if kind == "failed_process" else None,
                "stdout": "required failure evidence " * 500,
            }
        )
    if kind == "unknown":
        exchange.pop()
    if kind == "timed_out_process":
        import json

        exchange[1].content = json.dumps(
            {
                "status": "exited",
                "exit_code": 0,
                "termination_reason": "timeout",
                "stdout": "partial output " * 1000,
            }
        )
    messages = [original, *exchange, HumanMessage(content="Explain only.", id="current")]
    original_values = [message.model_dump() for message in messages]
    publish = AsyncMock(return_value="archive")
    result, saved = await project_settled_history(
        messages,
        records,
        {},
        "current",
        publish,
        settled_turns=set() if kind == "unsettled_turn" else {"old"},
    )
    assert [message.model_dump() for message in messages] == original_values
    assert result[0] == original and result[-1] == messages[-1]
    if kind == "settled":
        assert saved > 10000
        assert "archive" in result[1].content
        assert {
            item["id"] for item in result[1].additional_kwargs["zeek_quoted_history_sources"]
        } == {"call", "result"}
        assert "source bytes" in publish.call_args.args[0]
    else:
        assert result == messages and saved == 0
        publish.assert_not_awaited()


async def test_quoted_evidence_rechecks_provenance_after_switching_provider():
    from tests.integration.test_models import binding
    from zeekagent.adapters.engines.langgraph.context.internal.runtime.native_history import (
        restore_native_history,
    )
    from zeekagent.domain.errors import ServiceError

    original = HumanMessage(
        content="Saved evidence",
        id="quote",
        additional_kwargs={
            "zeek_runtime_context": "quoted_history",
            "zeek_quoted_history_sources": [
                {"id": "source", "version": 1, "digest": "sha256:" + "a" * 64}
            ],
        },
    )
    with pytest.raises(ServiceError, match="sources changed"):
        await restore_native_history(
            [original],
            binding=binding("openai_chat"),
            artifacts=None,
            records={"source": ContextRecord("source", 2, "sha256:" + "b" * 64, "old", [])},
            aliases={},
        )


@pytest.mark.parametrize("kind", ["bound", "partial", "unknown", "unbound"])
async def test_phase_boundary_indexes_only_complete_explicitly_bound_sources(kind):
    before = read_exchange("before", "Earlier source.\n" * 500)
    after = read_exchange("after", "Current repair source.\n" * 500)
    for prefix, exchange in (("before", before), ("after", after)):
        exchange[0].id, exchange[1].id = prefix + "-call", prefix + "-result"
    records = {
        item.id: ContextRecord(item.id, 1, "digest", "current", []) for item in [*before, *after]
    }
    bound = {"before-call", "before-result"}
    if kind == "partial":
        bound.remove("before-result")
    elif kind == "unbound":
        bound.clear()
    elif kind == "unknown":
        before.pop()
    user = HumanMessage(content="Keep the original scope and correct only the defect.")
    messages = [user, *before, *after]
    publish = AsyncMock(return_value="saved-phase")
    result, saved = await project_settled_history(
        messages,
        records,
        {},
        "current",
        publish,
        settled_turns=set(),
        settled_source_ids=frozenset(bound),
    )
    assert result[0] == user and result[-2:] == after
    if kind == "bound":
        assert saved > 5000 and "saved-phase" in result[1].text
        assert "Earlier source." in publish.call_args.args[0]
    else:
        assert result == messages and saved == 0
        publish.assert_not_awaited()


async def test_coding_followup_indexes_old_reads_without_reexecution_or_history_mutation(
    execution,
    tmp_path,
):
    import json

    from tests.runtime.test_driver import accept
    from tests.runtime.test_file_tools import install_transport, messages, workspace_session
    from zeekagent.adapters.engines.langgraph.execution.internal.runtime.artifact_tools import (
        read_artifact,
    )
    from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
    from zeekagent.adapters.storage.internal.application.contexts import ContextService

    runs, driver, _, requests, configuration_path, configuration = execution
    configuration["settings"]["pipeline"] = {"intent": "off"}
    configuration_path.write_text(json.dumps(configuration))
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    source = "Keep collision and persistence behavior.\n" * 300
    (root / "file.txt").write_bytes(source.encode())
    install_transport(execution, [("read_file", {"path": "file.txt"})])
    first = await accept(runs, session, "first")
    await driver.execute(await runs.claim("first"))
    assert (await runs.get(first.id)).status == "succeeded"
    original = await messages(runs, session)
    count = len(requests)
    second = await accept(runs, session, "continue-coding")
    await driver.execute(await runs.claim("second"))
    assert (await runs.get(second.id)).status == "succeeded"
    assert len(requests) == count + 1
    assert "Keep collision and persistence behavior." not in json.dumps(requests[-1]["messages"])
    assert (await messages(runs, session))[: len(original)] == original
    context = await ContextService(runs.database).get(session_id=session)
    assert any(item.code == "settled_history_index" for item in context.diagnostics)
    quote = next(
        item for item in requests[-1]["messages"] if "Settled prior-task" in str(item["content"])
    )
    body = quote["content"] if isinstance(quote["content"], str) else quote["content"][0]["text"]
    reference = json.loads(body.split("\n", 1)[1])
    page = await read_artifact(
        ArtifactService(runs.database, driver.settings),
        session,
        {"artifact_id": reference["artifact_id"], "max_chars": 16384},
    )
    archived = json.loads(page["text"])
    assert json.loads(archived[1]["data"]["content"])["text"] == source
