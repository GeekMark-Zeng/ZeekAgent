"""Short shared file boundaries for all runs using the same physical workspace."""

import asyncio
from pathlib import Path
from weakref import WeakKeyDictionary, WeakValueDictionary

from zeekagent.adapters.storage.api.file_ownership import root_key
from zeekagent.adapters.storage.api.transactions import Database

_locks: WeakKeyDictionary[Database, WeakValueDictionary[str, asyncio.Lock]] = WeakKeyDictionary()


def workspace_file_lock(database: Database, root: Path) -> asyncio.Lock:
    locks = _locks.setdefault(database, WeakValueDictionary())
    return locks.setdefault(root_key(root), asyncio.Lock())
