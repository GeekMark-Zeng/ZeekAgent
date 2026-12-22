"""Pair the real Electron browser host with this test's already-running service."""

import asyncio
import json
import os
import shutil
import socket
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

import pytest
import uvicorn

REPOSITORY = Path(__file__).resolve().parents[2]


@contextmanager
def loopback_listener():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        yield listener


@pytest.fixture
def browser_listener():
    with loopback_listener() as listener:
        yield listener


@asynccontextmanager
async def browser_server(app, listener):
    server = uvicorn.Server(
        uvicorn.Config(app, lifespan="off", access_log=False, timeout_graceful_shutdown=2)
    )
    serving = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        yield server
    finally:
        server.should_exit = True
        await serving
        listener.close()


@asynccontextmanager
async def browser_process(
    app,
    root,
    secret,
    port,
    *,
    background=False,
    compiled_host=None,
    observe_resources=False,
    isolated_pages=False,
    resource_group=None,
    device_scale=None,
):
    studio = REPOSITORY
    root.mkdir()
    helper = compiled_host or (root / "browser.cjs")
    if compiled_host is None:
        build = await asyncio.create_subprocess_exec(
            str(studio / "node_modules/@esbuild/win32-x64/esbuild.exe"),
            "tests/client/helpers/browser-host-entry.ts",
            "--bundle",
            "--platform=node",
            "--format=cjs",
            "--external:electron",
            f"--outfile={helper}",
            cwd=studio,
        )
        assert await build.wait() == 0
        if isolated_pages:
            shutil.copyfile(
                studio / "apps/desktop/sidecar/studio_browser_worker.py",
                helper.with_suffix(".supervisor.py"),
            )
    (root / "endpoint.json").write_text(json.dumps(port))
    original_epoch = app.state.browser_host.epoch
    environment = dict(os.environ)
    environment.pop("ELECTRON_RUN_AS_NODE", None)
    environment.pop("NODE_OPTIONS", None)
    environment.pop("NODE_PATH", None)
    command = [
        str(studio / "node_modules/electron/dist/electron.exe"),
        str(helper),
        str(root),
        str(REPOSITORY / "resources/browser_sdk"),
        *(["--background-replay"] if background else []),
        *(["--observe-resources"] if observe_resources else []),
        *(["--isolated-pages"] if isolated_pages else []),
        *([f"--force-device-scale-factor={device_scale}"] if device_scale else []),
    ]
    if resource_group is None:
        browser = await asyncio.create_subprocess_exec(
            *command,
            env=environment,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        assert browser.stdin is not None
        browser.stdin.write(secret.encode("ascii"))
        browser.stdin.close()
    else:
        browser = resource_group.launch(command, environment, stdin=secret.encode("ascii"))
    try:
        async with asyncio.timeout(15):
            while (
                not app.state.browser_host.listening
                or app.state.browser_host.epoch == original_epoch
            ):
                assert browser.returncode is None, (root / "app-error.txt").read_text()
                await asyncio.sleep(0.05)
        yield browser
    finally:
        (root / "result.json").write_text("[]")
        try:
            await asyncio.wait_for(browser.wait(), 12)
        except TimeoutError:
            browser.terminate()
            await browser.wait()


@asynccontextmanager
async def paired_browser(
    app,
    root,
    secret,
    listener,
    *,
    background=False,
    compiled_host=None,
    observe_resources=False,
    isolated_pages=True,
    resource_group=None,
    device_scale=None,
):
    port = listener.getsockname()[1]
    async with (
        browser_server(app, listener),
        browser_process(
            app,
            root,
            secret,
            port,
            background=background,
            compiled_host=compiled_host,
            observe_resources=observe_resources,
            isolated_pages=isolated_pages,
            resource_group=resource_group,
            device_scale=device_scale,
        ) as process,
    ):
        yield process.pid
