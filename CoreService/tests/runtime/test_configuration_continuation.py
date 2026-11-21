"""Configuration changes respect admission snapshots across native pauses and restarts."""

import asyncio
import importlib
import json
import threading
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import httpx2
import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_permission_settings import patch
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_working_copies import create_session
from tests.integrations.test_models import binding, chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_native_approvals import decide
from tests.runtime.test_snapshot_continuation import answer
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


class ModelProbe:
    def __init__(self, first_tools=None):
        self.requests = []
        self.scheduled_tools = {1: first_tools or []}

    async def handle(self, request):
        body = json.loads(request.content)
        if "task_constraint" in json.dumps(body.get("response_format", {})):
            return httpx2.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text=json_stream(decision("question")),
            )
        self.requests.append(body)
        proposals = self.scheduled_tools.get(len(self.requests))
        response = (
            tool_stream(proposals)
            if proposals
            else chat_stream().replace("test-model", body["model"])
        )
        return httpx2.Response(200, headers={"Content-Type": "text/event-stream"}, text=response)


def configure(data_dir):
    definition = binding("openai_chat").provider.model_dump(mode="json")
    profile = definition["model_profiles"][0]
    profile.update(
        context_window_tokens=32768,
        reasoning=True,
        reasoning_effort="low",
        reasoning_effort_levels=["low", "high"],
    )
    definition["model_profiles"].append(
        {
            **profile,
            "name": "next-model",
            "reasoning_effort": "high",
            "max_output_tokens": 256,
            "context_window_tokens": 65536,
        }
    )
    document = {
        "settings": {
            "default_model_ref": "test/test-model",
            "pipeline": {"intent": "off", "verification": {"enabled": False}},
        },
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    (data_dir / "config.yaml").write_text(json.dumps(document), encoding="utf-8")


@asynccontextmanager
async def service(data_dir, probe):
    app = create_app(
        AppSettings(data_dir=data_dir), model_transport=httpx2.MockTransport(probe.handle)
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            yield app, client


async def terminal(client, run_id):
    run = await wait_status(client, run_id, {"succeeded", "failed", "paused", "recovery_required"})
    assert run["status"] == "succeeded", run
    return run


async def test_queued_turn_loads_its_native_adapter_once_without_starting_a_model_request(
    tmp_path, monkeypatch
):
    configure(tmp_path)
    probe = ModelProbe()
    started = asyncio.Event()
    release = threading.Event()
    loop = asyncio.get_running_loop()
    imports = []
    native_import = importlib.import_module

    def observe(name, package=None):
        if name == "langchain_openai":
            imports.append((name, threading.current_thread() is threading.main_thread()))
            loop.call_soon_threadsafe(started.set)
            assert release.wait(5)
        return native_import(name, package)

    async def parked(*args, **kwargs):
        return None

    async with service(tmp_path, probe) as (app, client):
        monkeypatch.setattr(app.state.runs, "claim", parked)
        monkeypatch.setattr(importlib, "import_module", observe)
        project = tmp_path / "project"
        project.mkdir()
        session, _ = await create_session(client, project)
        assert not started.is_set()
        try:
            first = await create_turn(
                client, session.json()["id"], "warm-first", text="Inspect totals."
            )
            assert first.status_code == 202, first.text
            await asyncio.wait_for(started.wait(), 2)
            second = await create_turn(
                client, session.json()["id"], "warm-second", text="Inspect counts."
            )
            assert second.status_code == 202, second.text
            for accepted in (first, second):
                run = (await client.get("/api/v1/runs/" + accepted.json()["run_id"])).json()
                assert run["status"] == "queued"
            assert imports == [("langchain_openai", False)] and not probe.requests
        finally:
            release.set()


@pytest.mark.parametrize("restart", [False, True])
async def test_review_and_queued_runs_keep_models_policy_and_epochs_after_defaults_change(
    tmp_path, restart
):
    await verify_configuration_continuation(tmp_path, restart)


async def verify_configuration_continuation(tmp_path, restart, *, configure_first_service=None):
    data = tmp_path / "core"
    data.mkdir()
    configure(data)
    target = tmp_path / "accepted.txt"
    probe = ModelProbe([("write_file", {"path": str(target), "content": "original proposal"})])
    project = tmp_path / "project"
    project.mkdir()

    async def finish(app, client, session, first, queued, future, approval, frozen):
        assert len(probe.requests) == 1
        assert (await decide(client, approval, "approve")).status_code == 200
        final = await terminal(client, first["run_id"])
        await terminal(client, queued["run_id"])
        await terminal(client, future["run_id"])
        assert final["thread_id"] == frozen["thread_id"]
        assert final["generation"] == frozen["generation"]
        assert final["config_digest"] == frozen["config_digest"]
        assert [request["model"] for request in probe.requests] == [
            "test-model",
            "test-model",
            "test-model",
            "next-model",
        ]
        assert [request["reasoning_effort"] for request in probe.requests] == [
            "low",
            "low",
            "low",
            "high",
        ]
        assert [request["max_completion_tokens"] for request in probe.requests] == [
            128,
            128,
            128,
            256,
        ]
        resumed, queued_request, next_request = probe.requests[1:]
        assert "OLD_CONTEXT" in json.dumps(resumed)
        assert "QUEUED_CONTEXT" not in json.dumps(resumed)
        assert "OLD_CONTEXT" in json.dumps(queued_request)
        assert "FUTURE_CONTEXT" not in json.dumps(queued_request)
        assert "FUTURE_CONTEXT" in json.dumps(next_request)
        assert "OLD_CONTEXT" not in json.dumps(next_request)
        assert "QUEUED_CONTEXT" not in json.dumps(next_request)
        assert "actual independent benefit" in json.dumps(next_request["messages"])
        assert "edit_file" in {tool["function"]["name"] for tool in next_request.get("tools", [])}
        context = (await client.get(f"/api/v1/sessions/{session['id']}/context")).json()
        assert_design_schema("Context", context)
        assert context["context_epoch"] == 1
        assert context["model_ref"] == "test/next-model"
        assert context["context_window_tokens"] == 65536
        assert context["reasoning_effort"] == "high"
        snapshot = (await client.get(f"/api/v1/runs/{first['run_id']}/snapshot")).json()
        invocation = next(item for item in snapshot["invocations"] if item["parent_id"] is None)
        original_context = (
            await client.get(f"/api/v1/invocations/{invocation['id']}/context")
        ).json()
        assert original_context["context_epoch"] == 0
        assert original_context["model_ref"] == "test/test-model"
        assert original_context["context_window_tokens"] == 32768
        assert original_context["max_output_tokens"] == 128
        assert original_context["reasoning_effort"] == "low"
        assert target.read_text() == "original proposal"
        operation = await app.state.operations.get(approval["operation_id"])
        assert operation.status == "succeeded"
        assert (
            await app.state.runs.configuration(queued["run_id"])
        ).agent_binding.definition.name == "zeekagent"
        assert (
            await app.state.runs.configuration(future["run_id"])
        ).agent_binding.definition.name == "zeekagent"

    async with service(data, probe) as (app, client):
        if configure_first_service is not None:
            configure_first_service(app)
        created, _ = await create_session(client, project)
        session = created.json()
        assert (
            await patch(
                client,
                f"/api/v1/sessions/{session['id']}",
                {"permission_level": "workspace_full"},
                "scope",
            )
        ).status_code == 200
        first = (await create_turn(client, session["id"], "first", text="OLD_CONTEXT")).json()
        frozen = await wait_status(client, first["run_id"], {"waiting_approval", "failed"})
        assert frozen["status"] == "waiting_approval", frozen
        approval = (
            await client.get(f"/api/v1/approvals/{frozen['pending_approval_ids'][0]}")
        ).json()
        queued = (await create_turn(client, session["id"], "queued", text="QUEUED_CONTEXT")).json()
        changed = await patch(
            client,
            f"/api/v1/sessions/{session['id']}",
            {"model_ref": "test/next-model"},
            "future-mode",
        )
        assert changed.status_code == 200, changed.text
        provider = (await client.get("/api/v1/providers")).json()["items"][0]
        definition = provider["definition"]
        definition["model_profiles"][0].update(
            reasoning_effort="high", max_output_tokens=512, context_window_tokens=49152
        )
        edited = await patch(
            client, f"/api/v1/providers/{provider['id']}", {"definition": definition}, "profile"
        )
        assert edited.status_code == 200, edited.text
        context = (await client.get(f"/api/v1/sessions/{session['id']}/context")).json()
        cleared = await client.post(
            f"/api/v1/sessions/{session['id']}/context/clear",
            json={"expected_context_version": context["version"]},
            headers={"If-Match": f'"{context["version"]}"', "Idempotency-Key": "clear"},
        )
        assert cleared.status_code == 200, cleared.text
        assert cleared.json()["effective_at"] == "next_turn"
        future = (await create_turn(client, session["id"], "future", text="FUTURE_CONTEXT")).json()
        if not restart:
            await finish(app, client, session, first, queued, future, approval, frozen)
    if restart:
        async with service(data, probe) as (app, client):
            await finish(app, client, session, first, queued, future, approval, frozen)


async def test_session_change_during_admission_rejects_without_caching_a_stale_turn(tmp_path):
    configure(tmp_path)
    probe = ModelProbe()
    async with service(tmp_path, probe) as (app, client):
        created = await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "session"},
        )
        session = created.json()
        prepared, proceed = asyncio.Event(), asyncio.Event()
        original = app.state.runs.prepare_configuration

        async def hold(current, request):
            configuration = await original(current, request)
            prepared.set()
            await proceed.wait()
            return configuration

        app.state.runs.prepare_configuration = hold
        task = asyncio.create_task(create_turn(client, session["id"], "raced"))
        try:
            await asyncio.wait_for(prepared.wait(), 5)
            result = await patch(
                client,
                f"/api/v1/sessions/{session['id']}",
                {"model_ref": "test/next-model"},
                "change",
            )
            assert result.status_code == 200, result.text
        finally:
            proceed.set()
        rejected = await task
        assert rejected.status_code == 409, rejected.text
        assert rejected.json()["error"]["code"] == "dependency_conflict"
        assert not (await client.get(f"/api/v1/sessions/{session['id']}/turns")).json()["items"]
        assert not probe.requests
        app.state.runs.prepare_configuration = original
        accepted = await create_turn(client, session["id"], "raced")
        assert accepted.status_code == 202, accepted.text
        await terminal(client, accepted.json()["run_id"])
        assert len(probe.requests) == 1 and probe.requests[0]["model"] == "next-model"
        assert (await create_turn(client, session["id"], "raced")).json() == accepted.json()


@pytest.mark.parametrize("scope", ["service", "workspace"])
async def test_explicit_null_skips_session_model_and_freezes_selected_default(tmp_path, scope):
    configure(tmp_path)
    probe = ModelProbe()
    async with service(tmp_path, probe) as (app, client):
        if scope == "workspace":
            root = tmp_path / "project"
            root.mkdir()
            created, _ = await create_session(client, root)
            session = created.json()
            configured = await patch(
                client,
                f"/api/v1/workspaces/{session['workspace_id']}/configuration",
                {"model_ref": "test/test-model"},
                "workspace-default",
            )
            assert configured.status_code == 200, configured.text
        else:
            session = (
                await seed_session(
                    client,
                    json={"workspace_id": None, "execution_mode": "trusted_local"},
                    headers={"Idempotency-Key": "session"},
                )
            ).json()
        assert (
            await patch(
                client,
                f"/api/v1/sessions/{session['id']}",
                {"model_ref": "test/next-model"},
                "session-model",
            )
        ).status_code == 200
        selected = await create_turn(client, session["id"], "explicit-null", model_ref=None)
        assert selected.status_code == 202, selected.text
        await terminal(client, selected.json()["run_id"])
        frozen = await app.state.runs.configuration(selected.json()["run_id"])
        assert frozen.model_binding.selection_source == scope
        assert probe.requests[-1]["model"] == "test-model"
        inherited = await create_turn(client, session["id"], "omitted-model")
        await terminal(client, inherited.json()["run_id"])
        assert probe.requests[-1]["model"] == "next-model"
        assert (
            await app.state.runs.configuration(inherited.json()["run_id"])
        ).model_binding.selection_source == "session"


@pytest.mark.parametrize("revocation", ["disabled", "endpoint"])
async def test_provider_revocation_after_restart_blocks_resume_without_fallback(
    tmp_path, revocation
):
    configure(tmp_path)
    probe = ModelProbe([("ask_user", {"prompt": "Choose the database."})])
    async with service(tmp_path, probe) as (_, client):
        session = (
            await seed_session(
                client,
                json={"workspace_id": None, "execution_mode": "trusted_local"},
                headers={"Idempotency-Key": "session"},
            )
        ).json()
        # Configure a working fallback before admission so revocation cannot silently use it.
        provider = (await client.get("/api/v1/providers")).json()["items"][0]
        primary = dict(provider["definition"])
        backup = {**primary, "name": "backup", "base_url": "https://backup.example/v1"}
        created = await client.post(
            "/api/v1/providers",
            json={"definition": backup, "enabled": True, "write_scope": {"scope": "user"}},
            headers={"Idempotency-Key": "backup"},
        )
        assert created.status_code == 201, created.text
        primary["fallback_model_refs"] = ["backup/test-model"]
        updated = await patch(
            client, f"/api/v1/providers/{provider['id']}", {"definition": primary}, "fallback"
        )
        assert updated.status_code == 200, updated.text
        accepted = (await create_turn(client, session["id"], "question")).json()
        waiting = await wait_status(client, accepted["run_id"], {"waiting_input", "failed"})
        assert waiting["status"] == "waiting_input", waiting
        question = (await client.get(f"/api/v1/runs/{waiting['id']}/questions")).json()["items"][0]
        change = (
            {"enabled": False}
            if revocation == "disabled"
            else {"definition": {**primary, "base_url": "https://changed.example/v1"}}
        )
        revoked = await patch(client, f"/api/v1/providers/{provider['id']}", change, "revoke")
        assert revoked.status_code == 200, revoked.text
    async with service(tmp_path, probe) as (_, client):
        assert len(probe.requests) == 1
        await answer(client, waiting["id"], question, "Use SQLite.")
        final = await wait_status(
            client, waiting["id"], {"succeeded", "failed", "paused", "recovery_required"}
        )
        assert final["status"] == "failed", final
        assert len(probe.requests) == 1
        assert final["thread_id"] == waiting["thread_id"]


async def test_hard_limit_revocation_survives_restart_and_overrides_saved_approval(tmp_path):
    data = tmp_path / "core"
    data.mkdir()
    configure(data)
    target = tmp_path / "blocked.txt"
    probe = ModelProbe([("write_file", {"path": str(target), "content": "must not be written"})])
    project = tmp_path / "project"
    project.mkdir()
    async with service(data, probe) as (_, client):
        created, _ = await create_session(client, project)
        session = created.json()
        assert (
            await patch(
                client,
                f"/api/v1/sessions/{session['id']}",
                {"permission_level": "workspace_full"},
                "scope",
            )
        ).status_code == 200
        accepted = (await create_turn(client, session["id"], "review")).json()
        waiting = await wait_status(client, accepted["run_id"], {"waiting_approval", "failed"})
        assert waiting["status"] == "waiting_approval", waiting
        approval = (
            await client.get(f"/api/v1/approvals/{waiting['pending_approval_ids'][0]}")
        ).json()
        revoked = await patch(
            client,
            f"/api/v1/sessions/{session['id']}",
            {"permission_level": "workspace_readonly"},
            "revoke",
        )
        assert revoked.status_code == 200, revoked.text
    async with service(data, probe) as (app, client):
        assert (await decide(client, approval, "approve")).status_code == 200
        await terminal(client, waiting["id"])
        assert len(probe.requests) == 2
        tool_result = next(
            item for item in probe.requests[-1]["messages"] if item["role"] == "tool"
        )
        assert "workspace bound" in tool_result["content"]
        assert (await app.state.operations.get(approval["operation_id"])).status == "not_started"
        assert not target.exists()


async def test_relaxing_agent_permissions_does_not_expand_a_queued_run_but_new_turn_can_write(
    tmp_path,
):
    data = tmp_path / "core"
    data.mkdir()
    configure(data)
    target = tmp_path / "first.txt"
    probe = ModelProbe([("write_file", {"path": str(target), "content": "approved"})])
    probe.scheduled_tools[3] = [("write_file", {"path": "queued.txt", "content": "forbidden"})]
    probe.scheduled_tools[5] = [("write_file", {"path": "future.txt", "content": "allowed"})]
    project = tmp_path / "project"
    project.mkdir()
    async with service(data, probe) as (_, client):
        created, _ = await create_session(client, project)
        session = created.json()
        definition = {"name": "zeekagent", "type": "main", "extends": "builtin"}
        created_agent = await client.post(
            "/api/v1/agents",
            json={"definition": definition, "write_scope": {"scope": "user"}},
            headers={"Idempotency-Key": "agent"},
        )
        assert created_agent.status_code == 201
        agent_path = f"/api/v1/agents/{created_agent.json()['id']}"
        assert (
            await patch(
                client,
                f"/api/v1/sessions/{session['id']}",
                {"permission_level": "workspace_full"},
                "scope",
            )
        ).status_code == 200
        first = (await create_turn(client, session["id"], "first")).json()
        waiting = await wait_status(client, first["run_id"], {"waiting_approval", "failed"})
        assert waiting["status"] == "waiting_approval", waiting
        approval = (
            await client.get(f"/api/v1/approvals/{waiting['pending_approval_ids'][0]}")
        ).json()
        restricted = await patch(
            client,
            agent_path,
            {"definition": {**definition, "permission": "workspace_readonly"}},
            "restrict",
        )
        assert restricted.status_code == 200, restricted.text
        queued = (await create_turn(client, session["id"], "queued")).json()
        relaxed = await patch(
            client,
            agent_path,
            {"definition": {**definition, "permission": "full"}},
            "relax",
        )
        assert relaxed.status_code == 200, relaxed.text
        assert (await decide(client, approval, "approve")).status_code == 200
        await terminal(client, first["run_id"])
        await terminal(client, queued["run_id"])
        assert len(probe.requests) == 4
        denied = next(
            item for item in reversed(probe.requests[3]["messages"]) if item["role"] == "tool"
        )
        assert "prohibited" in denied["content"]
        future = (await create_turn(client, session["id"], "future")).json()
        await terminal(client, future["run_id"])
        assert len(probe.requests) == 6
        copy = (await client.get(f"/api/v1/working-copies/{session['working_copy_id']}")).json()
        root = Path(copy["root_path"])
        assert target.read_text() == "approved"
        assert not (root / "queued.txt").exists()
        assert (root / "future.txt").read_text() == "allowed"
