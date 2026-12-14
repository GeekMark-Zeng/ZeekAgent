"""Replay the same offline repair through ordinary and managed Standard/Goal executions."""

import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import sys
from collections import Counter
from contextlib import asynccontextmanager, closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

import pytest

from tests.api.hyperagent_paired_browser import browser_listener as browser_listener
from tests.api.hyperagent_paired_browser import paired_browser
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    task_rows,
)
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.api.test_run_execution import wait_status
from tests.integrations.test_models import chat_stream
from tests.runtime.hyperagent_inventory_replay import (
    BROKEN,
    FILES,
    IMPORT,
    PAGE,
    PROMPT,
    SAVE,
    InventoryReplay,
    grade,
    intent,
    inventory_configuration,
    scenario,
    tool_value,
)
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream

native_comparison = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("ZEEK_HYPER_COMPARE") != "1",
    reason="Explicit comparison with the native Chromium host",
)


def test_packaged_comparison_identifies_a_service_change_with_the_same_desktop_bundle(tmp_path):
    from tests.runtime.hyperagent_packaged_inventory import studio_image

    image = tmp_path / "zeekagent-studio.exe"
    image.touch()
    service = tmp_path / "resources/core-runtime/Lib/site-packages/zeekagent"
    service.mkdir(parents=True)
    (tmp_path / "resources/app.asar").write_bytes(b"same desktop")
    module = service / "__init__.py"
    module.write_text("enabled = True\n")
    before = studio_image(image)
    module.write_text("enabled = False\n")
    assert studio_image(image) != before


async def admit_sample(events, client, workspace, epoch, entry, strategy, start, mode):
    policy = {"verification_strategy": strategy, "permission_level": "workspace_full"}
    if mode is not None:
        policy["harness_mode"] = mode
    goal = None
    if entry == "managed":
        accepted = await client.post(
            ROOT + "/objectives",
            headers=key("start"),
            json={"database_epoch": epoch, "text": PROMPT, "execution_settings": policy},
        )
        assert accepted.status_code == 202, accepted.text
        accepted_ms = (monotonic() - start) * 1000
        goal = accepted.json()["objective_id"]
        async with asyncio.timeout(8):
            while True:
                changed = events()
                items = await task_rows(client, goal)
                dispatched = [item for item in items if item["state"] == "dispatched"]
                if dispatched:
                    (item,) = dispatched
                    break
                await changed.wait()
        bound = (await client.get(f"{ROOT}/tasks/{item['id']}")).json()
        assert (
            bound["workspace_id"] == workspace["id"]
            and bound["execution"]["verification_strategy"] == strategy
        )
        run_id, session = bound["run_id"], bound["session_id"]
    else:
        accepted = await client.post(
            "/api/v1/sessions",
            headers=key("start"),
            json={
                "workspace_id": workspace["id"],
                "execution_mode": "trusted_local",
                **policy,
                "input": {"content_blocks": [{"type": "text", "text": PROMPT}]},
            },
        )
        assert accepted.status_code == 201, accepted.text
        accepted_ms = (monotonic() - start) * 1000
        run_id, session = accepted.json()["run"]["run_id"], accepted.json()["session"]["id"]
    return goal, run_id, session, accepted_ms


async def await_delivery(events, client, run_id, goal, replay):
    objective = None
    async with asyncio.timeout(90):
        while True:
            changed = events()
            run = (await client.get(f"/api/v1/runs/{run_id}")).json()
            assert not replay.errors, replay.errors
            if run["status"] in {
                "succeeded",
                "failed",
                "cancelled",
                "recovery_required",
                "waiting_approval",
                "waiting_input",
            }:
                break
            await changed.wait()
        if goal and run["status"] == "succeeded":
            while True:
                changed = events()
                objective = (await client.get(f"{ROOT}/objectives/{goal}")).json()
                if objective["closure"] == "completed":
                    break
                assert run["phases"] and not any(
                    p["phase"] == "verify" and p["status"] == "failed" for p in run["phases"]
                ), run["phases"]
                await changed.wait()
    return run, objective


def recorded_effects(database, run_id, goal):
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        transitions = db.execute(
            "SELECT action, status FROM zeek_hyper_transitions ORDER BY action"
        ).fetchall()
        assert transitions == (
            [("coordinate_input", "proposed"), ("dispatch", "accepted")] if goal else []
        )
        assert db.execute(
            "SELECT count(*) FROM zeek_hyper_notifications WHERE purpose='final'"
        ).fetchone()[0] == int(goal is not None)
        writes = db.execute(
            "SELECT run_id, status FROM zeek_operations "
            "WHERE json_extract(snapshot_json,'$.normalized_action.tool')='write_file'"
        ).fetchall()
        assert writes == [(run_id, "succeeded")]
    return {"coordination_transitions": transitions, "project_writes": len(writes)}


@asynccontextmanager
async def inventory_service(root, listener, replay, owners):
    proposals = [
        {"outcome": "Repair and verify the Harbor inventory", "workspace_reference": "Harbor"}
    ]
    if image := os.environ.get("ZEEK_HYPER_COMPARE_STUDIO"):
        from tests.runtime.hyperagent_packaged_inventory import packaged_inventory

        async with packaged_inventory(root, image, replay, proposals, owners) as environment:
            yield environment
        return
    secret = secrets.token_hex(32)
    async with (
        dispatch_service(
            root,
            proposals,
            source_assignments=owners,
            main_reply=replay.respond,
            intent_reply=intent,
            config=inventory_configuration(),
            port=listener.getsockname()[1],
            browser_host_secret=secret,
        ) as (app, client, _, _, requests),
        paired_browser(app, root / "browser", secret, listener, background=True),
    ):
        yield (
            lambda: app.state.connections.business.events_committed,
            client,
            requests,
            root / "zeek.db",
            {},
        )


@native_comparison
@pytest.mark.parametrize(
    ("entry", "strategy"),
    [("direct", "standard"), ("managed", "standard"), ("managed", "goal"), ("direct", "goal")],
)
async def test_same_inventory_repair_uses_the_selected_native_policy(
    tmp_path, browser_listener, entry, strategy
):
    await compare_inventory(tmp_path, browser_listener, entry, strategy, InventoryReplay())


class DiscoveringInventoryReplay(InventoryReplay):
    """Discover the page runner once, without altering the task or its acceptance evidence."""

    requested = False
    advertised = False

    def response(self, body):
        names = {spec["function"]["name"] for spec in body.get("tools", [])}
        if self.step == 0 and "search_tools" in names:
            if not self.requested:
                assert "run_browser" not in names
                self.requested = True
                return tool_stream([("search_tools", {"query": "run_browser", "load": True})])
            tools = [msg for msg in body["messages"] if msg["role"] == "tool"]
            assert tool_value(tools[-1])["loaded"] == ["run_browser"]
            assert "run_browser" in names
            self.advertised = True
        return super().response(body)


@native_comparison
@pytest.mark.parametrize("entry", ["direct", "managed"])
@pytest.mark.parametrize("strategy", ["standard", "goal"])
async def test_sim_loads_the_page_runner_before_repairing_the_same_native_inventory(
    tmp_path, browser_listener, entry, strategy
):
    replay = DiscoveringInventoryReplay()
    await compare_inventory(tmp_path, browser_listener, entry, strategy, replay, mode="sim")
    assert replay.requested and replay.advertised


async def compare_inventory(tmp_path, browser_listener, entry, strategy, replay, *, mode=None):
    owners = [
        {"input_revision": 1, "quote": text, "owner_index": 0, "participant_indices": [0]}
        for text in (IMPORT, SAVE)
    ]
    with TemporaryDirectory(prefix="zeek-stock-replay-") as sandbox:
        project = Path(sandbox) / "project"
        async with inventory_service(tmp_path, browser_listener, replay, owners) as (
            events,
            client,
            requests,
            database,
            build_facts,
        ):
            workspace = await profile(client, project, aliases=["Harbor"])
            for path, data in zip(FILES, [PAGE, BROKEN], strict=True):
                (project / path).write_bytes(data.encode())
            seed = {
                name: hashlib.sha256((project / name).read_bytes()).hexdigest() for name in FILES
            }
            initial = await grade(project / "inventory.js")
            assert initial == dict.fromkeys(
                ("keeps_existing", "updates_by_id", "persists", "atomic_rejection"), False
            )
            epoch = await allow_dispatch(client)
            start = monotonic()
            goal, run_id, session, accepted_ms = await admit_sample(
                events, client, workspace, epoch, entry, strategy, start, mode
            )
            run, objective = await await_delivery(events, client, run_id, goal, replay)
            elapsed = monotonic() - start
            assert run["status"] == "succeeded", (run["status"], run.get("reason"), replay.step)
            if mode is not None:
                assert run["harness_mode"] == mode
                assert run["harness_mode_source"] == "draft"
            assert replay.output_limits == {128_000}, (
                "Every work or review request must use the comparison limit."
            )
            if build_facts:
                limits = build_facts["fixture_http"]["requested_output_limits"]
                assert limits == {"128000": len(requests)}, limits
            delivery = next(
                phase for phase in reversed(run["phases"]) if phase["phase"] == "verify"
            )
            assert delivery["status"] == "completed", delivery["details"]
            report = delivery["details"]["reports"]["acceptance"]["report"]
            assert report["status"] == "passed" and {
                r["requirement"] for r in report["acceptance_items"] if r["status"] == "passed"
            } >= {IMPORT, SAVE}, report
            if strategy == "goal":
                assert replay.reviews, "Goal requires an independent formal result for this repair"
            else:
                assert len(replay.reviews) <= 2
            assert (
                replay.broken
                and replay.fixed
                and replay.broken["process_id"] != replay.fixed["process_id"]
            )
            if goal:
                assert objective["completion"]["outcome_count"] == 2
                assert len(await task_rows(client, goal)) == 1
                original = (await client.get(f"{ROOT}/objectives/{goal}/inputs")).json()["items"]
                assert [row["text"] for row in original if row["issuer_kind"] == "user"] == [PROMPT]
            messages = (
                await client.get(f"/api/v1/sessions/{session}/messages", params={"limit": 100})
            ).json()
            (user,) = [m for m in messages["items"] if m["role"] == "user"]
            assert " ".join(block["text"] for block in user["content_blocks"]) == PROMPT
            assert len((await client.get(f"/api/v1/sessions/{session}/runs")).json()["items"]) == 1
            assert (await client.get(f"/api/v1/runs/{run_id}/inputs")).json()["items"] == []
            assert (await client.get(f"/api/v1/sessions/{session}")).json()[
                "permission_level"
            ] == "workspace_full"
            native = (await client.get(f"/api/v1/sessions/{session}/developments")).json()["items"]
            assert len(native) == 1 and native[0]["verification_policy"]["strategy"] == strategy
            attempts = (
                await client.get(f"/api/v1/runs/{run_id}/attempts", params={"limit": 100})
            ).json()
            assert attempts["next_cursor"] is None
            tools = Counter(row["status"] for row in attempts["items"] if row["kind"] == "tool")
            processes = (
                await client.get(f"/api/v1/runs/{run_id}/processes", params={"limit": 100})
            ).json()["items"]
            assert {row["id"] for row in processes} == {
                replay.broken["process_id"],
                replay.fixed["process_id"],
                *replay.reviews,
            }
            external = await grade(project / "inventory.js")
            assert external == dict.fromkeys(initial, True)
            assert (project / "index.html").read_bytes() == PAGE.encode()
            result = {
                "entry": entry,
                "strategy": strategy,
                "harness_mode": run.get("harness_mode"),
                "run_id": run_id,
                "seed_sha256": seed,
                "prompt_sha256": hashlib.sha256(PROMPT.encode()).hexdigest(),
                "original": initial,
                "delivered": external,
                "elapsed_s": round(elapsed, 3),
                "admission_ms": round(accepted_ms),
                "native_active_ms": run["elapsed_ms"],
                "workspace_tool_attempts": tools,
                "workspace_model_attempts": sum(
                    row["kind"] == "model" for row in attempts["items"]
                ),
                "planning_requests": sum("Propose the outcomes" in text for text in requests),
                "title_requests": sum(
                    "Generate a concise conversation title" in text for text in requests
                ),
                "independent_browser_receipts": len(replay.reviews),
                "billable_provider_tokens": None,
                "native_run_count": 1,
                "user_followups": 0,
                "formal_passed": [IMPORT, SAVE],
                "coordinator_work_items": int(goal is not None),
                **build_facts,
                **recorded_effects(database, run_id, goal),
            }
            (tmp_path / "comparison.json").write_text(
                json.dumps(result, indent=2), encoding="utf-8"
            )


@native_comparison
async def test_original_inventory_loses_the_imported_quantity_only_after_reload(
    tmp_path, browser_listener
):
    observed = asyncio.Event()
    receipt = {}
    probe = scenario("Bolt")
    for call in probe["calls"]:
        if call["tool"] == "browser_verify_text_visible":
            call["arguments"]["text"] = "Bolt:0"

    async def reply(body):
        if "Generate a concise conversation title" in str(body["messages"]):
            return json_stream({"title": "Inspect stock persistence"})
        if not body.get("tools") or observed.is_set():
            return chat_stream()
        tools = [m for m in body["messages"] if m["role"] == "tool"]
        if not tools:
            return tool_stream([("run_browser", probe)])
        receipt.update(tool_value(tools[-1]))
        observed.set()
        return chat_stream()

    secret = secrets.token_hex(32)
    with TemporaryDirectory(prefix="zeek-stock-control-") as sandbox:
        project = Path(sandbox) / "project"
        async with (
            dispatch_service(
                tmp_path,
                [],
                main_reply=reply,
                config=inventory_configuration(),
                port=browser_listener.getsockname()[1],
                browser_host_secret=secret,
            ) as (app, client, *_),
            paired_browser(app, tmp_path / "browser", secret, browser_listener, background=True),
        ):
            workspace = await profile(client, project, aliases=["Harbor"])
            for name, data in zip(FILES, [PAGE, BROKEN], strict=True):
                (project / name).write_bytes(data.encode())
            accepted = await client.post(
                "/api/v1/sessions",
                headers=key("storage-control"),
                json={
                    "workspace_id": workspace["id"],
                    "execution_mode": "trusted_local",
                    "permission_level": "workspace_readonly",
                    "input": {
                        "content_blocks": [
                            {"type": "text", "text": "Inspect saved stock after reloading Harbor."}
                        ]
                    },
                },
            )
            assert accepted.status_code == 201, accepted.text
            await asyncio.wait_for(observed.wait(), 45)
            assert receipt.get("exit_code") == 1 and receipt.get("failed_call_index") == 4, receipt
            assert [
                (item["reference"]["browser_step"], item["status"])
                for item in receipt["assertion_references"]
            ] == [
                (2, "success"),
                (4, "error"),
            ]
            await wait_status(
                client,
                accepted.json()["run"]["run_id"],
                {"succeeded"},
                database=app.state.connections.business,
            )
            assert (project / "inventory.js").read_bytes() == BROKEN.encode()
