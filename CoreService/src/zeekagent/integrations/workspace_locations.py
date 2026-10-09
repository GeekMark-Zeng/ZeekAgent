"""Check directory identity and readability on the execution host without changing files."""

import asyncio
import os
import stat
from pathlib import Path

from zeekagent.domain.workspace_locations import DirectoryStatus


def inspect_directory(path: Path, identity: dict[str, int]) -> DirectoryStatus:
    try:
        current = path.stat()
        if not stat.S_ISDIR(current.st_mode):
            return "missing"
        if (current.st_dev, current.st_ino) != (identity["device"], identity["inode"]):
            return "changed"
        with os.scandir(path):
            pass
        return "available"
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    except PermissionError:
        return "inaccessible"
    except OSError:
        return "unknown"


async def directory_status(path: Path, identity: dict[str, int]) -> DirectoryStatus:
    try:
        async with asyncio.timeout(2):
            return await asyncio.to_thread(inspect_directory, path, identity)
    except TimeoutError:
        return "unknown"
