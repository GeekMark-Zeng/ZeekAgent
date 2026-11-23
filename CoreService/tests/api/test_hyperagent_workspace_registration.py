"""Host-owned directory management is bound to the original local user's instruction."""

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import delete

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_session_starts import wait_job
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.tables import idempotency

REGISTER = ROOT + "/workspace-registrations"


@pytest.fixture
async def host(tmp_path):
    app = create_app(AppSettings(data_dir=tmp_path / "service"))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        yield http


async def original(http, message, request_key="objective"):
    state = (await http.get(ROOT)).json()
    accepted = await http.post(
        ROOT + "/objectives",
        json={"database_epoch": state["database_epoch"], "text": message},
        headers=key(request_key),
    )
    assert accepted.status_code == 202, accepted.text
    return {
        "database_epoch": state["database_epoch"],
        "source_input_id": accepted.json()["input_id"],
    }


async def outcome(http, response):
    assert response.status_code == 202, response.text
    job = await wait_job(
        http, response.json()["job_id"], ("succeeded", "failed", "recovery_required")
    )
    assert job["status"] == "succeeded", job["diagnostics"]
    assert job["run_id"] is None
    assert_design_schema("Job", job)
    return job["result"]


async def test_same_request_registers_existing_folder_once_and_another_source_reuses_it(
    host, tmp_path
):
    root = tmp_path / "existing project"
    root.mkdir()
    source = await original(host, f'Register the workspace at "{root}".')
    body = {**source, "root_path": str(root)}
    first, retry = await asyncio.gather(
        *(host.post(REGISTER, json=body, headers=key("register")) for _ in range(2))
    )
    saved = await outcome(host, first)
    assert retry.json() == first.json()
    assert (saved["outcome"], Path(saved["root_path"])) == ("registered", root)
    other = await original(host, f'Use the workspace at "{root}".', "second")
    reused = await outcome(
        host,
        await host.post(REGISTER, json={**other, "root_path": str(root)}, headers=key("reuse")),
    )
    assert (reused["outcome"], reused["workspace_id"]) == ("reused", saved["workspace_id"])
    changed = await host.post(
        REGISTER, json={**body, "create_directory": True}, headers=key("register")
    )
    assert changed.status_code == 409
    assert [w["id"] for w in (await host.get("/api/v1/workspaces")).json()["items"]] == [
        saved["workspace_id"]
    ]
    assert (await host.get("/api/v1/sessions")).json()["items"] == []


async def test_create_requires_an_explicit_original_request_for_this_exact_folder(host, tmp_path):
    target = tmp_path / "empty project"
    source = await original(host, f'Create an empty workspace at "{target}".')
    body = {**source, "root_path": str(target), "create_directory": True}
    saved = await outcome(
        host, await host.post(REGISTER, json=body, headers=key("create-directory"))
    )
    assert saved["outcome"] == "created"
    assert Path(saved["root_path"]) == target and list(target.iterdir()) == []
    assert (await host.get(f"/api/v1/workspaces/{saved['workspace_id']}")).json()[
        "root_path"
    ] == str(target)
    assert (await host.get("/api/v1/sessions")).json()["items"] == []


@pytest.mark.parametrize(
    "message,create,reason",
    [
        ("Use the workspace at {path}.", False, "directory_missing"),
        ("Use the workspace at {path}.", True, "directory_creation_not_authorized"),
        ("Do not create an empty workspace at {path}.", True, "directory_creation_not_authorized"),
        (
            "Inspect the request to create an empty workspace at {path}-other.",
            True,
            "path_not_in_user_input",
        ),
    ],
)
async def test_a_mentioned_missing_folder_is_never_implicitly_created(
    host, tmp_path, message, create, reason
):
    root = tmp_path / "missing"
    source = await original(host, message.format(path=root))
    response = await host.post(
        REGISTER,
        json={**source, "root_path": str(root), "create_directory": create},
        headers=key("untrusted"),
    )
    assert (
        response.status_code in (403, 422)
        and response.json()["error"]["details"]["reason"] == reason
    ), response.text
    assert not root.exists()
    assert (await host.get("/api/v1/workspaces")).json()["items"] == []


async def test_negated_registration_of_an_existing_directory_is_not_a_grant(host, tmp_path):
    root = tmp_path / "existing"
    root.mkdir()
    source = await original(host, f'Do not register the workspace at "{root}".')
    response = await host.post(
        REGISTER, json={**source, "root_path": str(root)}, headers=key("negated")
    )
    assert response.status_code == 403, response.text
    assert (await host.get("/api/v1/workspaces")).json()["items"] == []


async def test_relative_creation_is_bound_to_the_base_in_the_original_instruction(host, tmp_path):
    parent = tmp_path / "chosen base"
    parent.mkdir()
    source = await original(
        host, f'Create an empty workspace named "Harbor" relative to "{parent}".'
    )
    body = {**source, "root_path": "Harbor", "base_path": str(parent), "create_directory": True}
    rejected = await host.post(
        REGISTER, json={**body, "base_path": str(tmp_path)}, headers=key("other-base")
    )
    assert rejected.status_code == 403, rejected.text
    result = await outcome(host, await host.post(REGISTER, json=body, headers=key("relative")))
    assert Path(result["root_path"]) == parent / "Harbor"
    assert not (tmp_path / "Harbor").exists()


@pytest.mark.parametrize("known", [True, False], ids=["identity-recorded", "effect-uncertain"])
async def test_restart_after_real_mkdir_only_resumes_with_a_confirmed_directory_identity(
    tmp_path, monkeypatch, known
):
    root = tmp_path / "new root"
    settings = AppSettings(data_dir=tmp_path / "service")
    first = create_app(settings, start_executor=False)
    async with first.router.lifespan_context(first), open_local(first) as http:
        await enable_coordination(http)
        source = await original(http, f'Create an empty workspace at "{root}".')
        body = {**source, "root_path": str(root), "create_directory": True}
        accepted = await http.post(REGISTER, json=body, headers=key("durable"))
        assert accepted.status_code == 202, accepted.text
        job_id = accepted.json()["job_id"]
        lease = await first.state.jobs.claim_next({"workspace_registration"})
        assert lease and lease.job.id == job_id
        if known:
            await first.state.workspace_registrations.execute(lease)
        else:

            async def interrupted_after_mkdir(*args, **kwargs):
                raise asyncio.CancelledError

            with monkeypatch.context() as patch:
                patch.setattr(first.state.operations, "record_result", interrupted_after_mkdir)
                with pytest.raises(asyncio.CancelledError):
                    await first.state.workspace_registrations.execute(lease)
        assert root.is_dir() and not (await http.get("/api/v1/workspaces")).json()["items"]
        previous_identity = root.stat()
        (root / "owner-note.txt").write_text("preserve me", encoding="utf-8")
    second = create_app(settings)
    async with second.router.lifespan_context(second), open_local(second) as http:
        retry = await http.post(REGISTER, json=body, headers=key("durable"))
        assert retry.json() == accepted.json()
        job = await wait_job(http, job_id, ("succeeded", "failed", "recovery_required"))
        assert job["status"] == ("succeeded" if known else "recovery_required"), job["diagnostics"]
        registered = (await http.get("/api/v1/workspaces")).json()["items"]
        if known:
            assert job["result"]["outcome"] == "created"
            assert [w["id"] for w in registered] == [job["result"]["workspace_id"]]
        else:
            assert registered == []
        assert root.stat().st_ino == previous_identity.st_ino
        assert (root / "owner-note.txt").read_text(encoding="utf-8") == "preserve me"


async def test_directory_substituted_after_admission_does_not_get_registered_at_startup(tmp_path):
    root = tmp_path / "work"
    root.mkdir()
    settings = AppSettings(data_dir=tmp_path / "service")
    first = create_app(settings, start_executor=False)
    async with first.router.lifespan_context(first), open_local(first) as http:
        await enable_coordination(http)
        source = await original(http, f'Register the workspace at "{root}".')
        accepted = await http.post(
            REGISTER, json={**source, "root_path": str(root)}, headers=key("bound")
        )
        assert accepted.status_code == 202, accepted.text
    root.rename(tmp_path / "previous work")
    root.mkdir()
    second = create_app(settings)
    async with second.router.lifespan_context(second), open_local(second) as http:
        job = await wait_job(http, accepted.json()["job_id"])
        assert (
            job["status"] == "failed"
            and job["diagnostics"][-1]["details"]["reason"] == "directory_changed"
        ), job
        assert (await http.get("/api/v1/workspaces")).json()["items"] == []


@pytest.mark.parametrize("control", ["pause", "disable", "supersede"])
async def test_queued_creation_obeys_current_authority_after_restart(tmp_path, control):
    root = tmp_path / "must stay absent"
    settings = AppSettings(data_dir=tmp_path / "service")
    first = create_app(settings, start_executor=False)
    async with first.router.lifespan_context(first), open_local(first) as http:
        await enable_coordination(http)
        source = await original(http, f'Create an empty workspace at "{root}".')
        submitted = await http.post(
            REGISTER,
            json={**source, "root_path": str(root), "create_directory": True},
            headers=key("queued"),
        )
        assert submitted.status_code == 202
        objective = (await http.get(ROOT + "/objectives")).json()["items"][0]["id"]
        item = ROOT + "/objectives/" + objective
        epoch = {"database_epoch": source["database_epoch"]}
        if control == "disable":
            state = await http.get(ROOT)
            changed = await http.patch(
                ROOT,
                json={**epoch, "enabled": False},
                headers={**key("disable"), "If-Match": state.headers["etag"]},
            )
        elif control == "pause":
            detail = await http.get(item)
            changed = await http.post(
                item + "/pause",
                json=epoch,
                headers={**key("pause"), "If-Match": detail.headers["etag"]},
            )
        else:
            changed = await http.post(
                item + "/inputs",
                json={**epoch, "text": "Review the existing results."},
                headers=key("replace"),
            )
        assert changed.is_success, changed.text
    second = create_app(settings)
    async with second.router.lifespan_context(second), open_local(second) as http:
        job = await wait_job(http, submitted.json()["job_id"])
        assert job["status"] == "failed" and job["diagnostics"][-1]["details"]["reason"] in {
            "source_changed",
            "coordination_disabled",
        }, job
        assert not root.exists() and (await http.get("/api/v1/workspaces")).json()["items"] == []


async def test_file_and_service_storage_do_not_become_workspace_roots(host, tmp_path):
    target = tmp_path / "existing-file"
    target.write_text("owner data", encoding="utf-8")
    for folder, reason in [(target, "not_directory"), (tmp_path / "service", "service_storage")]:
        source = await original(host, f'Register the workspace at "{folder}".', reason)
        response = await host.post(
            REGISTER, json={**source, "root_path": str(folder)}, headers=key(reason)
        )
        assert (
            response.status_code in (403, 422)
            and response.json()["error"]["details"]["reason"] == reason
        )
    assert target.read_text(encoding="utf-8") == "owner data"
    assert (await host.get("/api/v1/workspaces")).json()["items"] == []


async def test_os_refusal_before_creating_a_folder_reports_a_known_failure(
    host, tmp_path, monkeypatch
):
    from zeekagent.modules.service.internal.application import (
        hyper_workspace_registration as management,
    )

    root = tmp_path / "unwritable"

    def denied(_binding):
        raise PermissionError("The host denied creating this directory.")

    monkeypatch.setattr(management, "create_empty_child", denied)
    source = await original(host, f'Create an empty workspace at "{root}".')
    accepted = await host.post(
        REGISTER,
        json={**source, "root_path": str(root), "create_directory": True},
        headers=key("denied"),
    )
    assert accepted.status_code == 202
    job = await wait_job(host, accepted.json()["job_id"], ("failed", "recovery_required"))
    assert (
        job["status"] == "failed"
        and job["diagnostics"][-1]["details"]["reason"] == "directory_inaccessible"
    )
    assert not root.exists()


async def test_cached_receipt_can_expire_without_reopening_a_stopped_registration(tmp_path):
    root = tmp_path / "already known"
    root.mkdir()
    app = create_app(AppSettings(data_dir=tmp_path / "service"))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        source = await original(http, f'Register the workspace at "{root}".')
        body = {**source, "root_path": str(root)}
        registered = await http.post(REGISTER, json=body, headers=key("stable-key"))
        saved = await outcome(http, registered)
        objective = (await http.get(ROOT + "/objectives")).json()["items"][0]["id"]
        route = ROOT + "/objectives/" + objective
        current = await http.get(route)
        stopped = await http.post(
            route + "/stop",
            json={"database_epoch": source["database_epoch"]},
            headers={**key("stop"), "If-Match": current.headers["etag"]},
        )
        assert stopped.is_success, stopped.text
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                delete(idempotency).where(idempotency.c.normalized_path == REGISTER)
            )
        replay = await http.post(REGISTER, json=body, headers=key("stable-key"))
        assert (replay.status_code, replay.json()) == (202, registered.json()), replay.text
        new = await http.post(REGISTER, json=body, headers=key("fresh-key"))
        assert new.status_code == 409
        assert [w["id"] for w in (await http.get("/api/v1/workspaces")).json()["items"]] == [
            saved["workspace_id"]
        ]
