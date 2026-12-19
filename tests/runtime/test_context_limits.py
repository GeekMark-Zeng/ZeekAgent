"""Input admission counts the complete request without trimming conversation history."""

import json
from pathlib import Path

import httpx
import httpx2
import pytest
from langchain.agents.middleware import ModelRequest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel

from tests.api.test_memories import remember
from tests.api.test_run_execution import create_turn, wait_status
from tests.integration.test_models import binding
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import services
from tests.runtime.test_file_tools import install_transport, messages, workspace_session
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.context.internal.runtime.request_estimate import (
    estimate_parameters,
)
from zeekagent.adapters.engines.langgraph.ports.internal.runtime.context_limits import (
    estimate_input,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.service.bootstrap import create_app


@pytest.mark.parametrize("partial_binding", [False, True])
def test_preflight_counts_full_tools_when_an_adapter_hides_its_wire_schema(partial_binding):
    class Adapter(FakeListChatModel):
        def bind_tools(self, tools, **kwargs):
            if partial_binding:
                return self.bind(tools=[])
            raise NotImplementedError

    class Result(BaseModel):
        answer: str

    tools = [{"name": "lookup", "description": "Find an entry.", "parameters": {"type": "object"}}]
    request = ModelRequest(
        model=Adapter(responses=[]),
        messages=[HumanMessage(content="Find a record")],
        tools=tools,
        response_format=Result,
    )
    projected = estimate_input([request.messages], estimate_parameters(request))
    direct = estimate_input([request.messages], {"tools": tools, "response_format": Result})
    assert projected.tool_tokens == direct.tool_tokens > 0
    assert projected.format_tokens == direct.format_tokens > 0


def test_estimate_includes_system_tools_and_response_schema():
    group = [SystemMessage(content="System rules."), HumanMessage(content="Hello")]
    plain = estimate_input([group], {})
    complete = estimate_input(
        [group],
        {
            "tools": [{"name": "large_tool", "description": "x" * 4000}],
            "response_format": {"type": "json_schema", "schema": {"description": "y" * 800}},
        },
    )
    assert complete.message_tokens == plain.total
    assert complete.tool_tokens >= 1000
    assert complete.format_tokens >= 200
    assert complete.total == complete.message_tokens + complete.tool_tokens + complete.format_tokens


def test_input_diagnostic_separates_system_history_and_observed_tools():
    group = [SystemMessage(content="Rules " * 30), HumanMessage(content="Explain this code.")]
    result = estimate_input(
        [group, group],
        {
            "tools": [
                {"type": "function", "function": {"name": "read_file", "parameters": {}}},
                {"name": "search_content", "description": "Search the working copy."},
            ]
        },
    )
    details = result.diagnostic().details
    assert details["system_tokens"] > 0
    assert details["conversation_tokens"] > 0
    assert details["system_tokens"] + details["conversation_tokens"] == result.message_tokens
    assert details["tool_names"] == ["read_file", "search_content"]
    assert details["tools_parameter_present"] is True
    assert details["accounting_scope"] == "observed_request_estimate_not_provider_billing"


def test_unobserved_tools_are_distinct_from_an_explicitly_empty_tool_list():
    group = [[HumanMessage(content="Hello")]]
    unknown = estimate_input(group, {}).diagnostic().details
    empty = estimate_input(group, {"tools": []}).diagnostic().details
    assert unknown["tools_parameter_present"] is False
    assert empty["tools_parameter_present"] is True
    assert unknown["system_tokens"] == empty["system_tokens"] == 0


def test_image_estimate_counts_images_without_counting_base64_payload_length():
    def image(size):
        return HumanMessage(
            content=[
                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + "A" * size}}
            ]
        )

    assert estimate_input([[image(40)]], {}).total == estimate_input([[image(40000)]], {}).total
    assert estimate_input([[image(40)]], {}).total >= 85


def test_image_usage_calibrates_only_its_route_and_carrier_without_changing_text_admission():
    from zeekagent.domain.context_calibration import ImageCalibration, input_calibration_revision

    route = binding("openai_responses")
    switched = route.model_copy(
        update={
            "provider": route.provider.model_copy(update={"base_url": "https://other.example/v1"})
        }
    )
    assert input_calibration_revision(route) != input_calibration_revision(switched)
    pixels = {
        "type": "image_url",
        "image_url": {"url": "data:image/png;base64," + "A" * 4000, "detail": "high"},
    }
    group = [[ToolMessage(content=[pixels], tool_call_id="screen")]]
    plain = [[HumanMessage(content="Inspect the board.")]]
    calibration = ImageCalibration()
    text = estimate_input(plain, {})
    calibration.observe(text.total, text.image_inputs, text.total)
    first = estimate_input(group, {})
    measurement = first.total - 85 + 2800
    calibration.observe(first.total, first.image_inputs, measurement)
    restored = ImageCalibration.model_validate_json(calibration.model_dump_json())
    learned = estimate_input(group, {}, image_calibration=restored)
    assert learned.total == measurement
    assert learned.per_request == first.per_request
    assert estimate_input(plain, {}, image_calibration=restored).total == text.total
    user_image = [[HumanMessage(content=[pixels])]]
    assert (
        estimate_input(user_image, {}, image_calibration=restored).total
        == estimate_input(user_image, {}).total
    )


def test_batches_count_tool_and_format_overhead_for_each_request():
    group = [HumanMessage(content="Hello")]
    parameters = {"tools": [{"name": "tool"}], "response_format": {"type": "json_object"}}
    single = estimate_input([group], parameters)
    batch = estimate_input([group, group], parameters)
    assert batch.per_request == (single.total, single.total)
    assert batch.total == single.total * 2


def test_typed_response_schema_is_estimated_without_an_extra_model_call():
    class Result(BaseModel):
        answer: str

    estimate = estimate_input([[HumanMessage(content="Hello")]], {"response_format": Result})
    assert estimate.format_tokens > 0


def test_tool_call_arguments_are_counted_when_native_content_is_an_empty_list():
    message = AIMessage(
        content=[],
        tool_calls=[{"id": "call", "name": "write_file", "args": {"content": "x" * 12000}}],
    )
    estimate = estimate_input([[message, ToolMessage(content="done", tool_call_id="call")]], {})
    assert estimate.total >= 3000
    assert message.content == []


def test_embedded_tool_calls_are_not_counted_twice():
    call = {"id": "call", "name": "write_file", "args": {"content": "x" * 12000}}
    message = AIMessage(content=[{"type": "tool_call", **call}], tool_calls=[call])
    assert 3000 <= estimate_input([[message]], {}).total < 4000


def configure_limit(execution, value):
    path, document = execution[4:]
    document["providers"]["test"]["definition"]["model_profiles"][0]["context_window_tokens"] = (
        value
        + document["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"]
    )
    path.write_text(json.dumps(document), encoding="utf-8")


async def test_oversized_first_input_pauses_without_request_or_phantom_context(execution):
    runs, driver, session, requests, *_ = execution
    configure_limit(execution, 1)
    run = await accept(runs, session)
    configure_limit(execution, 16384)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "paused"
    assert requests == []
    assert not [item for item in await messages(runs, session) if item["role"] == "assistant"]
    with pytest.raises(ServiceError) as error:
        await ContextService(runs.database).get(session_id=session)
    assert error.value.code == ErrorCode.RESOURCE_NOT_FOUND


async def test_tool_definitions_alone_can_exceed_the_input_limit(execution, tmp_path):
    runs, driver, *_ = execution
    configure_limit(execution, 400)
    session = await workspace_session(execution, tmp_path / "project")
    requests = install_transport(execution, [("read_file", {"path": "file.txt"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "paused"
    assert requests == []


async def test_large_tool_result_keeps_full_history_and_uses_versioned_input_projection(
    execution, tmp_path
):
    runs, driver, *_ = execution
    # Fit the current tool catalog while still requiring projection of the full result.
    configure_limit(execution, 24000)
    session = await workspace_session(execution, tmp_path / "project")
    copy, _, _ = await services(execution, session)
    (Path(copy.root_path) / "large.txt").write_text("x" * 60000)
    requests = install_transport(execution, [("read_file", {"path": "large.txt"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(requests) == 2
    tools = [item for item in await messages(runs, session) if item["role"] == "tool"]
    assert len(tools) == 1
    assert "x" * 60000 in tools[0]["content_blocks"][0]["text"]
    context = await ContextService(runs.database).get(session_id=session)
    assert context.estimated_input_tokens < 24000
    from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService

    preview = next(item for item in context.diagnostics if item.code == "tool_output_preview")
    artifacts = ArtifactService(runs.database, driver.settings)
    artifact = await artifacts.get(preview.details["artifact_id"])
    assert artifact.byte_length >= 60000
    sent = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert len(sent["content"]) < 2500
    assert artifact.id in sent["content"]
    assert any(
        item.code == "context_token_estimate" and item.details["tool_tokens"] > 0
        for item in context.diagnostics
    )


@pytest.mark.parametrize("protocol", ["openai_chat", "openai_responses", "anthropic_messages"])
async def test_memory_is_included_before_each_protocol_budget_check(tmp_path, protocol):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx2.Response(500, json={"error": "Must not dispatch"})

    definition = binding(protocol).provider.model_dump(mode="json")
    definition["model_profiles"][0]["context_window_tokens"] = (
        600 + definition["model_profiles"][0]["max_output_tokens"]
    )
    (tmp_path / "config.yaml").write_text(
        json.dumps(
            {
                "settings": {"default_model_ref": "test/test-model"},
                "providers": {"test": {"enabled": True, "definition": definition}},
            }
        )
    )
    app = create_app(AppSettings(data_dir=tmp_path), model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            session = (
                await seed_session(
                    client,
                    json={"workspace_id": None, "execution_mode": "trusted_local"},
                    headers={"Idempotency-Key": "session"},
                )
            ).json()
            await remember(client, content="Python " + "fact " * 300)
            accepted = (await create_turn(client, session["id"], "query", text="Python")).json()
            final = await wait_status(client, accepted["run_id"], {"paused", "failed"})
            assert final["status"] == "paused"
            assert requests == []
            assert (
                await client.get(f"/api/v1/sessions/{session['id']}/context")
            ).status_code == 404
