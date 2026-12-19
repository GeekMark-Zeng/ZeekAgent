"""Execution failures expose actionable categories without exception or model content."""

import json

import pytest
from langchain.agents.structured_output import (
    MultipleStructuredOutputsError,
    StructuredOutputValidationError,
)
from langchain_core.exceptions import ModelError
from langchain_core.messages import AIMessage

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.failure_diagnostics import (
    execution_failure_diagnostic,
)
from zeekagent.adapters.engines.langgraph.ports.internal.runtime.context_limits import (
    ContextInputLimit,
)
from zeekagent.adapters.storage.internal.application.execution_reads import ExecutionReads
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.domain.errors import ErrorCode, ServiceError


@pytest.mark.parametrize("metadata_key", ["finish_reason", "stop_reason"])
def test_native_structured_truncation_uses_only_allowlisted_metadata(metadata_key):
    error = StructuredOutputValidationError(
        "private-schema-name",
        ValueError("private-parser-input"),
        AIMessage(
            content="private-output",
            response_metadata={metadata_key: "max_tokens", "provider_secret": "private-secret"},
        ),
    )
    diagnostic = execution_failure_diagnostic(error)
    assert diagnostic.code == "model_structured_output_invalid"
    assert diagnostic.details == {"reason": "response_truncated"}
    assert "output token limit" in diagnostic.message
    assert "private" not in diagnostic.model_dump_json()


def test_multiple_structured_outputs_does_not_publish_model_tool_names():
    error = MultipleStructuredOutputsError(
        ["private-schema-one", "private-schema-two"], AIMessage(content="private-output")
    )
    diagnostic = execution_failure_diagnostic(error)
    assert diagnostic.details == {"reason": "multiple_responses"}
    assert "multiple structured responses" in diagnostic.message
    assert "private" not in diagnostic.model_dump_json()


def test_responses_api_incomplete_output_reports_truncation():
    error = StructuredOutputValidationError(
        "ConversationSummary",
        ValueError("private-parser-input"),
        AIMessage(
            content="",
            response_metadata={
                "status": "incomplete",
                "incomplete_details": {"reason": "max_output_tokens"},
            },
        ),
    )
    diagnostic = execution_failure_diagnostic(error)
    assert diagnostic.details == {"reason": "response_truncated"}
    assert "output token limit" in diagnostic.message


def test_known_service_error_keeps_its_public_diagnostic():
    error = ServiceError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "The execution dependency is unavailable.",
        503,
        details={"reason": "dependency_unavailable"},
    )
    diagnostic = execution_failure_diagnostic(error)
    assert diagnostic.code == "dependency_unavailable"
    assert diagnostic.message == error.message
    assert diagnostic.details == error.details


def test_known_model_error_does_not_publish_provider_details():
    diagnostic = execution_failure_diagnostic(ModelError("private-provider-error"))
    assert diagnostic.code == "model_request_failed"
    assert diagnostic.message == "The model request failed."
    assert diagnostic.details == {}


def test_context_overflow_keeps_its_recovery_diagnostic():
    diagnostic = execution_failure_diagnostic(ContextInputLimit("test/model", 4096, 2048))
    assert diagnostic.code == "context_input_limit"
    assert diagnostic.details == {
        "reason": "context_input_limit",
        "model_ref": "test/model",
        "estimated_input_tokens": 4096,
        "max_input_tokens": 2048,
    }
    assert "Reduce the context" in diagnostic.message


@pytest.mark.parametrize(
    ("finish_reason", "reason"),
    [("stop", "invalid_response"), ("length", "response_truncated")],
)
async def test_structured_failure_is_actionable_in_run_and_attempt_without_raw_response(
    execution, finish_reason, reason
):
    runs, driver, session, requests, path, document = execution
    document["settings"]["pipeline"] = {"intent": "always"}
    profile = document["providers"]["test"]["definition"]["model_profiles"][0]
    profile["structured_output"] = True
    path.write_text(json.dumps(document), encoding="utf-8")
    sensitive_output = "private-provider-output-do-not-publish-as-error"

    async def respond(payload):
        return (
            chat_stream()
            .replace("Hello", sensitive_output)
            .replace('"finish_reason": "stop"', f'"finish_reason": "{finish_reason}"')
        )

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("invalid-structured-output"))
    run = await runs.get(accepted.id)
    assert run.status == "failed"
    assert len(requests) == (2 if finish_reason == "length" else 1)
    assert not any(phase.phase == "execute" for phase in run.phases)

    attempts = await ExecutionReads(runs.database).page(
        run.id, "attempts", limit=50, cursor=None, snapshot_cursor=None
    )
    attempt = next(item for item in attempts.items if item["kind"] == "graph")
    diagnostic = attempt["error"]
    assert diagnostic["code"] == (
        "model_capability_unsupported"
        if finish_reason == "length"
        else "model_structured_output_invalid"
    )
    assert diagnostic["details"]["reason"] == reason
    if finish_reason == "length":
        assert "provider truncated" in diagnostic["message"].lower()
        # The native structured parser raises at the finish frame, before the usage frame.
        assert diagnostic["details"]["reported_output_tokens"] is None
        assert diagnostic["details"]["progress_retained"] is True
    else:
        assert "structured" in diagnostic["message"].lower()
        assert "retry" in diagnostic["message"].lower()
    assert sensitive_output not in json.dumps(diagnostic)

    log = EventLog(runs.database)
    scope = EventScope(run_id=run.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    events = (await log.read(scope, cursor)).events
    finished = next(item for item in events if item.type == "run.finished")
    assert finished.payload["reason"] == diagnostic["message"]


async def test_unknown_graph_failure_does_not_publish_exception_details(execution, monkeypatch):
    runs, driver, session, *_ = execution

    async def fail(*args):
        raise RuntimeError("private-token-and-provider-payload")

    monkeypatch.setattr(driver, "_iteration", fail)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("unknown-failure"))
    assert (await runs.get(accepted.id)).status == "failed"
    log = EventLog(runs.database)
    scope = EventScope(run_id=accepted.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    events = (await log.read(scope, cursor)).events
    finished = next(item for item in events if item.type == "run.finished")
    assert finished.payload["reason"] == "Graph execution failed."


async def test_missing_credential_is_rejected_before_creating_a_run(execution):
    runs, _, session, requests, path, document = execution
    document["providers"]["test"]["definition"]["credential_ref"] = "credential_missing"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ServiceError) as rejected:
        await accept(runs, session)
    assert rejected.value.code.value == "credential_unavailable"
    assert rejected.value.details == {
        "reason": "credential_missing",
        "configuration_required": "credential_ref",
    }
    assert await runs.claim("missing-credential") is None
    assert requests == []
