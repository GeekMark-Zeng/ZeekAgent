"""A fresh instruction can reopen its deferred task and the prerequisites it really needs."""

import asyncio
import json
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass

import httpx
import pytest
from sqlalchemy import update

from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
    wait_task,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, wait_plan
from tests.api.test_hyperagent_targets import placements
from tests.api.test_hyperagent_task_controls import change as control_task
from tests.api.test_hyperagent_workspace_policy import change, policy_url
from tests.integration.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import work_items
from zeekagent.adapters.storage.internal.persistence.transactions import Database

NAMES = ["Inspect the shipping statement", "Inspect the cover proof", "Inspect the foldout map"]


@dataclass
class DeferredRelease:
    client: httpx.AsyncClient
    db: Database
    goal: str
    epoch: str
    tasks: list[dict]
    original: dict
    held: dict
    claims: list[dict]
    checks: list[list[str]]
    calls: Counter

    @property
    def path(self):
        return f"{ROOT}/objectives/{self.goal}"

    async def task(self, index):
        return (await self.client.get(f"{ROOT}/tasks/{self.tasks[index]['id']}")).json()

    async def wait_for_run(self, index):
        async with asyncio.timeout(15):
            while True:
                changed = self.db.events_committed
                task = await self.task(index)
                if task.get("run_id"):
                    return task
                await changed.wait()

    async def control_cover(self, name):
        return await control_task(
            self.client,
            f"{ROOT}/tasks/{self.tasks[1]['id']}",
            name,
            self.epoch,
            name + "-cover",
            version=self.tasks[1]["version"] if name == "resume" else None,
        )

    async def submit(self, text):
        return await self.client.post(
            self.path + "/inputs",
            headers=key("autumn"),
            json={"database_epoch": self.epoch, "text": text},
        )

    async def open_workspaces(self):
        for workspace, hold in self.held.items():
            result = await change(self.client, workspace, hold, "inherit", "allow-" + workspace)
            assert result.status_code == 200, result.text

    async def final(self):
        async with asyncio.timeout(15):
            while True:
                changed = self.db.events_committed
                detail = (await self.client.get(self.path)).json()
                if detail["closure"] == "completed":
                    return detail["completion"]
                await changed.wait()


@asynccontextmanager
async def deferred_release(root, *, needs_map=False):
    spaces = [root / name / "project" for name in ("Shipping", "Cover", "Map")]
    originals = [
        f'Inspect the dispatch note in "{spaces[0]}".',
        f'Optional: verify the cover in "{spaces[1]}".',
        f'Optional: verify the foldout in "{spaces[2]}".',
    ]
    plan = [
        dict(outcome=name, workspace_reference=str(path))
        for name, path in zip(NAMES, spaces, strict=True)
    ]
    claims = [
        dict(input_revision=1, quote=text, owner_index=i, participant_indices=[i])
        for i, text in enumerate(originals)
    ]
    checks = [[text] for text in originals]
    calls = Counter()

    async def reply(body):
        content = json.dumps(body["messages"])
        (owner,) = [i for i, name in enumerate(NAMES) if name in content]
        calls[owner] += 1
        if calls[owner] == 1:
            return tool_stream([("read_file", {"path": "note.txt"})])
        if calls[owner] == 2:
            proof = submission(paths=["note.txt"])
            template = proof["report"]["acceptance_items"][0]
            proof["report"]["acceptance_items"] = [
                {**template, "requirement": text, "evidence_kind": "inspection"}
                for text in checks[owner]
            ]
            return tool_stream([("submit_verification", proof)])
        return chat_stream()

    edges = [link(2, 1, "Verified map artwork")] if needs_map else []
    async with dispatch_service(
        root,
        plan,
        source_assignments=claims,
        main_reply=reply,
        verification_requested=True,
        dependencies=edges,
    ) as (app, client, *_):
        held = {}
        for index, space in enumerate(spaces):
            workspace = (await register(client, space, space.parent.name))["id"]
            (space / "note.txt").write_text(space.parent.name, encoding="utf-8")
            if index:
                observed = await client.get(policy_url(workspace))
                hold = await change(client, workspace, observed, "paused", f"hold-{index}")
                assert hold.status_code == 200
                held[workspace] = hold
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, "\n".join(originals), "release")
        active = await wait_task(app, client, goal, "dispatched")
        native = (await client.get(f"{ROOT}/tasks/{active['id']}")).json()
        db = app.state.connections.business
        await wait_status(client, native["run_id"], "succeeded", database=db)
        original = (await client.get(f"{ROOT}/objectives/{goal}")).json()["completion"]
        assert (original["outcome_count"], original["unverified_optional_count"]) == (1, 2)
        rows = {r["outcome"]: r for r in await task_rows(client, goal)}
        tasks = [rows[name] for name in NAMES]
        assert tasks[1]["activity"] == tasks[2]["activity"] == "optional_deferred"
        yield DeferredRelease(client, db, goal, epoch, tasks, original, held, claims, checks, calls)


@pytest.mark.parametrize("command", ["addressed-input", "start-task"])
async def test_only_the_named_optional_workspace_runs_and_the_earlier_delivery_remains_pinned(
    tmp_path, command
):
    async with deferred_release(tmp_path) as scope:
        if command == "start-task":
            # The preceding client stored deferral only on the completed objective.
            async with scope.db.transaction() as tx:
                restored = await tx.connection.execute(
                    update(work_items)
                    .where(work_items.c.id.in_([r["id"] for r in scope.tasks[1:]]))
                    .values(dispatch_state="ready", ready_since=work_items.c.created_at)
                )
                assert restored.rowcount == 2
            result = await scope.control_cover("resume")
            assert result.status_code == 202, result.text
            assert (await scope.control_cover("resume")).json() == result.json()
        else:
            text = f"For {scope.tasks[1]['id']}: verify the autumn edition."
            scope.checks[1].append(text)
            result = await scope.submit(text)
            assert result.status_code == 202, result.text
        assert (await scope.client.get(scope.path)).json()["closure"] == "open"
        assert (await scope.task(1))["activity"] == "workspace_dispatch_paused"
        assert (await scope.task(2))["activity"] == "optional_deferred"
        await scope.open_workspaces()
        final = await scope.final()
        assert final["id"] != scope.original["id"]
        assert (final["outcome_count"], final["unverified_optional_count"]) == (
            1 + len(scope.checks[1]),
            1,
        )
        url = scope.path + f"/deliveries/{scope.original['id']}/outcomes"
        old = (await scope.client.get(url)).json()["items"]
        assert [item["state"] for item in old] == [
            "local_verified",
            "optional_not_delivered",
            "optional_not_delivered",
        ]
        foldout = await scope.task(2)
        assert foldout["activity"] == "optional_deferred" and not foldout.get("run_id")
        assert (
            scope.calls[2] == 0
            and len((await scope.client.get("/api/v1/sessions")).json()["items"]) == 2
        )


async def test_starting_optional_work_releases_its_prerequisite_but_waits_for_a_file_grant(
    tmp_path,
):
    async with deferred_release(tmp_path, needs_map=True) as scope:
        assert (await scope.control_cover("resume")).status_code == 202
        assert (await scope.task(1))["state"] == "waiting_dependency"
        assert (await scope.task(2))["activity"] == "workspace_dispatch_paused"
        await scope.open_workspaces()
        upstream = await scope.wait_for_run(2)
        await wait_status(scope.client, upstream["run_id"], "succeeded", database=scope.db)
        cover = await scope.task(1)
        assert cover["state"] == "waiting_dependency" and not cover.get("run_id")
        detail = (await scope.client.get(scope.path)).json()
        assert detail["closure"] == "open" and not detail.get("completion")


async def test_user_can_stop_requested_optional_work_before_it_obtains_a_slot(tmp_path):
    async with deferred_release(tmp_path) as scope:
        assert (await scope.control_cover("resume")).status_code == 202
        assert (await scope.task(1))["activity"] == "workspace_dispatch_paused"
        assert (await scope.control_cover("stop")).status_code == 202
        await scope.open_workspaces()
        final = await scope.final()
        assert (final["outcome_count"], final["unverified_optional_count"]) == (1, 2)
        assert final["id"] != scope.original["id"] and scope.calls[1] == scope.calls[2] == 0


async def test_a_revised_plan_starts_the_requested_cover_and_leaves_the_independent_map_deferred(
    tmp_path,
):
    async with deferred_release(tmp_path) as scope:
        before = await scope.task(0)
        new = ["Recheck the shipping edition for autumn.", "Inspect the autumn cover."]
        for index, text in enumerate(new):
            scope.claims.append(
                dict(input_revision=2, quote=text, owner_index=index, participant_indices=[index])
            )
            scope.checks[index].append(text)
        assert scope.calls[0] == 3
        scope.calls[0] = 0
        submitted = await scope.submit("\n".join(new))
        assert submitted.status_code == 202
        await wait_plan(scope.client, scope.goal, "proposed")
        assigned = (await placements(scope.client, scope.goal))["items"]
        assert assigned[0]["work_item_id"] == before["id"]
        assert (await scope.task(1))["activity"] == "workspace_dispatch_paused"
        assert (await scope.task(2))["activity"] == "optional_deferred"
        await scope.open_workspaces()
        final = await scope.final()
        assert final["id"] != scope.original["id"]
        assert (final["outcome_count"], final["unverified_optional_count"]) == (4, 1)
        assert scope.calls[2] == 0 and not (await scope.task(2)).get("run_id")
        after = await scope.task(0)
        assert (after["session_id"], after["development_id"]) == (
            before["session_id"],
            before["development_id"],
        )
        assert after["run_id"] != before["run_id"]
        assert len((await scope.client.get("/api/v1/sessions")).json()["items"]) == 2


@pytest.mark.parametrize("archive_shipping", [False, True], ids=["live", "source-archived"])
async def test_new_cover_in_a_full_replan_keeps_the_original_verified_shipping_run(
    tmp_path, archive_shipping
):
    async with deferred_release(tmp_path) as scope:
        before = await scope.task(0)
        initial = (await scope.client.get(scope.path + "/requirements")).json()["items"][0]
        assert initial["state"] == "local_verified"
        edition = "Inspect the autumn cover."
        scope.claims.append(
            dict(input_revision=2, quote=edition, owner_index=1, participant_indices=[1])
        )
        scope.checks[1].append(edition)
        assert (await scope.submit(edition)).status_code == 202
        await wait_plan(scope.client, scope.goal, "proposed")
        assigned = (await placements(scope.client, scope.goal))["items"]
        assert assigned[0]["work_item_id"] == before["id"]
        check = (await scope.client.get(scope.path + "/requirements")).json()["items"][0]
        assert check["state"] == "local_verified" and check["evidence"] == initial["evidence"]
        if archive_shipping:
            workspace = "/api/v1/workspaces/" + before["workspace_id"]
            version = (await scope.client.get(workspace)).headers["etag"]
            archived = await scope.client.patch(
                workspace, json={"archived": True}, headers={"If-Match": version}
            )
            assert archived.status_code == 200
        await scope.open_workspaces()
        if archive_shipping:
            active = await scope.wait_for_run(1)
            await wait_status(scope.client, active["run_id"], "succeeded", database=scope.db)
            check = (await scope.client.get(scope.path + "/requirements")).json()["items"][0]
            assert check["state"] == "evidence_stale" and not check.get("evidence")
            assert (await scope.client.get(scope.path)).json()["closure"] == "open"
        else:
            final = await scope.final()
            assert (final["outcome_count"], final["unverified_optional_count"]) == (3, 1)
        assert (await scope.task(0))["run_id"] == before["run_id"] and scope.calls[0] == 3
