"""A real, stopped current-26 delegated run, with no model network traffic."""

import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    task_rows,
    wait_status,
)
from tests.compatibility.rust_history.current26 import stopped_copy
from tests.integration.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream


async def coordinator_case(directory: Path, state: str) -> Path:
    """Damage a specific field only in the private stopped fixture."""
    from tests.api.test_hyperagent_planning import choose

    profile = directory / "profile"
    profile.mkdir()
    async with dispatch_service(profile, []) as (_, client, *_):
        settings = (await client.get(ROOT)).raise_for_status().json()
        assert settings["effective_model_ref"] == "first/test-model"
        (await choose(client, settings, "second/test-model", "pin")).raise_for_status()
    (profile / "blobs").mkdir(exist_ok=True)
    source = stopped_copy(profile / "zeek.db")
    key = "hyperagent.coordinator_model"
    with closing(sqlite3.connect(source)) as db, db:
        (encoded,) = db.execute(
            "SELECT value_json FROM zeek_service_meta WHERE key=?", (key,)
        ).fetchone()
        doc = json.loads(encoded)
        assert doc["model_ref"] == "second/test-model" and doc["provider_id"]
        if state == "pin-reference-type":
            doc["model_ref"] = ["second/test-model"]
        elif state == "pin-owner-type":
            doc["provider_id"] = 123
        elif state == "pin-owner-only":
            doc.pop("model_ref")
        elif state == "pin-unknown":
            doc["reference"] = doc.pop("model_ref")
            doc.pop("provider_id")
        elif state == "pin-stale":
            doc["provider_id"] = "provider_" + "0" * 32
        elif state == "pin-no-owner":
            doc.pop("provider_id")
        elif state == "pin-implicit":
            doc = {"dispatch_enabled": True, "max_active_work_items": 3}
        elif state == "pin-disabled":
            doc.update(enabled=False, dispatch_enabled=True)
        elif state == "pin-enabled-type":
            doc["enabled"] = 1
        elif state == "pin-dispatch-type":
            doc["dispatch_enabled"] = 1
        elif state == "pin-activation-epoch":
            doc["activation_epoch"] = 0
        encoded = json.dumps(doc)
        if state == "pin-duplicate":
            encoded = encoded[:-1] + ', "model_ref":null}'
        elif state == "pin-not-object":
            encoded = "null"
        db.execute("UPDATE zeek_service_meta SET value_json=? WHERE key=?", (encoded, key))
    return source


async def intake_policies(directory: Path) -> None:
    """Capture both a pause and an explicit return to the inherited policy."""
    from tests.api.test_hyperagent_workspace_policy import change, policy_url

    profile = directory / "profile"
    profile.mkdir()
    async with dispatch_service(profile, []) as (_, client, *_):
        await allow_dispatch(client)
        for name in ("held", "resumed", "untouched"):
            workspace = await register(client, directory / name / "project", name)
            if name == "untouched":
                continue
            owner = workspace["id"]
            initial = (await client.get(policy_url(owner))).raise_for_status()
            held = (
                await change(client, owner, initial, "paused", f"hold-{name}")
            ).raise_for_status()
            assert held.json()["version"] == 2
            if name == "resumed":
                restored = await change(client, owner, held, "inherit", "resume")
                assert restored.raise_for_status().json()["version"] == 3
    (profile / "blobs").mkdir(exist_ok=True)


async def managed(directory: Path, complete: bool, *, explicit=False) -> Path:
    root = directory / "inventory"
    profile = directory / "profile"
    profile.mkdir()
    text = (
        f'Inspect release.txt in "{root}" and cite the source for acceptance.'
        if complete
        else f'Inspect "{root}".'
    )
    plan = [{"workspace_reference": str(root), "outcome": "Review the inventory."}]
    owner = {"input_revision": 1, "quote": text, "owner_index": 0, "participant_indices": [0]}
    note = "Changes require an inventory check."
    answers = iter(
        [
            tool_stream([("read_file", {"path": "release.txt"})]),
            tool_stream(
                [
                    (
                        "submit_verification",
                        {"finding": note, "citations": [{"path": "release.txt", "quote": note}]},
                    )
                ]
            ),
        ]
    )

    async def respond(_):
        return next(answers, chat_stream()) if complete else chat_stream()

    async with dispatch_service(
        profile,
        plan,
        source_assignments=[owner] if complete else None,
        main_reply=respond,
        hold_execution=True,
    ) as (_, client, release, entered, _):
        await register(client, root, "Inventory")
        if complete:
            (root / "release.txt").write_text(note, encoding="utf8")
        epoch = await allow_dispatch(client)
        if explicit:
            from tests.api.test_hyperagent_planning import choose

            state = (await client.get(ROOT)).raise_for_status().json()
            picked = (
                await choose(client, state, state["effective_model_ref"], "pin")
            ).raise_for_status()
            assert picked.json()["model_source"] == "explicit"
        goal = await accepted(client, epoch, text, "review")
        await asyncio.wait_for(entered.wait(), 10)
        (task,) = await task_rows(client, goal)
        task = (await client.get(f"{ROOT}/tasks/{task['id']}")).raise_for_status().json()
        release.set()
        await wait_status(client, task["run_id"], "succeeded")
        result = (await client.get(f"{ROOT}/objectives/{goal}")).raise_for_status().json()
        assert (result["closure"] == "completed") == complete
    return stopped_copy(profile / "zeek.db")


async def adopted(directory: Path) -> Path:
    """Start with a private workspace grant and narrow it on the same old run."""
    from tests.api.test_hyperagent_live_adoptions import choose_live, start_private
    from tests.api.test_hyperagent_planning import wait_plan

    root = directory / "inventory"
    profile = directory / "profile"
    profile.mkdir()
    private_text = "Check the current inventory."
    instruction = "Review release.txt and cite its contents for acceptance."
    plan = [{"outcome": instruction, "workspace_reference": None}]
    owner = {
        "input_revision": 1,
        "quote": instruction,
        "owner_index": 0,
        "participant_indices": [0],
    }
    note = "Changes require an inventory check."
    entered, release = asyncio.Event(), asyncio.Event()
    replies = iter(
        [
            tool_stream([("read_file", {"path": "release.txt"})]),
            tool_stream(
                [
                    (
                        "submit_verification",
                        {
                            "finding": note,
                            "citations": [{"path": "release.txt", "quote": note}],
                        },
                    )
                ]
            ),
        ]
    )

    async def respond(body):
        content = str(body["messages"])
        if instruction in content and body.get("tools"):
            return next(replies, chat_stream())
        if not entered.is_set() and private_text in content and body.get("tools"):
            entered.set()
            await release.wait()
        return chat_stream()

    async with dispatch_service(
        profile,
        plan,
        capacity=1,
        source_assignments=[owner],
        main_reply=respond,
    ) as (_, client, *_):
        workspace = await register(client, root, "Inventory")
        (root / "release.txt").write_text(note, encoding="utf8")
        epoch = await allow_dispatch(client, window=1)
        goal = await accepted(client, epoch, instruction, "review")
        await wait_plan(client, goal, "proposed")
        run = await start_private(client, workspace, private_text)
        try:
            await asyncio.wait_for(entered.wait(), 8)
            await choose_live(client, goal, epoch, workspace["id"], run, "running")
        finally:
            release.set()
        done = await wait_status(client, run, "succeeded")
        assert done["execution_limit"]["permission_level"] == "workspace_readonly"
        result = (await client.get(f"{ROOT}/objectives/{goal}")).raise_for_status().json()
        assert result["closure"] == "completed"
    return stopped_copy(profile / "zeek.db")
