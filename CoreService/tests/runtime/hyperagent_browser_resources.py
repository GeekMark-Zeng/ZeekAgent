"""Measure only the Windows job containing this replay's Studio and all of its descendants."""

import asyncio
import json
import os
import subprocess
from time import monotonic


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

    def launch(self, command, environment):
        import win32process

        from zeekagent.modules.capabilities.processes.api.windows_job import WindowsJob

        # Assign this fresh test process before its first instruction can create a child.
        flags = (
            win32process.CREATE_SUSPENDED
            | win32process.CREATE_NO_WINDOW
            | win32process.CREATE_UNICODE_ENVIRONMENT
        )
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
