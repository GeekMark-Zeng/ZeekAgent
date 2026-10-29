"""Verify actual WebView2 processes against their owning native Job and tokens."""

import ctypes
from ctypes import wintypes
from typing import Any


def audit_browser_processes(channel: Any, frame: dict[str, Any]) -> dict[str, bool]:
    kernel, security = (
        ctypes.WinDLL("kernel32", use_last_error=True),
        ctypes.WinDLL("advapi32", use_last_error=True),
    )
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.IsProcessInJob.argtypes = [
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.BOOL),
    ]
    kernel.GetProcessMitigationPolicy.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_size_t,
    ]
    security.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    security.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    security.IsTokenRestricted.argtypes = [wintypes.HANDLE]
    processes = frame.get("processes")
    if not isinstance(processes, list) or not processes:
        raise OSError("WebView2 did not report its owned native processes.")
    job = channel.process.job
    if job is None:
        raise OSError("The browser process has no owned Windows Job.")
    renderers = 0
    for item in [
        {"pid": frame["worker_pid"], "kind": -1},
        {"pid": frame["host_pid"], "kind": -1},
        *processes,
    ]:
        process = kernel.OpenProcess(0x1000, False, int(item["pid"]))
        if not process:
            raise OSError("A browser process could not be audited before continuation.")
        token = wintypes.HANDLE()
        try:
            owned, container, size = wintypes.BOOL(), wintypes.DWORD(), wintypes.DWORD()
            if (
                not kernel.IsProcessInJob(process, int(job.handle), ctypes.byref(owned))
                or not owned.value
            ):
                raise OSError("A browser process escaped its exact owning Job.")
            if (
                not security.OpenProcessToken(process, 8, ctypes.byref(token))
                or not security.GetTokenInformation(
                    token, 29, ctypes.byref(container), ctypes.sizeof(container), ctypes.byref(size)
                )
                or container.value != 1
            ):
                raise OSError("A browser process is outside the required AppContainer.")
            # COREWEBVIEW2_PROCESS_KIND_RENDERER is 1 in the pinned Microsoft SDK.
            if item["kind"] == 1:
                renderers += 1
                flags = wintypes.DWORD()
                if (
                    not security.IsTokenRestricted(token)
                    or not kernel.GetProcessMitigationPolicy(
                        process, 4, ctypes.byref(flags), ctypes.sizeof(flags)
                    )
                    or not flags.value & 1
                ):
                    raise OSError("WebView2 renderer sandbox mitigation is unavailable.")
        finally:
            if token:
                kernel.CloseHandle(token)
            kernel.CloseHandle(process)
    if not renderers:
        raise OSError("WebView2 did not expose a sandboxed renderer.")
    return {"all_in_owner_job": True, "all_appcontainer": True, "renderer_win32k_lockdown": True}
