"""Verify that the packaged runtime remains relocatable and retains native Python features."""

import json
import hashlib
import os
import tomllib
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.request

STUDIO = Path(__file__).resolve().parents[4]
RUNTIME = Path(os.environ.get("STUDIO_TEST_RUNTIME_DIR", STUDIO / "desktop-resources/core-runtime"))


class BundleTests(unittest.TestCase):
    def test_bundled_browser_has_no_retired_webview2_assets(self) -> None:
        root = RUNTIME / "Lib/site-packages/zeekagent/resources/browser_sdk"
        for name in ("electron.cjs", "scenario-runner.cjs", "launch.cjs"):
            self.assertTrue((root / name).is_file(), name)
        for name in (
            "webview2.cjs",
            "host.exe",
            "host-build.json",
            "WEBVIEW2-LICENSE.txt",
            "native",
        ):
            with self.subTest(asset=name):
                self.assertFalse((root / name).exists(), name)

    def test_bundled_webkit_runs_inside_native_isolation(self) -> None:
        probe = """
import asyncio, json, pathlib, sys
from zeekagent.adapters.browser.api.browser_sdk_process import BrowserSdkExecutor
from zeekagent.adapters.browser.api.browser_sdk_runtime import node_executable, runtime_directory
from zeekagent.domain.browser_tools import BrowserScenario
root = runtime_directory()
assert node_executable().parent == root
assert (root / 'NODE-LICENSE.txt').stat().st_size > 0
async def check():
    directory = pathlib.Path(sys.argv[1])
    (directory/'index.html').write_text('<button onclick="this.textContent=123">Start</button>')
    scenario = BrowserScenario(engine='webkit', entry_path='index.html', input_paths=['index.html'], calls=[
        {'tool':'browser_click','arguments':{'target':'button'}},
        {'tool':'browser_verify_text_visible','arguments':{'text':'123'}},
    ])
    async def sink(stream,data): pass
    result = await BrowserSdkExecutor(directory, directory/'service').run(
        [str(node_executable()),str(root/'launch.cjs'),scenario.model_dump_json()], directory, sink,
        timeout_seconds=25,max_output_bytes=128*1024)
    assert result.exit_code == 0, result.stdout
    assert json.loads(result.stdout)['assertions']==1
asyncio.run(check())
assert not (root.parent / 'browser_mcp').exists()
print('Pinned SDK/WebKit page verified inside native isolation; Chromium requires its paired desktop host.')
"""
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [str(RUNTIME / "python.exe"), "-I", "-c", probe, directory],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_bundled_coding_resources_match_the_current_service_source(self) -> None:
        probe = """
import hashlib, json
from importlib.metadata import version
from importlib.resources import files
from zeekagent.resources.agents import definitions
package = files('zeekagent')
root = package.joinpath('resources/skills')
print(json.dumps({
    'version': version('zeekagent-core'),
    'skills': {entry.name: hashlib.sha256(entry.joinpath('SKILL.md').read_bytes()).hexdigest() for entry in root.iterdir() if entry.joinpath('SKILL.md').is_file()},
    'roles': sorted(definitions()),
    'modules': {path.relative_to(package).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in package.rglob('*.py')},
}))
"""
        result = subprocess.run(
            [str(RUNTIME / "python.exe"), "-I", "-c", probe],
            cwd=RUNTIME,
            capture_output=True,
            text=True,
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(result.stdout)
        source = STUDIO
        expected = tomllib.loads((source / "pyproject.toml").read_text(encoding="utf-8"))[
            "project"
        ]["version"]
        self.assertEqual(actual["version"], expected)
        self.assertEqual(
            actual["skills"],
            {
                path.parent.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in (source / "resources/skills").glob("*/SKILL.md")
            },
        )
        self.assertGreaterEqual(len(actual["skills"]), 5)
        self.assertEqual(set(actual["roles"]), {"zeekagent"})
        self.assertEqual(
            actual["modules"],
            {
                (owner.removeprefix("zeekagent").replace(".", "/").lstrip("/") + "/"
                 + path.relative_to(source / directory).as_posix()).lstrip("/"): hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
                for owner, directory in tomllib.loads(
                    (source / "pyproject.toml").read_text(encoding="utf-8")
                )["tool"]["setuptools"]["package-dir"].items()
                for path in (source / directory).rglob("*.py")
                if "node_modules" not in path.parts
            },
        )

    def test_interpreter_supports_plugin_venvs_native_processes_and_vendor_search(self) -> None:
        probe = """
import asyncio, os, pathlib, subprocess, sys
from zeekagent.adapters.processes.api.native_process import NativeExecutor
from zeekagent.adapters.processes.api.windows_job import WindowsJob
import zeekagent
root = pathlib.Path(sys.argv[1])
assert pathlib.Path(zeekagent.__file__).is_relative_to(sys.prefix), sys.path
assert pathlib.Path(sys.base_prefix) == pathlib.Path(sys.executable).parent
job = WindowsJob(os.getpid())
async def sink(name, data):
    pass
async def check():
    result = await NativeExecutor().run([sys.executable, '-I', '-c', 'print(42)'], root, sink, timeout_seconds=10, max_output_bytes=1000)
    assert result.exit_code == 0, result
    assert result.stdout.strip() == b'42', result
asyncio.run(check())
subprocess.run([sys.executable, '-I', '-m', 'venv', str(root / 'plugin')], check=True, capture_output=True)
python = root / 'plugin/Scripts/python.exe'
assert subprocess.check_output([str(python), '-I', '-c', 'print(21 * 2)']).strip() == b'42'
assert b'pip ' in subprocess.check_output([str(python), '-I', '-m', 'pip', '--version'])
rg = pathlib.Path(zeekagent.__file__).parent / 'resources/vendor/ripgrep/win32-x86_64/rg.exe'
assert b'ripgrep 15.2.0' in subprocess.check_output([str(rg), '--version'])
print('native processes, plugin venv, pip, and vendor search verified', flush=True)
os._exit(0)
"""
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [str(RUNTIME / "python.exe"), "-I", "-c", probe, directory],
                cwd=directory,
                capture_output=True,
                text=True,
                timeout=60,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(
                "native processes, plugin venv, pip, and vendor search verified", result.stdout
            )

    def launch(self, directory: str) -> tuple[subprocess.Popen, dict]:
        process = subprocess.Popen(
            [
                str(RUNTIME / "python.exe"),
                "-I",
                "-u",
                str(RUNTIME / "studio_supervisor.py"),
                "service",
                "--data-dir",
                directory,
                "--nonce",
                "bundle-test",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.addCleanup(self.cleanup_process, process)
        process.stdin.write("browser_pair " + "a" * 64 + "\n")
        process.stdin.flush()
        output: queue.Queue[str] = queue.Queue()

        def read_output():
            for item in process.stdout:
                output.put(item)

        threading.Thread(target=read_output, daemon=True).start()
        started = output.get(timeout=60)
        self.assertTrue(started.startswith("STUDIO_CHILD_STARTED "), started)
        identity = json.loads(started.removeprefix("STUDIO_CHILD_STARTED "))
        line = output.get(timeout=60)
        self.assertTrue(line.startswith("STUDIO_CORE_READY "), line)
        ready = json.loads(line.removeprefix("STUDIO_CORE_READY "))
        self.assertEqual(ready["nonce"], "bundle-test")
        self.assertEqual(ready["pid"], identity["pid"])
        return process, ready

    @staticmethod
    def cleanup_process(process: subprocess.Popen) -> None:
        if process.stdin and not process.stdin.closed:
            process.stdin.close()
        try:
            process.wait(timeout=25)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        if process.stdout:
            process.stdout.close()

    def assert_stopped(self, endpoint: str) -> None:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                with opener.open(endpoint + "/api/v1/health", timeout=0.2):
                    pass
            except OSError:
                return
            time.sleep(0.05)
        self.fail("The owned service still responds after its parent exited")

    def test_parent_pipe_eof_requests_graceful_service_shutdown(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            process, ready = self.launch(directory)
            process.stdin.close()
            self.assertEqual(process.wait(timeout=25), 0)
            self.assert_stopped(ready["endpoint"])
            self.assertTrue((Path(directory) / "zeek.db").is_file())

    def test_forced_supervisor_exit_terminates_the_owned_python_process(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            process, ready = self.launch(directory)
            process.kill()
            process.wait(timeout=5)
            self.assert_stopped(ready["endpoint"])


if __name__ == "__main__":
    unittest.main()
