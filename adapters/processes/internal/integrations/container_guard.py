"""Run as container PID 1: supervise an unprivileged command and a private service lease."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path


def main() -> int:
    if sys.platform == "win32":
        return 125
    if os.getpid() != 1 or os.geteuid() != 0:
        return 125
    request = json.loads(sys.argv[1])
    uid, gid = request["uid"], request["gid"]
    if type(uid) is not int or type(gid) is not int or uid <= 0 or gid <= 0:
        return 125
    private = Path("/run/zeek")
    private.mkdir(mode=0o700, exist_ok=True)
    private.chmod(0o700)
    heartbeat = private / "heartbeat"
    heartbeat.touch(mode=0o600)
    current = heartbeat.stat().st_mtime_ns
    last_heartbeat = time.monotonic()
    deadline = (
        last_heartbeat + request["timeout_seconds"]
        if request["timeout_seconds"] is not None
        else None
    )
    proxy_environment = {}
    if request.get("proxy"):
        ready = private / "proxy.json"
        while not ready.exists():
            now = time.monotonic()
            if now - last_heartbeat >= request["lease_seconds"] or (
                deadline is not None and now >= deadline
            ):
                return 125
            time.sleep(0.05)
        port = json.loads(ready.read_text(encoding="utf-8"))["port"]
        if type(port) is not int or not 1 <= port <= 65535:
            return 125
        proxy_environment = {
            key: f"http://127.0.0.1:{port}"
            for key in (
                "HTTP_PROXY",
                "HTTPS_PROXY",
                "ALL_PROXY",
                "http_proxy",
                "https_proxy",
                "all_proxy",
            )
        }
        proxy_environment.update(NO_PROXY="", no_proxy="")
    child = subprocess.Popen(
        request["argv"],
        cwd=request["cwd"],
        stdin=sys.stdin.buffer if request.get("stdio") else subprocess.DEVNULL,
        env={
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": "/tmp",
            "TMPDIR": "/tmp",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
            "GIT_TERMINAL_PROMPT": "0",
            **request.get("environment", {}),
            **proxy_environment,
        },
        user=uid,
        group=gid,
        extra_groups=[],
        umask=0o022,
        close_fds=True,
    )

    def finish(code: int, reason: str) -> int:
        (private / "result.json").write_text(
            json.dumps({"exit_code": code, "reason": reason}), encoding="utf-8"
        )
        return code if code >= 0 else 128 - code

    while child.poll() is None:
        now = time.monotonic()
        observed = heartbeat.stat().st_mtime_ns
        if observed != current:
            current, last_heartbeat = observed, now
        if deadline is not None and now >= deadline:
            return finish(124, "timeout")
        if now - last_heartbeat >= request["lease_seconds"]:
            return finish(125, "error")
        time.sleep(0.1)
    return finish(child.returncode, "completed")


if __name__ == "__main__":
    # PID 1 exiting also terminates descendants that escaped their parent's process group.
    os._exit(main())
