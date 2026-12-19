"""Verify relocation without changing SDK identity, dependencies or other environments."""

import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import venv
from importlib.resources import files
from filelock import FileLock, Timeout
from zeekagent.adapters.models.api.sdk_environments import SDKRuntimePlan

STUDIO = Path(__file__).resolve().parents[4]
rebase = runpy.run_path(str(STUDIO / "apps/desktop/sidecar/studio_sdk_rebase.py"))["rebase_desktop_sdks"]


class RebaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.data = self.root / "data"
        self.plan = SDKRuntimePlan.model_validate_json(
            files("zeekagent.resources")
            .joinpath("providers/sdk-runtime-locks/chatdeepseek-win32-amd64.json")
            .read_text(encoding="utf-8")
        )
        self.target = self.data / "provider-runtimes" / self.plan.reference[:24]
        self.environment = self.target / "environment"
        venv.create(self.environment, with_pip=False)
        self.manifest = self.target / "manifest.json"
        self.manifest.write_text(self.plan.model_dump_json(), encoding="utf-8")
        self.config = self.environment / "pyvenv.cfg"
        self.old = self.root / "src-tauri/target/debug/core-runtime"
        self.config.write_text(
            f"home = {self.old}\ninclude-system-site-packages = false\n"
            f"version = {sys.version.split()[0]}\nexecutable = {self.old / 'python.exe'}\n",
            encoding="utf-8",
        )
        self.before = self.config.read_bytes()
        self.marker = self.environment / "Lib/site-packages/preserved.txt"
        self.marker.write_text("existing dependency bytes", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def probe(self):
        return subprocess.run(
            [
                str(self.environment / "Scripts/python.exe"),
                "-I",
                "-c",
                "import sys; print(sys.base_prefix)",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def test_relocates_the_interpreter_without_reinstalling_or_changing_identity(self):
        self.assertNotEqual(self.probe().returncode, 0)
        manifest = self.manifest.read_bytes()
        rebase(self.data)
        result = self.probe()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(result.stdout.strip()).resolve(), Path(sys.base_prefix).resolve())
        self.assertEqual(self.manifest.read_bytes(), manifest)
        self.assertEqual(self.marker.read_text(encoding="utf-8"), "existing dependency bytes")
        repaired = self.config.read_bytes()
        self.assertEqual(rebase(self.data), 0)
        self.assertEqual(self.config.read_bytes(), repaired)

    def test_does_not_touch_an_environment_owned_by_another_python_distribution(self):
        self.config.write_text(
            self.config.read_text().replace(str(self.old), str(self.root / "custom-python"))
        )
        original = self.config.read_bytes()
        self.assertEqual(rebase(self.data), 0)
        self.assertEqual(self.config.read_bytes(), original)

    def set_patch_version(self, delta):
        major, minor, micro = sys.version_info[:3]
        version = f"{major}.{minor}.{micro + delta}"
        self.config.write_text(self.config.read_text().replace(sys.version.split()[0], version))

    def test_rebinds_an_older_patch_release_once_with_the_same_locked_packages(self):
        self.set_patch_version(-1)
        manifest = self.manifest.read_bytes()
        self.assertEqual(rebase(self.data), 1)
        self.assertEqual(self.probe().returncode, 0)
        self.assertIn(f"version = {sys.version.split()[0]}", self.config.read_text())
        self.assertEqual(self.manifest.read_bytes(), manifest)
        self.assertEqual(self.marker.read_text(encoding="utf-8"), "existing dependency bytes")
        self.assertEqual(rebase(self.data), 0)

    def test_rolls_back_a_failed_patch_release_probe(self):
        self.set_patch_version(-1)
        original = self.config.read_bytes()
        with patch.object(subprocess, "run", side_effect=TimeoutError), self.assertRaises(TimeoutError):
            rebase(self.data)
        self.assertEqual(self.config.read_bytes(), original)

    def test_rejects_a_patch_downgrade(self):
        self.set_patch_version(1)
        original = self.config.read_bytes()
        with self.assertRaisesRegex(ValueError, "version"):
            rebase(self.data)
        self.assertEqual(self.config.read_bytes(), original)

    def test_rejects_a_python_minor_version_change_without_altering_the_environment(self):
        self.config.write_text(self.config.read_text().replace(sys.version.split()[0], "3.11.0"))
        original = self.config.read_bytes()
        with self.assertRaisesRegex(ValueError, "version"):
            rebase(self.data)
        self.assertEqual(self.config.read_bytes(), original)

    def test_does_not_rewrite_a_linked_configuration(self):
        os.link(self.config, self.root / "outside.cfg")
        with self.assertRaisesRegex(ValueError, "linked"):
            rebase(self.data)
        self.assertEqual((self.root / "outside.cfg").read_bytes(), self.before)

    def test_does_not_modify_environments_while_the_service_is_running(self):
        with FileLock(str(self.data / "service.lock")):
            with self.assertRaises(Timeout):
                rebase(self.data)
        self.assertEqual(self.config.read_bytes(), self.before)


if __name__ == "__main__":
    unittest.main()
