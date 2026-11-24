"""Launch the installed Studio image in its browser-only role and own its Chromium process tree."""

import argparse
import ctypes
import math
import os
import subprocess
import sys
import threading
from ctypes import wintypes
from pathlib import Path

import win32api
import win32con
import win32event
import win32gui
import win32process
from zeekagent.modules.capabilities.processes.api.windows_job import WindowsJob


def studio_image(process):
    query = ctypes.WinDLL("kernel32", use_last_error=True).QueryFullProcessImageNameW
    query.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    query.restype = wintypes.BOOL
    size = wintypes.DWORD(32768)
    filename = ctypes.create_unicode_buffer(size.value)
    if not query(int(process), 0, filename, ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    return filename.value


def bind_source(owner, source, studio_pid, worker_pid):
    if (
        win32process.GetWindowThreadProcessId(owner)[1] != studio_pid
        or win32process.GetWindowThreadProcessId(source)[1] != worker_pid
        or win32gui.IsWindowVisible(source)
        or win32gui.GetWindow(source, win32con.GW_OWNER)
        or win32gui.GetWindowLong(source, win32con.GWL_STYLE) & win32con.WS_CHILD
    ):
        raise RuntimeError("Unexpected browser window ownership.")
    user = ctypes.WinDLL("user32", use_last_error=True)
    context = user.GetWindowDpiAwarenessContext
    context.argtypes, context.restype = [wintypes.HWND], ctypes.c_void_p
    equal = user.AreDpiAwarenessContextsEqual
    equal.argtypes, equal.restype = [ctypes.c_void_p, ctypes.c_void_p], wintypes.BOOL
    if not equal(context(owner), context(source)):
        raise RuntimeError("Browser window DPI awareness differs from its Studio.")
    set_owner = user.SetWindowLongPtrW
    set_owner.argtypes, set_owner.restype = (
        [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t],
        ctypes.c_ssize_t,
    )
    ctypes.set_last_error(0)
    # pywin32 exposes the same -8 index under its original GWL_HWNDPARENT name.
    if (
        not set_owner(source, win32con.GWL_HWNDPARENT, owner)
        and ctypes.get_last_error()
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    if win32gui.GetWindow(source, win32con.GW_OWNER) != owner:
        raise RuntimeError("Unable to bind the original browser window to Studio.")


def supervise(owner, profile, development_app, device_scale_factor):
    studio_pid = os.getppid()
    if win32process.GetWindowThreadProcessId(owner)[1] != studio_pid:
        raise RuntimeError("The Studio window must belong to this launcher's parent.")
    # Hold the original process handle across startup, including a parent exit or PID reuse.
    studio = win32api.OpenProcess(win32con.SYNCHRONIZE | 0x1000, False, studio_pid)
    job = WindowsJob(os.getpid())

    def stop_with_studio():
        win32event.WaitForSingleObject(studio, win32event.INFINITE)
        job.terminate()

    threading.Thread(
        target=stop_with_studio, name="studio-browser-lifetime", daemon=True
    ).start()
    command = [studio_image(studio)]
    if development_app:
        command.append(str(development_app))
    command.extend(["--zeek-browser-worker", f"--user-data-dir={profile}"])
    if device_scale_factor is not None:
        command.append(f"--force-device-scale-factor={device_scale_factor}")
    child = subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        bufsize=0,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    print("BROWSER_STAGE awaiting-window", file=sys.stderr, flush=True)
    # Studio only admits the worker after its verified hidden window has acquired the correct owner.
    header = child.stdout.readline(128)
    while header in {b"\r\n", b"\n"}:
        header = child.stdout.readline(128)
    marker, _, handle = header.rstrip().partition(b" ")
    if marker != b"ZEEK_BROWSER_WINDOW" or not handle.isdigit():
        raise RuntimeError("The browser role did not announce its original window.")
    print("BROWSER_STAGE binding-window", file=sys.stderr, flush=True)
    bind_source(owner, int(handle), studio_pid, child.pid)
    print(f"BOUND {child.pid}", flush=True)
    code = child.wait()
    # Closing this process's private job also releases any remaining Chromium children.
    os._exit(code if 0 <= code <= 255 else 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", type=int, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--development-app", type=Path)
    parser.add_argument("--device-scale-factor", type=float)
    args = parser.parse_args()
    if args.device_scale_factor is not None and not (
        math.isfinite(args.device_scale_factor) and args.device_scale_factor > 0
    ):
        parser.error("A display scale override must be a positive finite number.")
    if not args.profile.is_absolute() or (
        args.development_app and not args.development_app.is_absolute()
    ):
        parser.error("Browser runtime locations must be absolute.")
    try:
        supervise(args.owner, args.profile, args.development_app, args.device_scale_factor)
    except Exception as error:  # noqa: BLE001 - only the category and OS error code cross this boundary
        sys.stderr.write(
            f"BROWSER_FAILURE {type(error).__name__} {getattr(error, 'winerror', 0) or 0}\n"
        )
        sys.stderr.flush()
        os._exit(1)
