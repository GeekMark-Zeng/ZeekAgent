"""Measure only the Windows job containing this replay's Studio and all of its descendants."""

import asyncio
import json
import os
import subprocess
from contextlib import ExitStack
from time import monotonic


async def wait_for_browser_exit(browser):
    """Use one waiter until the owned child exits, even on a shutdown deadline."""
    # Cancelling the coroutine cannot cancel a Windows worker waiting on a handle.
    # Drain the same waiter before the job may release that handle.
    exited = asyncio.create_task(browser.wait())
    try:
        status = await asyncio.wait_for(asyncio.shield(exited), 12)
    except (TimeoutError, asyncio.CancelledError):
        if not exited.done():
            browser.terminate()
        await exited
        raise
    if status != 0:
        raise RuntimeError(f"Browser host exited with code {status}.")


def _suspended_with_input(command, environment, flags, payload):
    """Give the owned child only two explicitly listed standard handles."""
    import _winapi
    import msvcrt

    import pywintypes

    if not payload or len(payload) > 256:
        raise ValueError("Invalid private browser startup frame.")
    with ExitStack() as stack:
        read_fd, write_fd = os.pipe()
        stack.callback(os.close, read_fd)
        with os.fdopen(write_fd, "wb") as writer:
            writer.write(payload)
        output = stack.enter_context(open(os.devnull, "wb"))
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESTDHANDLES
        startup.hStdInput = msvcrt.get_osfhandle(read_fd)
        startup.hStdOutput = startup.hStdError = msvcrt.get_osfhandle(output.fileno())
        startup.lpAttributeList = {"handle_list": [startup.hStdInput, startup.hStdOutput]}
        os.set_inheritable(read_fd, True)
        os.set_inheritable(output.fileno(), True)
        process, thread, pid, _ = _winapi.CreateProcess(
            command[0],
            subprocess.list2cmdline(command),
            None,
            None,
            True,
            flags,
            environment,
            None,
            startup,
        )
        return pywintypes.HANDLE(process), pywintypes.HANDLE(thread), pid


class BrowserReplayGroup:
    async def __aenter__(self):
        self.job = self.process = None
        return self

    async def __aexit__(self, error, *_):
        try:
            if self.job and error is None:
                deadline = monotonic() + 3
                while self.members() and monotonic() < deadline:  # noqa: ASYNC110
                    await asyncio.sleep(0.02)
                assert not self.members(), (
                    "Studio left native browser processes alive after shutdown."
                )
        finally:
            if self.job:
                self.job.close()
            if self.process:
                self.process.Close()

    def launch(self, command, environment, *, stdin=None):
        import win32process

        from zeekagent.adapters.processes.api.windows_job import WindowsJob

        # Assign this fresh test process before its first instruction can create a child.
        flags = (
            win32process.CREATE_SUSPENDED
            | win32process.CREATE_NO_WINDOW
            | win32process.CREATE_UNICODE_ENVIRONMENT
        )
        if stdin is not None:
            self.process, thread, self.pid = _suspended_with_input(
                command, environment, flags, stdin
            )
        else:
            self.process, thread, self.pid, _ = win32process.CreateProcess(
                command[0],
                subprocess.list2cmdline(command),
                None,
                None,
                False,
                flags,
                environment,
                None,
                win32process.STARTUPINFO(),
            )
        try:
            self.job = WindowsJob(self.pid)
            win32process.ResumeThread(thread)
        except BaseException:
            win32process.TerminateProcess(self.process, 125)
            raise
        finally:
            thread.Close()
        return self

    def members(self):
        return set(
            self.job.api.QueryInformationJobObject(
                self.job.handle, self.job.api.JobObjectBasicProcessIdList
            )
        )

    @property
    def returncode(self):
        import win32event
        import win32process

        if win32event.WaitForSingleObject(self.process, 0) == win32event.WAIT_TIMEOUT:
            return None
        return win32process.GetExitCodeProcess(self.process)

    async def wait(self):
        import win32event

        await asyncio.to_thread(win32event.WaitForSingleObject, self.process, win32event.INFINITE)
        return self.returncode

    def terminate(self):
        self.job.terminate()

    async def memory(self):
        # A renderer can exit between enumeration and reading counters. Verify membership again.
        service = os.getpid()
        for _ in range(4):
            members = self.members()
            assert self.pid in members and service not in members
            identifiers = ",".join(str(pid) for pid in sorted(members | {service}))
            command = (
                f"Get-Process -Id {identifiers} -ErrorAction SilentlyContinue | "
                "Select-Object Id,WorkingSet64,PrivateMemorySize64,HandleCount | "
                "ConvertTo-Json -Compress"
            )
            monitor = await asyncio.create_subprocess_exec(
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                command,
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdout=asyncio.subprocess.PIPE,
            )
            data, _ = await monitor.communicate()
            if members != self.members():
                continue
            assert monitor.returncode == 0
            samples = {row["Id"]: row for row in json.loads(data)}
            if samples.keys() != members | {service}:
                continue
            totals = {}
            for field in ("WorkingSet64", "PrivateMemorySize64", "HandleCount"):
                assert all(samples[pid][field] > 0 for pid in members)
                totals[field] = sum(samples[pid][field] for pid in members)
            return {
                "service": samples[service],
                "browser_host": samples[self.pid],
                "browser_tree": dict(Id=self.pid, ProcessCount=len(members), **totals),
            }
        raise AssertionError("The browser job changed throughout the drained measurement.")
