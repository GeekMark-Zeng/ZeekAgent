"""Run the unmodified CoreService with an owned socket and private parent control pipe."""

import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
import re
from typing import BinaryIO


def parent_control_pipe() -> BinaryIO:
    """Keep parent commands private; subprocesses must receive a normal null stdin."""
    control = os.fdopen(os.dup(sys.stdin.fileno()), "rb", buffering=0)
    os.set_inheritable(control.fileno(), False)
    with open(os.devnull, "rb") as empty:
        os.dup2(empty.fileno(), sys.stdin.fileno())
    if os.name == "nt":
        import msvcrt
        import win32api
        win32api.SetStdHandle(-10, msvcrt.get_osfhandle(sys.stdin.fileno()))
    return control


async def serve(data_dir: Path, nonce: str, control_pipe: BinaryIO, started_at: float) -> None:
    import uvicorn
    from zeekagent.modules.service.api.app import create_app
    from zeekagent.config import AppSettings
    from zeekagent.modules.storage.api.database_schema import DatabaseFormatError

    def timing(stage: str, since: float) -> None:
        print("STUDIO_STARTUP " + json.dumps({
            "stage": stage, "elapsed_ms": round((time.perf_counter() - since) * 1000, 2),
        }), file=sys.stderr, flush=True)

    timing("imports", started_at)

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        for name in ("ZEEK_HOST", "ZEEK_PORT", "ZEEK_DATA_DIR", "ZEEK_ALLOWED_ORIGINS"):
            os.environ.pop(name, None)
        values = AppSettings.from_environment().model_dump()
        values.update(host="127.0.0.1", port=port, data_dir=data_dir, allowed_origins=[])
        pairing = control_pipe.readline(256).strip()
        if not re.fullmatch(rb"browser_pair [0-9a-f]{64}", pairing):
            raise RuntimeError("Private browser host pairing was not provided by the desktop owner.")
        app = create_app(AppSettings.model_validate(values), browser_host_secret=pairing.split(b" ")[1].decode())
        original_lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def report_startup(application):
            started = False
            recovery_at = time.perf_counter()
            try:
                async with original_lifespan(application) as state:
                    started = True
                    timing("storage_and_recovery", recovery_at)
                    yield state
            except DatabaseFormatError as error:
                if not started:
                    print("STUDIO_CORE_ERROR " + json.dumps({
                        "nonce": nonce, "reason": "database_incompatible",
                        "maintenance_action": error.maintenance_action,
                    }), flush=True)
                raise

        app.router.lifespan_context = report_startup
        server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=port,
            workers=1, proxy_headers=False, access_log=False, timeout_graceful_shutdown=8,
        ))
        loop = asyncio.get_running_loop()
        stopping = threading.Event()

        def request_stop() -> None:
            server.should_exit = True

        def control() -> None:
            # EOF also handles a crashed parent. No public HTTP shutdown endpoint is added.
            while True:
                line = control_pipe.readline(4096)
                if not line or line.strip() == b"shutdown":
                    stopping.set()
                    loop.call_soon_threadsafe(request_stop)
                    # A stalled shutdown must not leave the owned service orphaned.
                    timer = threading.Timer(20, lambda: os._exit(124))
                    timer.daemon = True
                    timer.start()
                    return

        threading.Thread(target=control, name="studio-parent-control", daemon=True).start()

        async def announce() -> None:
            while not server.started and not server.should_exit:
                await asyncio.sleep(0.025)
            if server.started and not stopping.is_set():
                print("STUDIO_CORE_READY " + json.dumps({
                    "nonce": nonce, "endpoint": f"http://127.0.0.1:{port}",
                    "pid": os.getpid(),
                }), flush=True)

        ready = asyncio.create_task(announce())
        try:
            await server.serve(sockets=[listener])
        finally:
            ready.cancel()
            await asyncio.gather(ready, return_exceptions=True)
    finally:
        listener.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Studio-owned CoreService sidecar")
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--nonce", required=True)
    args = parser.parse_args()
    # The daemon reader owns this raw stream. Closing it on the main thread while
    # Windows is blocked in ReadFile can deadlock a failed startup; process exit
    # releases it without waiting for another parent command.
    control_pipe = parent_control_pipe()
    started_at = time.perf_counter()
    from zeekagent.modules.service.api.app import prepare_service_process

    prepare_service_process()
    asyncio.run(serve(args.data_dir.resolve(), args.nonce, control_pipe, started_at))


if __name__ == "__main__":
    main()
