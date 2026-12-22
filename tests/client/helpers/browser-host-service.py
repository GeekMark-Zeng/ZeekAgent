"""Legacy HTTP baseline for the Electron browser host using an isolated Python service."""

import asyncio
import hashlib
import json
import socket
import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from zeekagent.adapters.browser.api.desktop_executor import DesktopBrowserExecutor
from zeekagent.adapters.browser.api.desktop_host import DesktopBrowserHost
from zeekagent.domain.errors import ServiceError
from zeekagent.service.internal.api.browser_hosts import router


class RecordingHost(DesktopBrowserHost):
    def __init__(self, secret: str):
        super().__init__(secret)
        self.connected = asyncio.Event()
        self.closed = asyncio.Event()

    def open_events(self, epoch: str):
        queue = super().open_events(epoch)
        self.connected.set()
        return queue

    def disconnected(self, epoch: str) -> None:
        super().disconnected(epoch)
        if not self.epoch:
            self.closed.set()


async def main():
    root, secret = Path(sys.argv[1]), sys.stdin.buffer.read(65).decode("ascii")
    if len(secret) != 64:
        raise ValueError("Invalid private browser startup frame.")
    host = RecordingHost(secret)
    app = FastAPI()
    app.state.browser_host = host
    app.include_router(router)

    @app.exception_handler(ServiceError)
    async def failure(_request, error):
        return JSONResponse({"error": str(error)}, status_code=error.status_code)

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, timeout_graceful_shutdown=2))
    serving = asyncio.create_task(server.serve(sockets=[listener]))
    (root / "endpoint.json").write_text(json.dumps(listener.getsockname()[1]))
    await host.connected.wait()
    results = []
    stop = asyncio.Event()
    cancelling = False

    async def publish(data, media, name):
        (root / name).write_bytes(data)
        return dict(
            artifact_id=name,
            filename=name,
            media_type=media,
            digest=hashlib.sha256(data).hexdigest(),
        )

    async def sink(stream, data):
        with (root / (stream + ".jsonl")).open("ab") as output:
            output.write(data)
        if stream == "stderr" and cancelling:
            checkpoint = json.loads(data)
            if checkpoint.get("kind") == "intent" and checkpoint.get("index") == 1:
                asyncio.get_running_loop().call_later(0.1, stop.set)

    try:
        for scenario in json.loads((root / "scenarios.json").read_text()):
            stop.clear()
            cancelling = scenario["entry_path"] == "cancel.html"
            try:
                result = await DesktopBrowserExecutor(
                    root / "snapshot",
                    host,
                    lambda: dict(
                        operation_id="test-operation",
                        session_id="test-session",
                        run_id="test-run",
                        generation=3,
                    ),
                    publish,
                ).run(
                    [json.dumps(scenario)],
                    root / "snapshot",
                    sink,
                    timeout_seconds=30,
                    max_output_bytes=4 * 1024 * 1024,
                    stop=stop,
                )
            except OSError as failure:
                if not cancelling:
                    raise
                results.append({"_cancelled": True, "reason": str(failure)})
            else:
                results.append(
                    {**json.loads(result.stdout), "_process_exit_code": result.exit_code}
                )
        (root / "result.json").write_text(json.dumps(results))
        await host.closed.wait()
    except BaseException as error:
        (root / "error.txt").write_text(repr(error))
    finally:
        server.should_exit = True
        await serving


asyncio.run(main())
