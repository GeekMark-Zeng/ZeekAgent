"""Directory management and its receipt belong to the original conversation input."""

from pathlib import Path

from sqlalchemy import delete, func, select

from tests.api.contracts import assert_design_schema
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, key, open_local
from tests.api.test_session_starts import wait_job
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.tables import idempotency


async def submit(http, epoch, text, key_value, *, goal=None, **fields):
    route = f"{ROOT}/objectives/{goal}/inputs" if goal else f"{ROOT}/objectives"
    response = await http.post(
        route, json={"database_epoch": epoch, "text": text, **fields}, headers=key(key_value)
    )
    assert response.status_code == 202, response.text
    return response.json()


async def directory_message(http, receipt):
    response = await http.get(
        f"{ROOT}/objectives/{receipt['objective_id']}/inputs",
        params={"input_revision": receipt["input_revision"]},
    )
    assert response.status_code == 200
    (row,) = response.json()["items"]
    assert row["id"] == receipt["input_id"]
    assert row["delivery_state"] == "workspace_registration", row
    assert row["planning"] is None
    assert_design_schema("HyperInputSummary", row)
    (item,) = row["workspace_registrations"]
    return item


async def test_directory_command_commits_its_job_with_the_message_and_reopens_with_its_receipt(
    tmp_path,
):
    settings = AppSettings(data_dir=tmp_path / "service")
    target = tmp_path / "Harbor yard"
    text = f"\u8bf7\u5728\u201c{target}\u201d\u65b0\u5efa\u7a7a\u5de5\u4f5c\u533a\u3002"
    first = create_app(settings, start_executor=False)
    async with first.router.lifespan_context(first), open_local(first) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        receipt = await submit(
            http, epoch, text, "create", execution_settings={"verification_strategy": "goal"}
        )
        replay = await submit(
            http, epoch, text, "create", execution_settings={"verification_strategy": "goal"}
        )
        assert replay == receipt
        pending = await directory_message(http, receipt)
        assert pending["status"] == "queued" and pending["root_path"] == str(target)
        assert pending["job_id"] and not pending.get("workspace_id") and not target.exists()
        route = f"{ROOT}/objectives/{receipt['objective_id']}"
        assert (await http.get(route)).json().get("directory_status") == pending["status"]
    second = create_app(settings)
    async with second.router.lifespan_context(second), open_local(second) as http:
        job = await wait_job(http, pending["job_id"])
        assert job["status"] == "succeeded", job["diagnostics"]
        done = await directory_message(http, receipt)
        assert (done["outcome"], done["root_path"], done["workspace_id"]) == (
            "created",
            str(target),
            job["result"]["workspace_id"],
        )
        assert done["status"] == "succeeded" and list(target.iterdir()) == []
        again = await submit(
            http,
            epoch,
            f'Register the workspace at "{target}".',
            "second",
            goal=receipt["objective_id"],
        )
        followup = await directory_message(http, again)
        assert (await wait_job(http, followup["job_id"]))["status"] == "succeeded"
        reused = await directory_message(http, again)
        assert reused["outcome"] == "reused" and reused["workspace_id"] == done["workspace_id"]
        assert await directory_message(http, receipt) == done
        assert (await http.get(route)).json().get("directory_status") == reused["outcome"]
        summary = (await http.get(ROOT + "/objectives")).json()["items"][0]
        assert summary.get("directory_status") == reused["outcome"] and "root_path" not in summary
        async with second.state.connections.engine.connect() as db:
            assert await db.scalar(select(func.count()).select_from(runs)) == 0
            assert (await db.scalars(select(jobs.c.kind))).all() == ["workspace_registration"] * 2
        await submit(
            http, epoch, "Review the Harbor delivery.", "project", goal=receipt["objective_id"]
        )
        assert (await http.get(route)).json().get("directory_status") is None
        assert await directory_message(http, receipt) == done
        chat = (await http.get(route)).json()["conversation_id"]
        transcript = f"{ROOT}/conversations/{chat}/inputs"
        original = (await http.get(transcript)).json()["items"]
        assert all("workspace_registrations" not in row for row in original)
        response = await http.get(transcript, params={"include_receipts": True})
        assert response.status_code == 200, response.text
        rows = response.json()["items"]
        assert [row["id"] for row in rows] == [row["id"] for row in original]
        assert {
            row["id"]: row["workspace_registrations"]
            for row in rows
            if "workspace_registrations" in row
        } == {
            receipt["input_id"]: [done],
            again["input_id"]: [reused],
        }


async def test_unavailable_directory_preserves_the_original_message_and_existing_plan_revision(
    tmp_path,
):
    service = create_app(AppSettings(data_dir=tmp_path / "service"), start_executor=False)
    target = tmp_path / "missing root"
    async with service.router.lifespan_context(service), open_local(service) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        project = await submit(http, epoch, "Review the delivery.", "project")
        route = f"{ROOT}/objectives/{project['objective_id']}"
        before = (await http.get(route)).json()
        item = await submit(
            http, epoch, f'Register the workspace at "{target}".', "missing", goal=before["id"]
        )
        failed = await directory_message(http, item)
        assert (failed["status"], failed["reason"], failed["root_path"]) == (
            "failed",
            "directory_missing",
            str(target),
        )
        assert not failed.get("workspace_id") and failed["message"] and not target.exists()
        after = (await http.get(route)).json()
        assert not after.get("directory_status")
        assert after["input_revision"] == before["input_revision"] and after["intent"] == "active"
        original = (await http.get(route + "/inputs")).json()["items"]
        assert [row["id"] for row in original] == [item["input_id"], project["input_id"]]
        assert not original[-1].get("workspace_registrations")
        assert (await http.get("/api/v1/workspaces")).json()["items"] == []


async def test_quoted_directory_command_preserves_punctuation_that_belongs_to_the_leaf(tmp_path):
    target = tmp_path / "Captain's yard'"
    app = create_app(AppSettings(data_dir=tmp_path / "service"))
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        source = await submit(http, epoch, f'Create an empty workspace at "{target}".', "name")
        receipt = await directory_message(http, source)
        result = await wait_job(http, receipt["job_id"])
        assert result["status"] == "succeeded" and Path(result["result"]["root_path"]) == target
        assert target.is_dir() and not (tmp_path / "Captain's yard").exists()


async def test_expired_input_cache_replays_the_original_directory_receipt_after_disabling(tmp_path):
    root = tmp_path / "office"
    root.mkdir()
    app = create_app(AppSettings(data_dir=tmp_path / "service"), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        state = await http.get(ROOT)
        epoch = state.json()["database_epoch"]
        text = f'Register the workspace at "{root}".'
        original = await submit(http, epoch, text, "request")
        before = await directory_message(http, original)
        assert (
            await http.patch(
                ROOT,
                json={"database_epoch": epoch, "enabled": False},
                headers={**key("off"), "If-Match": state.headers["etag"]},
            )
        ).is_success
        async with app.state.connections.business.transaction() as tx:
            await tx.connection.execute(
                delete(idempotency).where(idempotency.c.normalized_path == ROOT + "/objectives")
            )
        assert await submit(http, epoch, text, "request") == original
        assert await directory_message(http, original) == before


async def test_named_workspace_use_stays_in_normal_placement_instead_of_becoming_a_relative_path(
    tmp_path,
):
    app = create_app(AppSettings(data_dir=tmp_path / "service"), start_executor=False)
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        source = await submit(http, epoch, "Use the workspace Harbor.", "alias")
        (row,) = (await http.get(f"{ROOT}/objectives/{source['objective_id']}/inputs")).json()[
            "items"
        ]
        assert row["delivery_state"] == "pending" and not row.get("workspace_registrations")


async def test_only_the_named_directory_is_created_when_a_second_request_uses_its_prefix(tmp_path):
    app = create_app(AppSettings(data_dir=tmp_path / "service"))
    root = tmp_path / "ledger"
    named = tmp_path / "ledger-other"
    async with app.router.lifespan_context(app), open_local(app) as http:
        await enable_coordination(http)
        epoch = (await http.get(ROOT)).json()["database_epoch"]
        receipt = await submit(http, epoch, f'Create an empty workspace at "{named}".', "original")
        rejected = await http.post(
            ROOT + "/workspace-registrations",
            json={
                "database_epoch": epoch,
                "source_input_id": receipt["input_id"],
                "root_path": str(root),
                "create_directory": True,
            },
            headers=key("other"),
        )
        assert (
            rejected.status_code == 403
            and rejected.json()["error"]["details"]["reason"] == "path_not_in_user_input"
        )
        registered = await directory_message(http, receipt)
        assert (await wait_job(http, registered["job_id"]))["status"] == "succeeded"
        assert [r["root_path"] for r in (await http.get("/api/v1/workspaces")).json()["items"]] == [
            str(named)
        ]
        assert named.is_dir() and not root.exists()
