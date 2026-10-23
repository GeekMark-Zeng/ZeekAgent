"""Question indexes preserve sources, user requirements and unresolved effects."""

from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import HumanMessage

from tests.runtime.test_review_read_context import read_exchange
from zeekagent.runtime.context_records import ContextRecord
from zeekagent.runtime.question_history import project_question_history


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
    ],
)
async def test_question_indexes_only_settled_prior_tool_exchanges(kind):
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
    result, saved = await project_question_history(messages, records, {}, "current", publish)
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
    from tests.integrations.test_models import binding
    from zeekagent.domain.errors import ServiceError
    from zeekagent.runtime.native_history import restore_native_history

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
