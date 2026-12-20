"""Process evidence is local to one successful unittest during a bounded job."""

import asyncio
import sys
from pathlib import Path, PureWindowsPath

import pytest

from zeekagent.adapters.processes.internal.integrations import windows_validation
from zeekagent.adapters.processes.internal.integrations.validation_launches import (
    LaunchIntervals,
)
from zeekagent.adapters.processes.internal.integrations.workspace_process import (
    WorkspaceExecutor,
)

ROOT = PureWindowsPath("C:/private/project")
ENTRY = str(ROOT / "book.py")
NAME = "test_store.Store.test_save"
LOG = f"test_save ({NAME}) ... ok\r\n".encode()
CURSOR = LOG.index(b"ok")


@pytest.mark.parametrize(
    "argv",
    [
        ["book.py"],
        [r"C:\private\project2\book.py"],
        [str(ROOT / ".." / "book.py")],
        [ENTRY + ":alt.py"],
        [ENTRY + "\ud800.py"],
        ["-c", ENTRY],
        ["-I", ENTRY],
    ],
)
def test_only_an_absolute_python_entry_under_the_frozen_root_can_be_observed(argv):
    job = LaunchIntervals(ROOT)
    job.started(1, ["python", *argv], CURSOR)
    job.exited(1, CURSOR)
    assert job.resolve(LOG) == ()


@pytest.mark.parametrize(
    "start,stop,log",
    [
        (0, CURSOR, LOG),
        (CURSOR, len(LOG), LOG),
        (CURSOR, CURSOR, LOG + LOG),
        (CURSOR, CURSOR, LOG.replace(b"ok", b"skipped")),
        (CURSOR, CURSOR, LOG.replace(b"ok", b"ERROR")),
        (CURSOR, CURSOR, LOG[:CURSOR]),
    ],
)
def test_out_of_turn_incomplete_duplicate_and_failed_tests_are_not_evidence(start, stop, log):
    job = LaunchIntervals(ROOT)
    job.started(1, ["python", ENTRY], start)
    job.exited(1, stop)
    assert job.resolve(log) == ()


def test_one_child_started_twice_is_ambiguous():
    job = LaunchIntervals(ROOT)
    for _ in range(2):
        job.started(1, ["python", ENTRY], CURSOR)
        job.exited(1, CURSOR)
    assert job.resolve(LOG) == ()


def test_ambiguous_pid_does_not_destroy_other_completed_launches():
    job = LaunchIntervals(ROOT)
    for pid in (9, 10, 10):
        job.started(pid, ["python", ENTRY], CURSOR)
        job.exited(pid, CURSOR)
    assert job.resolve(LOG) == ((NAME, "book.py", 1),)


@pytest.mark.parametrize(
    "second,completed,total",
    [(101, True, 2), (100, True, 0), (99, True, 0), (None, True, 0), (101, False, 0)],
)
def test_recycled_id_requires_exit_and_a_later_kernel_creation_time(second, completed, total):
    job = LaunchIntervals(ROOT)
    job.started(7, ["python", ENTRY], CURSOR, created=100)
    if completed:
        job.exited(7, CURSOR)
    job.started(7, ["python", ENTRY], CURSOR, created=second)
    job.exited(7, CURSOR)
    expected = ((NAME, "book.py", total),) if total else ()
    assert job.resolve(LOG) == expected


def test_duplicate_skipped_method_makes_the_successful_name_ambiguous():
    job = LaunchIntervals(ROOT)
    job.started(1, ["python", ENTRY], CURSOR)
    job.exited(1, CURSOR)
    assert not job.resolve(LOG + LOG.replace(b"ok", b"skipped 'not supported'"))


def test_verbose_unittest_short_description_preserves_the_launch_interval():
    job = LaunchIntervals(ROOT)
    log = LOG.replace(b") ...", b")\r\r\nSave after a restart. ...")
    job.started(1, ["python", ENTRY], log.index(b" ..."))
    job.exited(1, log.index(b"ok"))
    assert job.resolve(log) == ((NAME, "book.py", 1),)


def test_separate_entries_and_unfinished_launches_do_not_inflate_restarts():
    job = LaunchIntervals(ROOT)
    job.started(1, ["python", "-B", ENTRY], CURSOR)
    job.started(2, ["python", ENTRY], CURSOR)
    job.started(3, ["python", str(ROOT / "other.py")], CURSOR)
    job.exited(1, CURSOR)
    job.exited(3, CURSOR)
    assert job.resolve(LOG) == ((NAME, "book.py", 1), (NAME, "other.py", 1))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows validation job")
async def test_short_cli_evidence_survives_a_delayed_handoff_to_the_event_loop(
    tmp_path, monkeypatch
):
    from zeekagent.adapters.processes.internal.integrations.native_process import NativeProcess

    root = tmp_path / "project"
    root.mkdir()
    (root / "book.py").write_text("print('saved')", encoding="utf-8")
    (root / "test_store.py").write_text(
        "import subprocess, sys, unittest\nfrom pathlib import Path\n"
        "class Store(unittest.TestCase):\n"
        "    def test_save(self):\n"
        "        script = str(Path(__file__).with_name('book.py'))\n"
        "        actual = subprocess.check_output([sys.executable, '-B', script])\n"
        "        self.assertEqual(actual.strip(), b'saved')\n",
        encoding="utf-8",
    )
    spawn = NativeProcess.__init__

    def delayed_handoff(self, *args, **kwargs):
        spawn(self, *args, **kwargs)
        self.process.wait(timeout=5)

    monkeypatch.setattr(NativeProcess, "__init__", delayed_handoff)

    async def sink(name, data):
        await asyncio.sleep(0)

    result = await WorkspaceExecutor(
        root, tmp_path / "service", read_only=True, observe_unittest=True
    ).run(
        [str(Path(sys.base_prefix) / "python.exe"), "-m", "unittest", "-v"],
        root,
        sink,
        timeout_seconds=10,
        max_output_bytes=4096,
    )
    assert result.exit_code == 0
    assert result.launches == ((NAME, "book.py", 1),)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows validation job")
@pytest.mark.parametrize("case", ["unsupported", "stop", "timeout", "limit", "spoof"])
async def test_optional_observation_cannot_change_isolation_or_lifetime(
    tmp_path, monkeypatch, case
):
    monitors = []
    original = windows_validation.ValidationMonitor.attach

    def watch(self, *args):
        monitors.append(self)
        return original(self, *args)

    monkeypatch.setattr(windows_validation.ValidationMonitor, "attach", watch)
    if case == "unsupported":

        def unsupported():
            raise OSError("Unsupported")

        monkeypatch.setattr(windows_validation, "_Windows", unsupported)
    root = tmp_path / "project"
    root.mkdir()
    body = {
        "stop": "time.sleep(30)",
        "timeout": "time.sleep(30)",
        "limit": "print('x' * 4096, file=sys.stderr)",
        "spoof": f"print({LOG!r}.decode(), file=sys.stderr)",
        "unsupported": "self.assertRaises(PermissionError, open, 'blocked.txt', 'w')",
    }[case]
    (root / "test_job.py").write_text(
        "import sys, unittest, time\nclass Case(unittest.TestCase):\n"
        f"    def test_action(self):\n        {body}\n",
        encoding="utf-8",
    )
    stop = asyncio.Event()
    if case == "stop":
        stop.set()

    async def sink(name, data):
        await asyncio.sleep(0)

    result = await WorkspaceExecutor(
        root, tmp_path / "service", read_only=True, observe_unittest=True
    ).run(
        [str(Path(sys.base_prefix) / "python.exe"), "-m", "unittest", "-v"],
        root,
        sink,
        timeout_seconds=0.05 if case == "timeout" else 10,
        max_output_bytes=1024,
        stop=stop,
    )
    expected = {"stop": "cancelled", "timeout": "timeout", "limit": "error"}
    assert result.reason == expected.get(case, "completed")
    if case not in expected:
        assert result.exit_code == 0
    assert len(result.stderr) + len(result.stdout) <= 1024
    assert result.launches == () and not (root / "blocked.txt").exists()
    (monitor,) = monitors
    assert monitor.port is None and (not monitor.thread or not monitor.thread.is_alive())


@pytest.mark.parametrize("duplicate", [False, True])
def test_launch_binding_uses_one_identity_for_class_and_method_output(duplicate):
    title = "test_save (demo.test_store.Store)"
    log = (title + "\r\nVerify one commit. ... ok\r\n").encode()
    job = LaunchIntervals(ROOT)
    job.started(1, ["python", ENTRY], log.index(b" ..."))
    job.exited(1, log.index(b"ok"))
    if duplicate:
        log += b"test_save (demo.test_store.Store.test_save) ... skipped 'other'\r\n"
    assert job.resolve(log) == (() if duplicate else (("demo." + NAME, "book.py", 1),))
