"""Optional, job-local observation of direct Python children in an isolated unittest run.

Only the host owns the completion port. A missing/late notification or unsupported
Windows query contributes no evidence. No process list, environment, or workspace
file is inspected. Never log the transient command or pass it to the model.
"""

import ctypes as c
import os
import sys
from ctypes import wintypes as w
from pathlib import Path, PureWindowsPath
from threading import Lock, Thread
from typing import Any

from zeekagent.modules.capabilities.processes.internal.integrations.validation_launches import (
    Launches,
    LaunchIntervals,
)

NEW_PROCESS = 6
EXIT_PROCESS = 7
JOB_ASSOCIATE_COMPLETION_PORT = 7
QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_COMMAND_LINE_INFORMATION = 60


class _Windows:
    def __init__(self) -> None:
        self.api = api = c.WinDLL("kernel32", use_last_error=True)
        api.CreateIoCompletionPort.argtypes = [w.HANDLE, w.HANDLE, c.c_size_t, w.DWORD]
        api.CreateIoCompletionPort.restype = w.HANDLE
        api.GetQueuedCompletionStatus.argtypes = [
            w.HANDLE,
            c.POINTER(w.DWORD),
            c.POINTER(c.c_size_t),
            c.POINTER(c.c_void_p),
            w.DWORD,
        ]
        api.PostQueuedCompletionStatus.argtypes = [w.HANDLE, w.DWORD, c.c_size_t, c.c_void_p]
        api.SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
        api.CloseHandle.argtypes = [w.HANDLE]
        api.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
        api.GetProcessTimes.argtypes = [w.HANDLE, *([c.POINTER(w.FILETIME)] * 4)]
        api.LocalFree.argtypes = [w.HANDLE]
        api.LocalFree.restype = w.HANDLE
        self.query = c.WinDLL("ntdll").NtQueryInformationProcess
        self.query.argtypes = [w.HANDLE, w.DWORD, c.c_void_p, w.ULONG, c.POINTER(w.ULONG)]
        self.parse = c.WinDLL("shell32").CommandLineToArgvW
        self.parse.argtypes = [w.LPCWSTR, c.POINTER(c.c_int)]
        self.parse.restype = c.POINTER(w.LPWSTR)

    def python_child(
        self, job: Any, pid: int, interpreter: str
    ) -> tuple[int, int | None, list[str]] | None:
        import win32api  # type: ignore[import-untyped]
        import win32job  # type: ignore[import-untyped]

        process = win32api.OpenProcess(QUERY_LIMITED_INFORMATION, False, pid)
        try:
            # The PID in a queued message may already have been recycled.
            if not win32job.IsProcessInJob(process, job):
                return None
            handle = int(process)
            image = c.create_unicode_buffer(32768)
            size = w.DWORD(len(image))
            if not self.api.QueryFullProcessImageNameW(handle, 0, image, c.byref(size)):
                return None
            if os.path.normcase(image.value) != interpreter:
                return None
            times = [w.FILETIME() for _ in range(4)]
            created = None
            if self.api.GetProcessTimes(handle, *(c.byref(value) for value in times)):
                created = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
            # PROCESS_BASIC_INFORMATION layout on the pinned Windows x64 backend.
            basic = (c.c_size_t * 6)()
            if self.query(handle, 0, c.byref(basic), c.sizeof(basic), None) or basic[4] != pid:
                return None
            # The kernel returns a self-contained UNICODE_STRING. Never follow a
            # pointer outside the caller's local buffer, including on a short reply.
            data = c.create_string_buffer(65560)
            used = w.ULONG()
            if self.query(handle, PROCESS_COMMAND_LINE_INFORMATION, data, len(data), c.byref(used)):
                return None
            length = c.c_ushort.from_buffer(data).value
            start = c.c_void_p.from_buffer(data, 8).value
            if (
                not start
                or not length
                or length % 2
                or used.value > len(data)
                or start < c.addressof(data) + 16
                or start + length > c.addressof(data) + used.value
            ):
                return None
            raw = c.wstring_at(start, length // 2)
            if "\0" in raw:
                return None
            count = c.c_int()
            pointers = self.parse(raw, c.byref(count))
            if not pointers:
                return None
            try:
                if not 1 < count.value <= 257:
                    return None
                return basic[5], created, [pointers[i] for i in range(count.value)]
            finally:
                self.api.LocalFree(pointers)
        finally:
            process.Close()


class ValidationMonitor:
    def __init__(self, root: Path, args: list[str]) -> None:
        self.intervals = LaunchIntervals(PureWindowsPath(root))
        self.arguments = args
        self.cursor = 0
        self.port: int | None = None
        self.thread: Thread | None = None
        self.runner: int | None = None
        self.done = False
        self._closing = Lock()

    def attach(self, job: Any, guard: int) -> None:
        if c.sizeof(c.c_void_p) != 8:
            return
        try:
            self.interpreter = os.path.normcase(
                str((Path(sys.base_prefix) / "python.exe").resolve())
            )
            self.win = _Windows()
            self.port = self.win.api.CreateIoCompletionPort(-1, None, 0, 1)
            if not self.port:
                return
            info = (c.c_void_p * 2)(1, self.port)
            if not self.win.api.SetInformationJobObject(
                int(job), JOB_ASSOCIATE_COMPLETION_PORT, c.byref(info), c.sizeof(info)
            ):
                self.close()
                return
            worker = Thread(
                target=self._watch, args=(job, guard), name="validation-job", daemon=True
            )
            worker.start()
            self.thread = worker
        except Exception:
            # Observation is optional. The job lifetime and execution policy are mandatory.
            self.intervals.ambiguous = True
            self.close()

    def _watch(self, job: Any, guard: int) -> None:
        code, key, pid = w.DWORD(), c.c_size_t(), c.c_void_p()
        try:
            while True:
                ready = self.win.api.GetQueuedCompletionStatus(
                    self.port, c.byref(code), c.byref(key), c.byref(pid), 100
                )
                if not ready or not pid.value:
                    if self.done:
                        return
                    continue
                if key.value != 1 or pid.value == guard:
                    continue
                if code.value == EXIT_PROCESS:
                    if pid.value == self.runner:
                        return
                    self.intervals.exited(pid.value, self.cursor)
                    continue
                if code.value != NEW_PROCESS:
                    continue
                try:
                    member = self.win.python_child(job, pid.value, self.interpreter)
                except Exception:
                    # Exited between delivery and opening a handle, or query unsupported.
                    continue
                if member is None:
                    continue
                parent, created, argv = member
                if self.runner is None:
                    if argv[1:] == self.arguments:
                        self.runner = pid.value
                elif parent == self.runner:
                    self.intervals.started(pid.value, argv, self.cursor, created=created)
        except Exception:
            self.intervals.ambiguous = True

    def close(self) -> None:
        # Cancellation may race an off-thread finish after the command exits.
        with self._closing:
            if not self.port:
                return
            self.done = True
            if self.thread:
                self.win.api.PostQueuedCompletionStatus(self.port, 0, 0, None)
                self.thread.join()
            self.win.api.CloseHandle(self.port)
            self.port = None
            self.arguments = []

    def finish(self, stderr: bytes) -> Launches:
        self.close()
        return self.intervals.resolve(stderr)
