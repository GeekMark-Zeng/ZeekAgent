"""Own the bundled service or SDK process tree without a native desktop launcher."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import runpy
import time


def supervise(mode: str, data_dir: Path, nonce: str, action: str | None, integration: str | None,
              proxy_env: str | None, debugpy: Path | None = None) -> int:
    if os.name != "nt":
        raise RuntimeError("This desktop runtime supports Windows only.")
    from zeekagent.modules.capabilities.processes.api.windows_job import WindowsJob

    # Assign the supervisor BEFORE spawning. Windows automatically assigns every
    # descendant to this job; there is no child-execution-before-assignment race.
    # The handle is non-inheritable, so terminating this supervisor closes the
    # last handle even if descendants still hold stdout or other pipe handles.
    job = WindowsJob(os.getpid())
    control = os.fdopen(os.dup(sys.stdin.fileno()), "rb", buffering=0)
    os.set_inheritable(control.fileno(), False)
    runtime = Path(sys.executable).resolve().parent
    if mode == "service":
        from filelock import Timeout
        try:
            checking_at = time.perf_counter()
            namespace = runpy.run_path(str(runtime / "studio_sdk_rebase.py"))
            repaired = namespace["rebase_desktop_sdks"](data_dir)
            print("STUDIO_STARTUP " + json.dumps({
                "stage": "sdk_rebase", "elapsed_ms": round((time.perf_counter() - checking_at) * 1000, 2),
            }), file=sys.stderr, flush=True)
        except Timeout:
            print("STUDIO_CORE_ERROR " + json.dumps({"nonce": nonce, "reason": "data_directory_busy"}), flush=True)
            raise
        except Exception:
            print("STUDIO_CORE_ERROR " + json.dumps({"nonce": nonce, "reason": "sdk_runtime_unavailable"}), flush=True)
            raise
        if repaired:
            print(f"Rebound {repaired} desktop SDK Python environment(s).", file=sys.stderr, flush=True)
    script = "studio_core.py" if mode == "service" else "studio_provider_runtime.py"
    command = [sys.executable, "-I", "-u"]
    if debugpy is not None:
        if mode != "service" or not debugpy.is_absolute() or not (debugpy / "__main__.py").is_file():
            raise ValueError("The service debugger must be an installed debugpy package.")
        command.extend([str(debugpy), "--connect", "127.0.0.1:5678", "--configure-subProcess", "false"])
    command.append(str(runtime / script))
    if mode == "sdk":
        if action not in {"inspect", "install", "upgrade"} or not integration:
            raise ValueError("A declared SDK action and integration are required.")
        command.extend([action, integration])
    command.extend(["--data-dir", str(data_dir)])
    if mode == "service":
        command.extend(["--nonce", nonce])
    elif proxy_env:
        command.extend(["--proxy-env", proxy_env])
    child = subprocess.Popen(
        command, cwd=data_dir, stdin=subprocess.PIPE if mode == "service" else subprocess.DEVNULL,
        stdout=sys.stdout, stderr=sys.stderr, close_fds=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if mode == "service":
        print("STUDIO_CHILD_STARTED " + json.dumps({"nonce": nonce, "pid": child.pid}), flush=True)

    def stop_on_parent_exit() -> None:
        try:
            while True:
                line = control.readline(4096)
                if not line or line.strip() == b"shutdown":
                    break
                if mode == "service" and line.startswith(b"browser_pair ") and child.stdin:
                    child.stdin.write(line)
                    child.stdin.flush()
            if mode == "service" and child.stdin:
                try:
                    child.stdin.write(b"shutdown\n")
                    child.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
                try:
                    child.wait(timeout=21)
                    return
                except subprocess.TimeoutExpired:
                    pass
            job.terminate()
        except (OSError, ValueError):
            job.terminate()

    threading.Thread(target=stop_on_parent_exit, name="desktop-owner", daemon=True).start()
    result = child.wait()
    # ExitProcess preserves the child's code before Windows closes the job. Do
    # not close the job explicitly while this supervisor still belongs to it.
    os._exit(result if 0 <= result <= 255 else 1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Studio-owned process supervisor")
    parser.add_argument("mode", choices=["service", "sdk"])
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--nonce", required=True)
    parser.add_argument("--action", choices=["inspect", "install", "upgrade"])
    parser.add_argument("--integration")
    parser.add_argument("--proxy-env")
    parser.add_argument("--debugpy", type=Path)
    args = parser.parse_args()
    if not args.data_dir.is_absolute():
        parser.error("The service data directory must be absolute.")
    try:
        supervise(args.mode, args.data_dir.resolve(), args.nonce, args.action, args.integration,
                  args.proxy_env, args.debugpy)
    except Exception:
        # Do not echo inherited secrets, proxy values, or user content.
        parser.exit(1, "Unable to start the bundled process supervisor.\n")


if __name__ == "__main__":
    main()
