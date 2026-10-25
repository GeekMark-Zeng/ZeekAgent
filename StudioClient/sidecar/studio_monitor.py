"""Record the desktop parent exit without keeping Electron's child handles alive."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
import time


def detach(options) -> None:
    child = subprocess.Popen(
        [sys.executable, "-I", "-u", str(Path(__file__).resolve()), "--pid", str(options.pid),
         "--log", str(options.log), "--control", str(options.control), "--ready", str(options.ready)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        close_fds=True, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    deadline = time.monotonic() + 5
    while not options.ready.exists():
        if child.poll() is not None or time.monotonic() >= deadline:
            child.kill()
            child.wait(timeout=3)
            raise RuntimeError("The independent exit monitor did not become ready.")
        time.sleep(0.02)
    options.ready.unlink()
    print(f"STARTED:{child.pid}", flush=True)


def main() -> None:
    import win32api
    import win32event
    import win32process

    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--log", type=Path, required=True)
    parser.add_argument("--control", type=Path)
    parser.add_argument("--ready", type=Path)
    parser.add_argument("--detach", action="store_true")
    options = parser.parse_args()
    options.log.parent.mkdir(parents=True, exist_ok=True)
    if options.detach:
        if options.control is None or options.ready is None:
            parser.error("Detached monitoring requires private control and ready paths.")
        detach(options)
        return
    handle = win32api.OpenProcess(0x00100000 | 0x1000, False, options.pid)
    try:
        if options.ready:
            options.ready.write_text("ready", encoding="utf-8")
        win32event.WaitForSingleObject(handle, win32event.INFINITE)
        code = win32process.GetExitCodeProcess(handle)
    finally:
        handle.Close()
    normal = options.control is not None and options.control.is_file()
    if options.control:
        options.control.unlink(missing_ok=True)
    if options.log.exists() and options.log.stat().st_size > 1024 * 1024:
        options.log.replace(options.log.with_suffix(".previous.log"))
    with options.log.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"timestamp_ms": int(time.time() * 1000), "event": "desktop_process_exit",
                                 "pid": options.pid, "exit_code": code, "shutdown_requested": normal}) + "\n")


if __name__ == "__main__":
    main()
