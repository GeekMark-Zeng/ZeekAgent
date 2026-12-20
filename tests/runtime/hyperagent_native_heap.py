"""Read Win32 heap counters in the opt-in native endurance process."""

import ctypes
import os
import sys
from ctypes import wintypes


class HeapSummary(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("allocated", ctypes.c_size_t),
        ("committed", ctypes.c_size_t),
        ("reserved", ctypes.c_size_t),
        ("max_reserve", ctypes.c_size_t),
    ]


class HeapOptimizeResourcesInformation(ctypes.Structure):
    _fields_ = [("version", wintypes.DWORD), ("flags", wintypes.DWORD)]


class ProcessMemoryCountersEx(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("page_fault_count", wintypes.DWORD),
        ("peak_working_set", ctypes.c_size_t),
        ("working_set", ctypes.c_size_t),
        ("quota_peak_paged_pool", ctypes.c_size_t),
        ("quota_paged_pool", ctypes.c_size_t),
        ("quota_peak_nonpaged_pool", ctypes.c_size_t),
        ("quota_nonpaged_pool", ctypes.c_size_t),
        ("pagefile_usage", ctypes.c_size_t),
        ("peak_pagefile_usage", ctypes.c_size_t),
        ("private_usage", ctypes.c_size_t),
    ]


class NativeHeapProbe:
    def __init__(self):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetProcessHeap.restype = wintypes.HANDLE
        kernel.GetProcessHeaps.argtypes = (wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
        kernel.GetProcessHeaps.restype = wintypes.DWORD
        kernel.HeapSummary.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(HeapSummary))
        kernel.HeapSummary.restype = wintypes.BOOL
        kernel.HeapSetInformation.argtypes = (
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_size_t,
        )
        kernel.HeapSetInformation.restype = wintypes.BOOL
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.K32GetProcessMemoryInfo.argtypes = (
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCountersEx),
            wintypes.DWORD,
        )
        kernel.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        self.kernel = kernel
        # Query the SQLite library already loaded in this process. Never load another
        # copy just to measure it. Static builds may not expose a DLL handle.
        kernel.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
        kernel.GetModuleHandleW.restype = wintypes.HMODULE
        module = kernel.GetModuleHandleW("sqlite3.dll")
        self.sqlite_memory = None
        if module:
            self.sqlite_memory = getattr(
                ctypes.CDLL("sqlite3.dll", handle=module), "sqlite3_memory_used", None
            )
            if self.sqlite_memory is not None:
                self.sqlite_memory.argtypes = ()
                self.sqlite_memory.restype = ctypes.c_int64

    def sample(self):
        for _ in range(3):
            capacity = self.kernel.GetProcessHeaps(0, None)
            if not capacity:
                raise ctypes.WinError(ctypes.get_last_error())
            handles = (wintypes.HANDLE * capacity)()
            count = self.kernel.GetProcessHeaps(capacity, handles)
            if 0 < count <= capacity:
                break
        else:
            raise RuntimeError("The process heap set did not stabilize for measurement.")

        default_heap = self.kernel.GetProcessHeap()
        allocated = committed = default_allocated = default_committed = 0
        for handle in handles[:count]:
            summary = HeapSummary(size=ctypes.sizeof(HeapSummary))
            if not self.kernel.HeapSummary(handle, 0, ctypes.byref(summary)):
                raise ctypes.WinError(ctypes.get_last_error())
            allocated += summary.allocated
            committed += summary.committed
            if handle == default_heap:
                default_allocated = summary.allocated
                default_committed = summary.committed
        process = ProcessMemoryCountersEx(size=ctypes.sizeof(ProcessMemoryCountersEx))
        if not self.kernel.K32GetProcessMemoryInfo(
            self.kernel.GetCurrentProcess(), ctypes.byref(process), process.size
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return {
            "Id": os.getpid(),
            "HeapCount": count,
            "AllocatedBytes": allocated,
            "CommittedBytes": committed,
            "DefaultAllocatedBytes": default_allocated,
            "DefaultCommittedBytes": default_committed,
            "PrivateUsage": process.private_usage,
            "PythonAllocatedBlocks": sys.getallocatedblocks(),
            "SQLiteBytes": self.sqlite_memory() if self.sqlite_memory is not None else None,
        }

    def release_unused_pages(self) -> None:
        heap_optimize_resources = 3
        options = HeapOptimizeResourcesInformation(version=1, flags=0)
        if not self.kernel.HeapSetInformation(
            None, heap_optimize_resources, ctypes.byref(options), ctypes.sizeof(options)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
