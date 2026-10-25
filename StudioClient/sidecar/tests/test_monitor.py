"""Exercise process-exit evidence without relying on the desktop's exit handler."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

STUDIO = Path(__file__).resolve().parents[2]
RUNTIME = STUDIO / "desktop-resources/core-runtime"


class MonitorTests(unittest.TestCase):
    def test_records_forced_parent_exit(self):
        with tempfile.TemporaryDirectory() as directory:
            parent = subprocess.Popen([str(RUNTIME / "python.exe"), "-I", "-c", "import time; time.sleep(30)"],
                                      creationflags=subprocess.CREATE_NO_WINDOW)
            path = Path(directory) / "exit.log"
            monitor = subprocess.Popen([str(RUNTIME / "python.exe"), "-I", str(STUDIO / "sidecar/studio_monitor.py"),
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
