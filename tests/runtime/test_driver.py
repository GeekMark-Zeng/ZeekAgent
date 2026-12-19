"""Drive complete local runs through the managed native graph and persistent state."""

import json
from weakref import WeakKeyDictionary

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import wait_status
from tests.integration.test_models import binding, chat_stream
from zeekagent.adapters.engines.langgraph.agent.internal.application.runs import RunService
from zeekagent.adapters.engines.langgraph.driver import RunDriver
from zeekagent.adapters.engines.runtime.execution.internal.application.credentials import (
    CredentialService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.runtime import (
    RunConfigurationResolver,
)
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.event_log import EventLog, EventScope
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import SessionCreate
from zeekagent.domain.runs import TurnCreate
from zeekagent.service.bootstrap import create_app


@pytest.fixture
async def execution(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    from zeekagent.adapters.browser.api import browser_sdk_capability as browser

    # Driver tests use deterministic model/process transports. The real MCP sandbox
    # is exercised separately by integration tests and bundled runtime checks.
    monkeypatch.setattr(browser, "probe_browser_sdk", AsyncMock())
    settings = AppSettings(data_dir=tmp_path, pipeline={"verification": {"enabled": False}})
    connections = Connections(settings)
    await connections.open()
    assert connections.business is not None
    definition = binding("openai_chat").provider.model_dump(mode="json")
    # Execution fixtures need room for the full tool catalog, examples and multi-step receipts.
    # Context-limit tests configure their own smaller windows explicitly.
    definition["model_profiles"][0]["context_window_tokens"] = (
        32768 + definition["model_profiles"][0]["max_output_tokens"]
    )
    config = {
        "settings": {"default_model_ref": "test/test-model"},
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    path = tmp_path / "config.yaml"
    path.write_text(json.dumps(config), encoding="utf-8")
    runs = RunService(
        connections.business,
        settings,
        prepare_configuration=RunConfigurationResolver(connections.business, settings).prepare,
    )
    credentials = CredentialService(connections.business)
    session = await ResourceService(connections.business).create_session(
        SessionCreate(
            workspace_id=None,
            execution_mode="trusted_local",
            permission_level="full",
        ),
        "session",
    )
    requests = []

    def handle(request):
        payload = json.loads(request.content)
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering

            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                content=json_stream(with_steering(payload, decision("question"))).encode(),
            )
        requests.append(payload)
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=chat_stream().encode()
        )

    driver = RunDriver(
        runs,
        connections,
        settings,
        credentials,
        factory_builder=lambda authorize: ModelFactory(
            credentials, authorize, transport=httpx2.MockTransport(handle)
        ),
    )
    try:
        yield runs, driver, session.body["id"], requests, path, config
    finally:
        await driver.task_scheduler.close()
        await connections.close()


_admission_relations = WeakKeyDictionary()


async def accept(runs, session_id, key="run", **kwargs):
    if "development_action" not in kwargs and "development_id" not in kwargs:
        from zeekagent.adapters.storage.internal.persistence.development_repository import (
            list_developments,
        )

        choices = _admission_relations.setdefault(runs, {})
        identity = (session_id, key)
        if identity not in choices:
            async with runs.database.engine.connect() as connection:
                developments = await list_developments(connection, session_id)
            choices[identity] = (
                {"development_action": "continue", "development_id": developments[0].id}
                if developments
                else {}
            )
        kwargs = {**choices[identity], **kwargs}
    result = await runs.create_turn(
        session_id,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Hello"}]}, **kwargs),
        key,
    )
    return await runs.get(result.body["run_id"])


async def test_driver_completes_native_conversation_with_usage_phases_and_confirmed_checkpoint(
    execution,
):
    runs, driver, session_id, requests, _, _ = execution
    accepted = await accept(runs, session_id)
    claimed = await runs.claim("worker")
    await driver.execute(claimed)
    run = await runs.get(accepted.id)
    assert run.status == "succeeded"
    assert run.usage.total_tokens == 5
    assert run.checkpoint_sync == "confirmed"
    assert run.checkpoint_ref.thread_id == run.thread_id
    assert {phase.phase for phase in run.phases} == {
        "context",
        "intent",
        "execute",
        "verify",
        "fix",
        "response",
    }
    assert len(requests) == 1
    assert requests[0]["messages"][-1]["content"] == [{"type": "text", "text": "Hello"}]
    history = await HistoryService(runs.database).list_messages(
        session_id,
        role="assistant",
        invocation_id=None,
        limit=50,
        cursor=None,
        snapshot_cursor=None,
    )
    assert history.items[0]["content_blocks"][0]["text"] == "Hello"
    assert history.items[0]["status"] == "completed"
    log = EventLog(runs.database)
    scope = EventScope(run_id=run.id)
    cursor = await log.start(scope, cursor=None, initial="replay")
    events = (await log.read(scope, cursor)).events
    checkpoint = next(item for item in events if item.type == "checkpoint.confirmed")
    assert_design_schema("CheckpointEvent", checkpoint.model_dump(mode="json"))
    assert events[-1].type == "run.finished"
    assert (await ResourceService(runs.database).get_session(session_id)).active_run_id is None


async def test_busy_reject_does_not_queue_behind_an_unclaimed_turn(execution):
    runs, _, session_id, _, _, _ = execution
    await accept(runs, session_id, "first")
    with pytest.raises(ServiceError) as error:
        await accept(runs, session_id, "reject", busy_action="reject")
    assert error.value.code == ErrorCode.SESSION_BUSY


async def test_persisted_queued_run_is_executed_after_service_startup(execution):
    runs, driver, session_id, requests, _, _ = execution
    accepted = await accept(runs, session_id, "before-startup")
    await driver.connections.close()

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=chat_stream().encode()
        )

    app = create_app(driver.settings, model_transport=httpx2.MockTransport(respond))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            run = await wait_status(client, accepted.id, {"succeeded", "failed"})
    assert run["status"] == "succeeded"
    assert len(requests) == 1


async def test_provider_disabled_after_acceptance_is_not_contacted(execution):
    runs, driver, session_id, requests, path, document = execution
    accepted = await accept(runs, session_id, "disabled")
    document["providers"]["test"]["enabled"] = False
    path.write_text(json.dumps(document), encoding="utf-8")
    claimed = await runs.claim("worker")
    await driver.execute(claimed)
    assert (await runs.get(accepted.id)).status == "failed"
    assert requests == []
