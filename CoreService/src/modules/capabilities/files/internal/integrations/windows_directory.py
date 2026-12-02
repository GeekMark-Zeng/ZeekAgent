"""Create one Windows directory relative to a verified open parent handle."""

import ctypes
import msvcrt
import os
import stat
from ctypes import wintypes as w
from pathlib import Path
from typing import cast

from zeekagent.domain.hyper_workspace_registration import directory_error, observe_directory


class UnicodeString(ctypes.Structure):
    _fields_ = [("length", w.USHORT), ("maximum_length", w.USHORT), ("buffer", w.LPWSTR)]


class ObjectAttributes(ctypes.Structure):
    _fields_ = [
        ("length", w.ULONG),
        ("root", w.HANDLE),
        ("name", ctypes.POINTER(UnicodeString)),
        ("attributes", w.ULONG),
        ("security", w.LPVOID),
        ("quality", w.LPVOID),
    ]


class IoStatus(ctypes.Structure):
    _fields_ = [("status_or_pointer", w.LPVOID), ("information", ctypes.c_size_t)]


kernel = ctypes.WinDLL("kernel32", use_last_error=True)
native = ctypes.WinDLL("ntdll")
open_handle = kernel.CreateFileW
open_handle.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
open_handle.restype = w.HANDLE
kernel.CloseHandle.argtypes = [w.HANDLE]
kernel.CloseHandle.restype = w.BOOL
open_child = native.NtCreateFile
open_child.argtypes = [
    ctypes.POINTER(w.HANDLE),
    w.DWORD,
    ctypes.POINTER(ObjectAttributes),
    ctypes.POINTER(IoStatus),
    w.LPVOID,
    w.ULONG,
    w.ULONG,
    w.ULONG,
    w.ULONG,
    w.LPVOID,
    w.ULONG,
]
open_child.restype = w.LONG
native.RtlNtStatusToDosError.argtypes = [w.LONG]
native.RtlNtStatusToDosError.restype = w.ULONG

FILE_READ_ATTRIBUTES = 0x80
FILE_TRAVERSE = 0x20
FILE_ADD_SUBDIRECTORY = 0x04
SHARE_READ_WRITE = 0x03
OPEN_EXISTING = 3
BACKUP_SEMANTICS = 0x02000000
OPEN_REPARSE_POINT = 0x00200000
DIRECTORY_FILE = 0x01
FILE_OPEN_IF = 3
FILE_CREATED = 2


def descriptor(handle: int) -> int:
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDONLY)
    except OSError:
        kernel.CloseHandle(handle)
        raise


def create_child(
    parent: Path, leaf: str, expected: tuple[int, int]
) -> tuple[bool, tuple[int, int]]:
    flags = FILE_READ_ATTRIBUTES | FILE_TRAVERSE | FILE_ADD_SUBDIRECTORY
    name = str(parent)
    if not name.startswith("\\\\?\\"):
        name = "\\\\?\\UNC\\" + name[2:] if name.startswith("\\\\") else "\\\\?\\" + name
    parent_handle = open_handle(
        name,
        flags,
        SHARE_READ_WRITE,
        None,
        OPEN_EXISTING,
        BACKUP_SEMANTICS | OPEN_REPARSE_POINT,
        None,
    )
    if parent_handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    parent_fd = descriptor(parent_handle)
    try:
        current = os.fstat(parent_fd)
        if (current.st_dev, current.st_ino) != expected or not stat.S_ISDIR(current.st_mode):
            raise directory_error(
                "directory_changed", "The workspace parent directory changed.", 409
            )
        buffer = ctypes.create_unicode_buffer(leaf)
        length = len(leaf.encode("utf-16-le"))
        relative = UnicodeString(length, length, ctypes.cast(buffer, w.LPWSTR))
        attributes = ObjectAttributes(
            ctypes.sizeof(ObjectAttributes), parent_handle, ctypes.pointer(relative), 0, None, None
        )
        handle, status = w.HANDLE(), IoStatus()
        result = open_child(
            ctypes.byref(handle),
            FILE_READ_ATTRIBUTES,
            ctypes.byref(attributes),
            ctypes.byref(status),
            None,
            0,
            SHARE_READ_WRITE,
            FILE_OPEN_IF,
            DIRECTORY_FILE | OPEN_REPARSE_POINT,
            None,
            0,
        )
        if result < 0:
            raise ctypes.WinError(native.RtlNtStatusToDosError(result))
        created = status.information == FILE_CREATED
        with observe_directory(created):
            # NtCreateFile supplied an open handle when it returned success.
            child_fd = descriptor(cast(int, handle.value))
            try:
                child = os.fstat(child_fd)
                if (
                    not stat.S_ISDIR(child.st_mode)
                    or child.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    raise directory_error(
                        "directory_changed", "A different entry occupies the workspace path.", 409
                    )
                return created, (child.st_dev, child.st_ino)
            finally:
                os.close(child_fd)
    finally:
        os.close(parent_fd)
