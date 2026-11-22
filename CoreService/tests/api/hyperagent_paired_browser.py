"""Pair the real Electron browser host with this test's already-running service."""

import asyncio
import json
import os
import socket
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path

import pytest
import uvicorn

REPOSITORY = Path(__file__).resolve().parents[3]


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
    app, root, secret, port, *, background=False, compiled_host=None, observe_resources=False
):
    studio = REPOSITORY / "StudioClient"
    root.mkdir()
    helper = compiled_host or (root / "browser.cjs")
    if compiled_host is None:
        build = await asyncio.create_subprocess_exec(
            str(studio / "node_modules/@esbuild/win32-x64/esbuild.exe"),
            "tests/helpers/browser-host-app.ts",
            "--bundle",
            "--platform=node",
            "--format=cjs",
            "--external:electron",
            f"--outfile={helper}",
            cwd=studio,
        )
        assert await build.wait() == 0
    (root / "endpoint.json").write_text(json.dumps(port))
    original_epoch = app.state.browser_host.epoch
    environment = dict(os.environ)
    environment.pop("ELECTRON_RUN_AS_NODE", None)
    browser = await asyncio.create_subprocess_exec(
        str(studio / "node_modules/electron/dist/electron.exe"),
        str(helper),
        str(root),
        str(REPOSITORY / "CoreService/src/builtin/browser_sdk"),
        secret,
        *(["--background-replay"] if background else []),
        *(["--observe-resources"] if observe_resources else []),
        env=environment,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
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
    app, root, secret, listener, *, background=False, compiled_host=None, observe_resources=False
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
        ) as process,
    ):
        yield process.pid
