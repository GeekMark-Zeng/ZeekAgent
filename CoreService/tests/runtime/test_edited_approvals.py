"""Edited native tool calls receive new argument checks, effect identities, and review versions."""

import asyncio
import io
import json
import zipfile
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from tests.api.test_run_execution import wait_status
from tests.runtime.test_native_approvals import confirm_admission
from tests.runtime.test_native_approvals import reviewed as reviewed


async def decision(client, approval, action, key, **body):
    return await client.post(
        f"/api/v1/approvals/{approval['id']}/decisions",
        headers={"If-Match": f'"{approval["version"]}"', "Idempotency-Key": key},
        json={
            "expected_version": approval["request_version"],
            "action_digest": approval["action_digest"],
            "decision": action,
            "grant_scope": "none",
            **body,
        },
    )


async def next_review(client, run_id, version):
    async with asyncio.timeout(20):
        while True:
            values = (await client.get("/api/v1/approvals", params={"run_id": run_id})).json()[
                "items"
            ]
            pending = [
                value
                for value in values
                if value["status"] == "pending" and value["request_version"] == version
            ]
            run = (await client.get("/api/v1/runs/" + run_id)).json()
            if pending and run["status"] == "waiting_approval":
                return pending[0]
            assert run["status"] not in {"succeeded", "failed", "recovery_required"}, (run, values)
            await asyncio.sleep(0.01)


async def test_multiple_edits_preserve_native_resume_order_and_only_execute_final_arguments(
    reviewed,
):
    app, client, run, original, target, requests, *_ = reviewed
    assert "edit" in original["allowed_decisions"]
    assert original["editable_tool_name"] == "write_file"
    assert original["editable_args"]["path"] == str(target)
    assert "content" in original["argument_schema"]["properties"]
    target.write_text("External edit", encoding="utf-8")
    edited = {"path": str(target.parent / "second.txt"), "content": "Second content"}
    response = await decision(client, original, "edit", "edit-one", edited_args=edited)
    assert response.status_code == 200, response.text
    assert response.json()["approval"]["status"] == "superseded"
    await confirm_admission(client, response)
    current = await next_review(client, run["id"], 2)
    assert current["edited_from_approval_id"] == original["id"]
    assert current["editable_args"] == edited
    assert current["operation_id"] != original["operation_id"]
    assert not (target.parent / "second.txt").exists()
    final_args = {"path": str(target.parent / "third.txt"), "content": "Final content"}
    second = await decision(client, current, "edit", "edit-two", edited_args=final_args)
    assert second.status_code == 200, second.text
    final_review = await next_review(client, run["id"], 3)
    assert final_review["edited_from_approval_id"] == current["id"]
    approved = await decision(client, final_review, "approve", "approve-final")
    assert approved.status_code == 200, approved.text
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert target.read_text() == "External edit"
    assert not (target.parent / "second.txt").exists()
    assert (target.parent / "third.txt").read_text() == "Final content"
    assert len(requests) == 2
    tool = next(item for item in requests[-1]["messages"] if item["role"] == "tool")
    assert json.loads(tool["content"])["path"] == str(target.parent / "third.txt")
    assert json.loads(tool["content"])["reviewed_arguments"] == final_args
    operation = await app.state.operations.get(final_review["operation_id"])
    assert operation.status == "succeeded" and operation.edited_from_approval_id == current["id"]
    assert (await app.state.operations.get(original["operation_id"])).status == "not_started"
    assert (
        await decision(client, original, "edit", "edit-one", edited_args=edited)
    ).json() == response.json()
    assert (await decision(client, original, "approve", "stale-approval")).status_code == 412


async def test_edited_operation_remains_portable_with_the_published_workspace_schema(reviewed):
    from tests.api.test_installations import finished

    app, client, run, approval, target, *_ = reviewed
    response = await decision(
        client,
        approval,
        "edit",
        "portable-edit",
        edited_args={"path": str(target.parent / "portable.txt"), "content": "Portable edit"},
    )
    assert response.status_code == 200, response.text
    pending = await next_review(client, run["id"], 2)
    assert (await decision(client, pending, "approve", "portable-approve")).status_code == 200
    assert (await wait_status(client, run["id"], {"succeeded", "failed"}))["status"] == "succeeded"
    session = (await client.get("/api/v1/sessions/" + run["session_id"])).json()
    accepted = await client.post(
        f"/api/v1/workspaces/{session['workspace_id']}/exports",
        json={"selection": ["sessions"]},
        headers={"Idempotency-Key": "portable-export"},
    )
    assert accepted.status_code == 202, accepted.text
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded", job
    _, data = await app.state.artifacts.content(job["result"]["artifact_id"])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        document = json.loads(archive.read("workspace.json"))
    schema = json.loads(
        (Path(__file__).parents[3] / "Docs/reference/api/workspace-bundle.schema.json").read_text()
    )
    Draft202012Validator(schema).validate(document)
    assert any(
        operation.get("edited_from_approval_id") == approval["id"]
        for operation in document["sessions"][0]["operations"]
    )


@pytest.mark.parametrize(
    "arguments",
    [
        {"path": "x"},
        {"path": "x", "content": 42},
        {"path": "x", "content": "Text", "unexpected": True},
    ],
)
async def test_invalid_edits_leave_the_original_review_pending(reviewed, arguments):
    _, client, run, approval, target, *_ = reviewed
    response = await decision(client, approval, "edit", "invalid-edit", edited_args=arguments)
    assert response.status_code == 422, response.text
    current = (await client.get("/api/v1/approvals/" + approval["id"])).json()
    assert current["status"] == "pending" and current["version"] == approval["version"]
    assert not target.exists()


async def test_edited_review_survives_service_restart_without_repeating_the_original_call(tmp_path):
    import httpx
    import httpx2

    from tests.integrations.test_models import chat_stream
    from tests.runtime.test_native_approvals import reviewed_service
    from zeekagent.config import AppSettings
    from zeekagent.modules.service.bootstrap import create_app

    async with reviewed_service(tmp_path) as (_, client, run, approval, target, requests, *_):
        response = await decision(
            client,
            approval,
            "edit",
            "edit-before-stop",
            edited_args={
                "path": str(target.parent / "after-restart.txt"),
                "content": "Recovered edit",
            },
        )
        assert response.status_code == 200, response.text
        pending = await next_review(client, run["id"], 2)

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=chat_stream().encode()
        )

    restarted = create_app(
        AppSettings(data_dir=tmp_path / "core", pipeline={"verification": {"enabled": False}}),
        model_transport=httpx2.MockTransport(respond),
    )
    async with (
        restarted.router.lifespan_context(restarted),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(restarted), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        current = (await client.get("/api/v1/approvals/" + pending["id"])).json()
        approved = await decision(client, current, "approve", "approve-after-stop")
        assert approved.status_code == 200, approved.text
        final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
        assert final["status"] == "succeeded", final
        assert not target.exists()
        assert (target.parent / "after-restart.txt").read_text() == "Recovered edit"
        assert len(requests) == 2


async def test_editing_one_parallel_tool_preserves_the_other_decision_and_result(tmp_path):
    from tests.runtime.test_native_approvals import reviewed_service

    async with reviewed_service(
        tmp_path,
        [
            ("write_file", {"path": "new.txt", "content": "reviewed content"}),
            ("write_file", {"path": "sibling.txt", "content": "Sibling content"}),
        ],
    ) as (app, client, run, approval, target, requests, *_):
        values = (await client.get("/api/v1/approvals", params={"run_id": run["id"]})).json()[
            "items"
        ]
        sibling = next(value for value in values if value["id"] != approval["id"])
        edited = await decision(
            client,
            approval,
            "edit",
            "parallel-edit",
            edited_args={"path": str(target.parent / "edited.txt"), "content": "Edited content"},
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["resume_queued"] is False
        approved = await decision(client, sibling, "approve", "sibling-approve")
        assert approved.status_code == 200, approved.text
        pending = await next_review(client, run["id"], 2)
        response = await decision(client, pending, "approve", "edited-approve")
        assert response.status_code == 200, response.text
        final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
        assert final["status"] == "succeeded", final
        assert not target.exists()
        assert (target.parent / "sibling.txt").read_text() == "Sibling content"
        assert (target.parent / "edited.txt").read_text() == "Edited content"
        assert (await app.state.operations.get(sibling["operation_id"])).status == "succeeded"
        assert len([value for value in requests[-1]["messages"] if value["role"] == "tool"]) == 2
