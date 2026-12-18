"""Sparse test files that stay sparse on every platform.

``handle.truncate(size)`` past the end of a file makes a hole on APFS and ext4, so a "2 GB" test video costs
nothing there. NTFS is different: an extended file is zero-filled and fully allocated unless it is marked sparse
first. On the Windows VM, the media-limit tests wrote real 2-3 GB files, about 10 GB per run, and pytest keeps
the last three runs' tmp dirs (about 30 GB). That filled the disk on 2026-12-18.
"""

from __future__ import annotations

import os
from typing import BinaryIO

FSCTL_SET_SPARSE = 0x000900C4


def _mark_sparse(handle: BinaryIO) -> None:
    """Set the NTFS sparse attribute on an open file. Raises OSError if the volume refuses it."""
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.DeviceIoControl.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.LPVOID,
    ]
    kernel32.DeviceIoControl.restype = wintypes.BOOL
    returned = wintypes.DWORD(0)
    os_handle = msvcrt.get_osfhandle(handle.fileno())
    if not kernel32.DeviceIoControl(os_handle, FSCTL_SET_SPARSE, None, 0, None, 0, ctypes.byref(returned), None):
        raise ctypes.WinError(ctypes.get_last_error())


def extend_sparse(handle: BinaryIO, size: int) -> None:
    """Extend an open binary file to ``size`` bytes as a hole, without allocating the new bytes."""
    handle.flush()
    if os.name == "nt":
        _mark_sparse(handle)
    handle.truncate(size)


def allocated_bytes(path: str | os.PathLike[str]) -> int:
    """Bytes the file really occupies on disk (not its logical size)."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCompressedFileSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetCompressedFileSizeW.restype = wintypes.DWORD
        high = wintypes.DWORD(0)
        low = kernel32.GetCompressedFileSizeW(str(path), ctypes.byref(high))
        if low == 0xFFFFFFFF and ctypes.get_last_error():
            raise ctypes.WinError(ctypes.get_last_error())
        return (high.value << 32) + low
    return os.stat(path).st_blocks * 512
