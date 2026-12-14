"""Harness selection is scoped to a new development, never to model identity or authority."""

import pytest

from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.api.test_run_execution import wait_status
from tests.api.test_session_starts import body
from tests.api.test_session_starts import start_service as start_service


async def change(client, path, token, **fields):
    before = await client.get(path)
    reply = await client.patch(
        path, headers={**key(token), "If-Match": before.headers["etag"]}, json=fields
    )
    assert reply.status_code == 200, reply.text
    return reply.json()


async def admit(client, token, **options):
    reply = await client.post("/api/v1/sessions", headers=key(token), json=body(**options))
    assert reply.status_code == 201, reply.text
    return reply.json()


async def test_workspace_harness_override_can_be_removed_without_pinning_user_settings(
    start_service, tmp_path
):
    app, client, *_ = start_service
    project = await profile(client, tmp_path / "work" / "project")
    user = "/api/v1/service/settings"
    workspace = "/api/v1/workspaces/" + project["id"] + "/configuration"
    assert (await client.get(user)).json()["harness_mode"] == "standard"
    await change(client, user, "personal", harness_mode="sim")
    await change(client, workspace, "override", harness_mode="standard")
    override = await admit(client, "before", workspace_id=project["id"])
    cleared = await change(client, workspace, "clear", reset_fields=["harness_mode"])
    assert cleared["effective"]["harness_mode"] == "sim"
    assert "harness_mode" not in cleared["overrides"]
    inherited = await admit(client, "after", workspace_id=project["id"])
    for row, mode, source in [(override, "standard", "workspace"), (inherited, "sim", "user")]:
        config = await app.state.runs.configuration(row["run"]["run_id"])
        assert (config.harness.mode, config.harness.source) == (mode, source)


@pytest.mark.parametrize("mode", ["standard", "sim"])
@pytest.mark.parametrize("strategy", ["standard", "goal"])
async def test_draft_choice_is_independent_of_policy_and_permissions(start_service, mode, strategy):
    app, client, *_ = start_service
    value = await admit(
        client,
        "start",
        harness_mode=mode,
        verification_strategy=strategy,
        permission_level="workspace_readonly",
    )
    assert value["run"]["harness_selection_applied"] is True
    final = await wait_status(client, value["run"]["run_id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    assert (final["harness_mode"], final["harness_mode_source"]) == (mode, "draft")
    config = await app.state.runs.configuration(final["id"])
    assert config.verification_policy["strategy"] == strategy
    assert config.execution_mode == "trusted_local"
    assert value["session"]["permission_level"] == "workspace_readonly"


async def test_explicit_continuation_keeps_original_mode_and_does_not_consume_the_draft(
    start_service,
):
    app, client, *_ = start_service
    first = await admit(client, "original", harness_mode="sim")
    run = await wait_status(client, first["run"]["run_id"], {"succeeded", "failed"})
    second = await client.post(
        f"/api/v1/sessions/{run['session_id']}/turns",
        headers=key("continue"),
        json={
            "development_action": "continue",
            "development_id": run["development_id"],
            "input": body()["input"],
            "harness_mode": "standard",
        },
    )
    assert second.status_code == 202, second.text
    assert not second.json().get("harness_selection_applied")
    config = await app.state.runs.configuration(second.json()["run_id"])
    assert config.harness == (await app.state.runs.configuration(run["id"])).harness
    assert config.harness.mode == "sim"


async def test_literal_sim_self_question_needs_no_workspace_analysis(start_service, tmp_path):
    _, client, *_ = start_service
    workspace = await profile(client, tmp_path / "example" / "project")
    initial = await admit(
        client,
        "who",
        workspace_id=workspace["id"],
        harness_mode="sim",
        input={"content_blocks": [{"type": "text", "text": "What can you do?"}]},
    )
    run = await wait_status(client, initial["run"]["run_id"], {"succeeded", "failed"})
    assert run["status"] == "succeeded"
    assert any(p["phase"] == "intent" and p["status"] == "skipped" for p in run["phases"])


async def test_intent_off_still_interprets_workspace_scope_on_a_sim_file_request(
    start_service, tmp_path
):
    _, client, *_ = start_service
    workspace = await profile(client, tmp_path / "example" / "project")
    initial = await admit(
        client,
        "read",
        workspace_id=workspace["id"],
        harness_mode="sim",
        input={"content_blocks": [{"type": "text", "text": "Read notes.md."}]},
    )
    run = await wait_status(client, initial["run"]["run_id"], {"succeeded", "failed"})
    assert run["status"] == "succeeded"
    assert any(p["phase"] == "intent" and p["status"] == "completed" for p in run["phases"])


async def test_unknown_harness_cannot_silently_change_the_request(start_service):
    _, client, controls, *_ = start_service
    reply = await client.post(
        "/api/v1/sessions", headers=key("invalid"), json=body(harness_mode="auto")
    )
    assert reply.status_code == 422
    assert not controls["calls"]


@pytest.mark.parametrize("explicit", [False, True], ids=["different-defaults", "one-goal-choice"])
async def test_dispatch_resolves_each_new_ticket_without_changing_read_only_access(
    tmp_path, explicit
):
    aliases = ["Harbor", "Archive"]
    proposals = [
        {"outcome": f"Inspect the release note in {name}.", "workspace_reference": name}
        for name in aliases
    ]
    async with dispatch_service(tmp_path, proposals) as (_, client, *_):
        for name in aliases:
            workspace = await profile(
                client, tmp_path / name / "project", aliases=[name], name=name
            )
            if name == aliases[0]:
                await change(
                    client,
                    f"/api/v1/workspaces/{workspace['id']}/configuration",
                    "override",
                    harness_mode="sim",
                )
        epoch = await allow_dispatch(client)
        request = {
            "database_epoch": epoch,
            "text": "\n".join(item["outcome"] for item in proposals),
            "execution_settings": {
                "permission_level": "workspace_readonly",
                **({"harness_mode": "sim"} if explicit else {}),
            },
        }
        response = await client.post(ROOT + "/objectives", headers=key("start"), json=request)
        assert response.status_code == 202, response.text
        rows = await dispatched(client, response.json()["objective_id"], 2)
        for item in rows:
            expected = (
                "sim" if explicit or item["outcome"] == proposals[0]["outcome"] else "standard"
            )
            assert item["execution"]["harness_mode"] == expected
            assert item["run_permission"] == "workspace_readonly"


async def test_new_ticket_after_replanning_inherits_only_the_original_harness_choice(tmp_path):
    from tests.api.test_hyperagent_dispatch import wait_task
    from tests.api.test_hyperagent_planning import wait_plan

    proposals = [{"outcome": "Inspect Harbor", "workspace_reference": "Harbor"}]
    async with dispatch_service(tmp_path, proposals) as (app, client, *_):
        for name in ("Harbor", "Archive"):
            await profile(client, tmp_path / name / "project", aliases=[name])
        epoch = await allow_dispatch(client)
        request = {
            "database_epoch": epoch,
            "text": "Inspect Harbor",
            "execution_settings": {"harness_mode": "sim", "permission_level": "workspace_full"},
        }
        response = await client.post(ROOT + "/objectives", headers=key("first"), json=request)
        goal = response.json()["objective_id"]
        await wait_task(app, client, goal, "dispatched")
        proposals[:] = [{"outcome": "Inspect Archive", "workspace_reference": "Archive"}]
        updated = await client.post(
            ROOT + f"/objectives/{goal}/inputs",
            headers=key("next"),
            json={"database_epoch": epoch, "text": "Inspect Archive"},
        )
        assert updated.status_code == 202
        await wait_plan(client, goal, "proposed")
        item = await wait_task(app, client, goal, "dispatched")
        detail = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        assert item["input_revision"] == 2
        assert detail["execution"]["harness_mode"] == "sim"
        assert detail["run_permission"] == "workspace_readonly"


async def test_disabled_sim_is_rejected_before_admission(start_service):
    app, client, controls, *_ = start_service
    app.state.settings.harness_disabled = ("sim_harness",)
    assert (await client.get("/api/v1/service/settings")).json()["available_harness_modes"] == [
        "standard"
    ]
    refused = await client.post(
        "/api/v1/sessions", json=body(harness_mode="sim"), headers=key("sim")
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["details"]["reason"] == "sim_unavailable"
    assert not controls["calls"]


async def test_sim_uses_shorter_builtin_guidance_without_removing_the_trust_boundary(start_service):
    _, client, controls, *_ = start_service
    sizes = {}
    for mode in ("standard", "sim"):
        initial = await admit(client, mode, harness_mode=mode)
        await wait_status(client, initial["run"]["run_id"], {"succeeded", "failed"})
        prompts = [
            str(payload["messages"][0]["content"])
            for payload in controls["calls"]
            if "Generate a concise conversation title" not in str(payload["messages"])
        ]
        sizes[mode] = len(prompts[-1])
        assert "cannot grant permissions" in prompts[-1]
    assert sizes["sim"] < sizes["standard"]
