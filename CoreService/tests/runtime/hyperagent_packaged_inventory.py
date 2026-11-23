"""Run the inventory comparison against Studio's own packaged service and browser host."""

import asyncio
import hashlib
import json
import os
import re
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request, Response

from tests.api.hyperagent_paired_browser import browser_server, loopback_listener
from tests.api.test_hyperagent_planning import write
from tests.runtime.hyperagent_browser_resources import BrowserReplayGroup
from tests.runtime.hyperagent_inventory_replay import intent, inventory_configuration
from tests.runtime.test_intent_pipeline import json_stream, with_steering


def inventory_provider(replay, proposals, owners, observations, traffic):
    model = FastAPI()

    @model.post("/v1/chat/completions")
    async def complete(request: Request):
        body = await request.json()
        cap = body.get("max_completion_tokens", body.get("max_tokens"))
        limit = str(cap) if cap is not None else "omitted"
        limits = traffic["requested_output_limits"]
        limits[limit] = limits.get(limit, 0) + 1
        traffic["request_bytes"] += len(await request.body())
        context = json.dumps(body["messages"])
        if "Propose the outcomes" in context:
            purpose = "Propose the outcomes"
            data = json_stream(
                {
                    "summary": "Assign local work",
                    "proposals": proposals,
                    "dependencies": [],
                    "source_assignments": owners,
                }
            )
        elif "Classify the user's current goal" in context:
            purpose = "intent"
            decision = intent(body)
            if "Also interpret explicit task action constraints" not in context:
                decision.pop("task_constraint")
            data = json_stream(with_steering(body, decision))
        else:
            title = "Generate a concise conversation title"
            purpose = title if title in context else "workspace"
            data = await replay.respond(body)
        observations.append(purpose)
        traffic["response_bytes"] += len(data.encode())
        return Response(content=data, media_type="text/event-stream")

    return model


@asynccontextmanager
async def status_events(client):
    # Subscribe before making changes. Capture the current pulse before each authoritative read.
    pulse = asyncio.Event()
    async with client.stream(
        "GET", "/api/v1/events", params={"exclude_deltas": "true"}, timeout=None
    ) as stream:
        stream.raise_for_status()

        async def listen():
            nonlocal pulse
            async for line in stream.aiter_lines():
                if line.startswith("data:"):
                    previous, pulse = pulse, asyncio.Event()
                    previous.set()
            raise RuntimeError(
                "Packaged Studio's status subscription closed before comparison finished."
            )

        async with asyncio.TaskGroup() as group:
            reader = group.create_task(listen())
            try:
                yield lambda: pulse
            finally:
                reader.cancel()


async def packaged_endpoint(profile, group):
    diagnostic = profile / "logs/studio.log"
    core_log = profile / "logs/core.log"
    async with asyncio.timeout(45):
        while True:
            assert group.returncode is None, "Packaged Studio exited before startup."
            if diagnostic.is_file() and core_log.is_file():
                # A growing log can end with a partially published line.
                events = [
                    json.loads(line)
                    for line in diagnostic.read_bytes().splitlines(keepends=True)
                    if line.endswith(b"\n")
                ]
                ready = {row["event"] for row in events if row["pid"] == group.pid}
                server = re.search(rb"Started server process \[(\d+)\]", core_log.read_bytes())
                if {"service_ready", "window_ready"} <= ready and server:
                    break
            await asyncio.sleep(0.1)
        pid = int(server[1])
        assert pid in group.members(), "The service does not belong to the launched Studio."
        monitor = await asyncio.create_subprocess_exec(
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"Get-NetTCPConnection -OwningProcess {pid} -State Listen -LocalAddress 127.0.0.1 "
            "| Select-Object -ExpandProperty LocalPort",
            stdout=asyncio.subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        output, _ = await monitor.communicate()
        assert monitor.returncode == 0 and pid in group.members()
        port = int(output.strip())
        assert 0 < port < 65536
        return f"http://127.0.0.1:{port}"


async def close_packaged_studio(group):
    import win32con
    import win32gui
    import win32process

    def close_window(hwnd, _):
        if win32process.GetWindowThreadProcessId(hwnd)[1] == group.pid and win32gui.IsWindowVisible(
            hwnd
        ):
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)

    if group.returncode is None:
        win32gui.EnumWindows(close_window, None)
        try:
            async with asyncio.timeout(15):
                await group.wait()
        except TimeoutError:
            group.terminate()
            await group.wait()
            raise


def studio_image(image):
    studio = Path(image).resolve(strict=True)
    assert studio.name == "zeekagent-studio.exe"
    resources = studio.parent / "resources"
    with (resources / "app.asar").open("rb") as bundle:
        package_sha = hashlib.file_digest(bundle, "sha256").hexdigest()
    return studio, package_sha


@asynccontextmanager
async def packaged_inventory(root, image, replay, proposals, owners):
    studio, package_sha = await asyncio.to_thread(studio_image, image)
    profile = root / "studio"
    data = profile / "core"
    data.mkdir(parents=True)
    requests = []
    with loopback_listener() as listener:
        port = listener.getsockname()[1]
        write(data, inventory_configuration(f"http://127.0.0.1:{port}/v1"))
        traffic = {"request_bytes": 0, "response_bytes": 0, "requested_output_limits": {}}
        model = inventory_provider(replay, proposals, owners, requests, traffic)
        system = {
            "APPDATA",
            "COMSPEC",
            "HOMEDRIVE",
            "HOMEPATH",
            "LOCALAPPDATA",
            "NUMBER_OF_PROCESSORS",
            "PATH",
            "PATHEXT",
            "PROCESSOR_ARCHITECTURE",
            "PROGRAMDATA",
            "SYSTEMDRIVE",
            "SYSTEMROOT",
            "TEMP",
            "TMP",
            "USERDOMAIN",
            "USERNAME",
            "USERPROFILE",
            "WINDIR",
        }
        env = {key: value for key, value in os.environ.items() if key.upper() in system}
        env.update(STUDIO_PROFILE_DIR=str(profile), ZEEK_USER_HOME=str(root / "user"))
        async with browser_server(model, listener), BrowserReplayGroup() as group:
            group.launch([str(studio)], env)
            try:
                endpoint = await packaged_endpoint(profile, group)
                async with (
                    httpx.AsyncClient(base_url=endpoint, trust_env=False) as client,
                    status_events(client) as changed,
                ):
                    yield (
                        changed,
                        client,
                        requests,
                        data / "zeek.db",
                        {"application_asar_sha256": package_sha, "fixture_http": traffic},
                    )
            finally:
                await close_packaged_studio(group)
