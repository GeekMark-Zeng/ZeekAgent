"""A real, stopped current-26 delegated run, with no model network traffic."""

import asyncio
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


async def managed(directory: Path, complete: bool) -> Path:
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
        goal = await accepted(client, epoch, text, "review")
        await asyncio.wait_for(entered.wait(), 10)
        (task,) = await task_rows(client, goal)
        task = (await client.get(f"{ROOT}/tasks/{task['id']}")).raise_for_status().json()
        release.set()
        await wait_status(client, task["run_id"], "succeeded")
        result = (await client.get(f"{ROOT}/objectives/{goal}")).raise_for_status().json()
        assert (result["closure"] == "completed") == complete
    return stopped_copy(profile / "zeek.db")
