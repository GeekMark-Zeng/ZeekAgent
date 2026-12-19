"""Own a Windows process tree using a non-inheritable kill-on-close Job Object."""

from typing import Any


class WindowsJob:
    def __init__(self, pid: int) -> None:
        import win32api  # type: ignore[import-untyped]
        import win32con  # type: ignore[import-untyped]
        import win32job  # type: ignore[import-untyped]

        self.api: Any = win32job
        self.handle: Any = win32job.CreateJobObject(None, "")
        process = None
        try:
            info = win32job.QueryInformationJobObject(
                self.handle, win32job.JobObjectExtendedLimitInformation
            )
            info["BasicLimitInformation"]["LimitFlags"] = (
                win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            )
            win32job.SetInformationJobObject(
                self.handle, win32job.JobObjectExtendedLimitInformation, info
            )
            process = win32api.OpenProcess(
                win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid
            )
            win32job.AssignProcessToJobObject(self.handle, process)
        except BaseException:
            self.handle.Close()
            raise
        finally:
            if process is not None:
                process.Close()

    def terminate(self) -> None:
        self.api.TerminateJobObject(self.handle, 125)

    def close(self) -> None:
        self.handle.Close()
