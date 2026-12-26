"""Produce a complete, offline legacy development, including the original service receipts."""

import asyncio
import hashlib
import json
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

import httpx
import httpx2

from tests.api.test_run_execution import ProviderProbe, create_turn, wait_status
from tests.integration.test_models import binding, chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.session_seeds import seed_session
from zeekagent.config import AppSettings
from zeekagent.domain.harness import HarnessPolicy
from zeekagent.service.bootstrap import create_app

REQUEST = "Change the handbook's inventory label from saffron to indigo."
BEFORE = "Inventory label: saffron\n"
AFTER = "Inventory label: indigo\n"
HANDBOOK = "guide.md"
DELIVERY = "The handbook now uses indigo."


@dataclass
class Development:
    profile: Path
    project: Path
    model: str
    session: dict
    run: dict
    messages: list
    checkpoints: list
    changes: dict
    diff: dict
    operations: list


async def capture(root: Path, endpoint: str, revision: int) -> Development:
    profile, project = root / "profile", root / "project"
    profile.mkdir()
    project.mkdir()
    (project / HANDBOOK).write_bytes(BEFORE.encode())
    (project / "source.txt").write_bytes(b"Current inventory label: indigo.\n")
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["base_url"] = endpoint
    config = {
        "settings": {
            "default_model_ref": "test/test-model",
            "pipeline": {"intent": "off", "verification": {"enabled": True, "checks": []}},
        },
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    (profile / "config.yaml").write_text(json.dumps(config), encoding="utf-8")
    update = {
        "path": HANDBOOK,
        "content": AFTER,
        "expected_digest": "sha256:" + hashlib.sha256(BEFORE.encode()).hexdigest(),
    }
    probe = ProviderProbe()
    probe.title_output = chat_stream()
    probe.outputs = [
        tool_stream([("write_file", update), ("read_file", {"path": "source.txt"})]),
        tool_stream([("submit_verification", submission())]).replace("call_0", "verification"),
        chat_stream().replace('"Hello"', json.dumps(DELIVERY)),
    ]
    settings = AppSettings(data_dir=profile)
    app = create_app(settings, model_transport=httpx2.MockTransport(probe.handle))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):

        async def get(path):
            return (await client.get("/api/v1" + path)).raise_for_status().json()

        workspace = await client.post(
            "/api/v1/workspaces",
            headers={"Idempotency-Key": "workspace"},
            json={"root_path": str(project)},
        )
        created = await seed_session(
            client,
            headers={"Idempotency-Key": "author"},
            json={
                "workspace_id": workspace.raise_for_status().json()["id"],
                "permission_level": "workspace_full",
                "execution_mode": "trusted_local",
            },
        )
        assert created.status_code == 201
        session = created.json()
        async with asyncio.timeout(10):
            while True:
                copy = await get("/working-copies/" + session["working_copy_id"])
                if copy["status"] == "ready":
                    break
                assert copy["status"] not in {"failed", "recovery_required"}
                await asyncio.sleep(0.02)
        # The historical workflow did not select a harness for a new development.
        policy = (
            patch.object(HarnessPolicy, "select", return_value=None)
            if revision < 26
            else nullcontext()
        )
        with policy:
            turn = await create_turn(client, session["id"], "amend-manual", text=REQUEST)
        run = await wait_status(
            client,
            turn.raise_for_status().json()["run_id"],
            {
                "succeeded",
                "failed",
                "waiting_approval",
                "waiting_input",
                "paused",
                "recovery_required",
            },
            timeout_seconds=15,
        )
        assert run["status"] == "succeeded", run.get("reason")
        assert (project / HANDBOOK).read_bytes() == AFTER.encode()
        path = "/runs/" + run["id"]
        thread = "/sessions/" + session["id"]
        return Development(
            profile=profile,
            project=project,
            model=probe.requests[-1]["model"],
            session=await get(thread),
            run=run,
            messages=(await get(thread + "/messages"))["items"],
            checkpoints=(await get(thread + "/checkpoints"))["items"],
            changes=await get(path + "/changes"),
            diff=await get(path + "/change-diff?path=" + HANDBOOK),
            operations=(await get(path + "/operations"))["items"],
        )
