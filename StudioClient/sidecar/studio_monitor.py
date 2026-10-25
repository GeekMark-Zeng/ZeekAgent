"""Record the desktop parent's termination independently of its shutdown hooks."""

import argparse
import json
from pathlib import Path
import sys
import threading
import time


def main() -> None:
    import win32api
    import win32event
    import win32process

    parser = argparse.ArgumentParser()
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--log", type=Path, required=True)
    options = parser.parse_args()
    normal = threading.Event()

    def observe_control() -> None:
        if sys.stdin.buffer.readline(128).strip() == b"shutdown":
            normal.set()

    handle = win32api.OpenProcess(0x00100000 | 0x1000, False, options.pid)
    try:
        threading.Thread(target=observe_control, daemon=True).start()
        win32event.WaitForSingleObject(handle, win32event.INFINITE)
        code = win32process.GetExitCodeProcess(handle)
    finally:
        handle.Close()
    options.log.parent.mkdir(parents=True, exist_ok=True)
    if options.log.exists() and options.log.stat().st_size > 1024 * 1024:
        options.log.replace(options.log.with_suffix(".previous.log"))
    with options.log.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"timestamp_ms": int(time.time() * 1000), "event": "desktop_process_exit",
                                 "pid": options.pid, "exit_code": code, "shutdown_requested": normal.is_set()}) + "\n")


if __name__ == "__main__":
    main()
