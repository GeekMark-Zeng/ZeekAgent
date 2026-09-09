"""Container mounts cannot bypass read-only agent ceilings or change active-run mode."""

import pytest

from tests.api.test_mcp_container_connections import connect, create_resources
from tests.api.test_mcp_container_connections import container_api as container_api
from tests.integrations.test_models import binding
from tests.runtime.test_driver import accept as accept_run
from zeekagent.domain.mcp import McpTool, McpToolBinding
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.serialization import utc_now
from zeekagent.runtime.mcp_tools import McpTools


@pytest.mark.parametrize(
    "permission,writable,expected",
    [
        ("workspace_readonly", True, False),
        ("workspace_readonly", False, True),
        ("workspace_full", True, True),
    ],
)
async def test_a_readonly_tool_hint_does_not_authorize_a_writable_container_mount(
    container_api, permission, writable, expected
):
    app, client, _, _ = container_api
    server, session = await create_resources(client, writable=writable)
    now = utc_now()
    run = Run(
        id="run_scope",
        created_at=now,
        updated_at=now,
        turn_id="turn_scope",
        session_id=session["id"],
        thread_id="thread_scope",
        config_digest="sha256:" + "a" * 64,
        status="running",
        graph_version="zeek.core/1",
    )
    configuration = RunConfiguration(
        mode="build",
        model_ref=None,
        execution_mode="isolated",
        workspace_id=None,
        context_epoch=0,
        limits={},
        tool_permissions={"user": {"max_level": permission}},
    )
    tool = McpTool(
        id="mcp_tool_scope",
        created_at=now,
        updated_at=now,
        server_id=server["id"],
        name="echo",
        qualified_name="mcp:container:echo",
        input_schema={"type": "object"},
        catalog_digest="sha256:" + "b" * 64,
        annotations={"read_only_hint": True},
    )
    selected = McpToolBinding(server=await app.state.mcp_servers.get(server["id"]), tool=tool)
    assert (
        McpTools(app.state.mcp_connections, run, configuration, "invocation_scope").eligible(
            selected
        )
        is expected
    )


async def test_future_plan_mode_does_not_change_an_active_build_container_scope(container_api):
    from zeekagent.configuration.runtime import RunConfigurationResolver

    app, client, _, engine = container_api
    app.state.runs.prepare_configuration = RunConfigurationResolver(
        app.state.connections.business, app.state.mcp_connections.settings
    ).prepare
    server, session = await create_resources(client, writable=True)
    provider = await client.post(
        "/api/v1/providers",
        json={
            "write_scope": {"scope": "user"},
            "enabled": True,
            "definition": binding("openai_chat").provider.model_dump(mode="json"),
        },
        headers={"Idempotency-Key": "provider"},
    )
    assert provider.status_code == 201, provider.text
    patched = await client.patch(
        f"/api/v1/sessions/{session['id']}",
        json={"model_ref": "test/test-model"},
        headers={"If-Match": f'"{session["version"]}"'},
    )
    assert patched.status_code == 200, patched.text
    await accept_run(app.state.runs, session["id"], "build")
    run = await app.state.runs.claim("test-owner")
    assert run is not None
    first = await connect(client, server, session)
    assert first.status_code == 201, first.text
    current = (await client.get(f"/api/v1/sessions/{session['id']}")).json()
    changed = await client.patch(
        f"/api/v1/sessions/{session['id']}",
        json={"mode": "plan"},
        headers={"If-Match": f'"{current["version"]}"'},
    )
    assert changed.status_code == 200, changed.text
    preserved = await connect(client, server, session, "while-build-active")
    assert preserved.status_code == 201, preserved.text
    assert preserved.json()["job_id"] == first.json()["job_id"]
    await app.state.runs.finish(
        run.id, run.generation, "failed", "The manually held test run ended."
    )
    rejected = await connect(client, server, session, "now-plan")
    assert rejected.status_code == 403, rejected.text
    assert engine.created == []
