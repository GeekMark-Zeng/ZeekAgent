"""Run the inventory comparison against Studio's own packaged service and browser host."""

import asyncio
import hashlib
import json
import os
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
async def status_events(client, *, event_types=None):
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
                    if event_types is not None and json.loads(line[5:])["type"] not in event_types:
                        continue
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
    async with asyncio.timeout(45):
        while True:
            assert group.returncode is None, "Packaged Studio exited before startup."
            if diagnostic.is_file():
                # A growing log can end with a partially published line.
                events = [
                    json.loads(line)
                    for line in diagnostic.read_bytes().splitlines(keepends=True)
                    if line.endswith(b"\n")
                ]
                ready = {row["event"]: row for row in events if row["pid"] == group.pid}
                if "window_ready" in ready and "service_ready" in ready:
                    supervisor = int(ready["service_ready"]["fields"]["pid"])
                    if supervisor in group.members():
                        break
            await asyncio.sleep(0.1)
        # A restarted profile retains old log lines. Match the current supervisor's child.
        monitor = await asyncio.create_subprocess_exec(
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={supervisor}' "
            "| Where-Object Name -eq 'python.exe' | ForEach-Object { "
            "Get-NetTCPConnection -OwningProcess $_.ProcessId -State Listen "
            "-LocalAddress 127.0.0.1 } "
            "| Select-Object OwningProcess,LocalPort | ConvertTo-Json -Compress",
            stdout=asyncio.subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        output, _ = await monitor.communicate()
        assert monitor.returncode == 0
        endpoint = json.loads(output)
        assert {supervisor, int(endpoint["OwningProcess"])} <= group.members()
        port = int(endpoint["LocalPort"])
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
    service = resources / "core-runtime/Lib/site-packages/zeekagent"
    assert (service / "__init__.py").is_file()
    sources = sorted(service.rglob("*.py"), key=lambda file: file.relative_to(service).as_posix())
    tree = hashlib.sha256()
    for file in sources:
        tree.update(file.relative_to(service).as_posix().encode() + b"\0")
        with file.open("rb") as stream:
            tree.update(hashlib.file_digest(stream, "sha256").digest())
    return studio, {
        "application_asar_sha256": package_sha,
        "service_sources_sha256": tree.hexdigest(),
        "service_source_files": len(sources),
    }


@asynccontextmanager
async def running_studio(root, image):
    studio, identity = await asyncio.to_thread(studio_image, image)
    profile = root / "studio"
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
    async with BrowserReplayGroup() as group:
        group.launch([str(studio)], env)
        try:
            endpoint = await packaged_endpoint(profile, group)
            async with httpx.AsyncClient(base_url=endpoint, trust_env=False) as client:
                yield client, identity
        finally:
            await close_packaged_studio(group)


@asynccontextmanager
async def packaged_inventory(root, image, replay, proposals, owners):
    data = root / "studio/core"
    data.mkdir(parents=True)
    requests = []
    with loopback_listener() as listener:
        port = listener.getsockname()[1]
        write(data, inventory_configuration(f"http://127.0.0.1:{port}/v1"))
        traffic = {"request_bytes": 0, "response_bytes": 0, "requested_output_limits": {}}
        model = inventory_provider(replay, proposals, owners, requests, traffic)
        async with (
            browser_server(model, listener),
            running_studio(root, image) as (client, identity),
            status_events(client) as changed,
        ):
            initial = await client.get("/api/v1/hyperagent")
            initial.raise_for_status()
            policy = initial.json()
            yield (
                changed,
                client,
                requests,
                data / "zeek.db",
                {
                    **identity,
                    "initial_activation": {
                        key: policy[key] for key in ("enabled", "dispatch_enabled")
                    },
                    "fixture_http": traffic,
                },
            )
