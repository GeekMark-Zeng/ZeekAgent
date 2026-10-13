"""Gate a native command on its owner and detect owner loss through a private pipe.

This file is launched by absolute path with Python isolated mode. Keep it standalone.
"""

import json
import os
import signal
import subprocess
import sys
import threading


def owner_lost() -> None:
    sys.stdin.buffer.read()
    if sys.platform != "win32":
        os.killpg(os.getpgrp(), signal.SIGKILL)
    os._exit(125)


def main() -> int:
    line = sys.stdin.buffer.readline(1024 * 1024)
    if not line.endswith(b"\n"):
        return 125
    request = json.loads(line)
    threading.Thread(target=owner_lost, daemon=True).start()
    try:
        child = subprocess.Popen(
            request["argv"],
            cwd=request["cwd"],
            env=request["env"],
            stdin=subprocess.DEVNULL,
            close_fds=True,
        )
        result = child.wait()
        result = result if result >= 0 else 128 - result
    except OSError as error:
        print(f"Command startup failed: {error}", file=sys.stderr, flush=True)
        result = 127
    if sys.platform != "win32":
        descriptor = request["result_fd"]
        os.write(descriptor, f"{result}\n".encode("ascii"))
        os.close(descriptor)
        # Preserve the process-group leader until the owner has terminated the entire group.
        threading.Event().wait()
    return result


if __name__ == "__main__":
    # A daemon watches stdin; skip interpreter finalization while it holds the input lock.
    status = main()
    # Windows wait() returns a DWORD; os._exit accepts a signed C int.
    if sys.platform == "win32" and status >= 1 << 31:
        status -= 1 << 32
    os._exit(status)
