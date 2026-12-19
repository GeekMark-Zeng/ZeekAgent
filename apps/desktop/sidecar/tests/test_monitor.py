"""Exercise process-exit evidence without relying on the desktop's exit handler."""
from contextlib import ExitStack, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

STUDIO = Path(__file__).resolve().parents[4]
RUNTIME = STUDIO / "desktop-resources/core-runtime"


class MonitorTests(unittest.TestCase):
    def test_acknowledges_startup_while_ready_marker_is_open(self):
        detach = runpy.run_path(str(STUDIO / "apps/desktop/sidecar/studio_monitor.py"))["detach"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            ready, control, log = root / "ready", root / "control", root / "exit.log"
            parent = subprocess.Popen(
                [str(RUNTIME / "python.exe"), "-I", "-c", "import sys; sys.stdin.buffer.read(1)"],
                stdin=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            options = SimpleNamespace(pid=parent.pid, ready=ready, control=control, log=log)
            exists = Path.exists
            watchers = []
            popen = subprocess.Popen

            def start_watcher(*args, **kwargs):
                watcher = popen(*args, **kwargs)
                watchers.append(watcher)
                return watcher

            try:
                with ExitStack() as stack:
                    def observe_marker(path):
                        present = exists(path)
                        if present and path == ready:
                            stack.enter_context(path.open("rb"))
                        return present

                    output = StringIO()
                    with (
                        patch.object(Path, "exists", observe_marker),
                        patch.object(subprocess, "Popen", start_watcher),
                        redirect_stdout(output),
                    ):
                        detach(options)
                    self.assertRegex(output.getvalue(), r"^STARTED:\d+\s*$")
            finally:
                control.touch()
                parent.communicate(timeout=5)
                for watcher in watchers:
                    watcher.wait(timeout=5)
            self.assertTrue(json.loads(log.read_text(encoding="utf-8"))["shutdown_requested"])
            self.assertFalse(ready.exists())
            self.assertFalse(control.exists())

    def test_records_forced_parent_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = subprocess.Popen([str(RUNTIME / "python.exe"), "-I", "-c", "import time; time.sleep(30)"],
                                      creationflags=subprocess.CREATE_NO_WINDOW)
            path = Path(directory) / "exit.log"
            monitor = subprocess.Popen([str(RUNTIME / "python.exe"), "-I", str(STUDIO / "apps/desktop/sidecar/studio_monitor.py"),
                                        "--pid", str(parent.pid), "--log", str(path)],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                time.sleep(0.5)
                parent.kill()
                parent.wait(timeout=5)
                output, error = monitor.communicate(timeout=10)
                self.assertEqual(monitor.returncode, 0, error.decode(errors="replace"))
                self.assertTrue(path.is_file(), output)
                event = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(event["pid"], parent.pid)
                self.assertNotEqual(event["exit_code"], 0)
                self.assertFalse(event["shutdown_requested"])
            finally:
                for process in (monitor, parent):
                    if process.poll() is None:
                        process.kill()
                    process.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
