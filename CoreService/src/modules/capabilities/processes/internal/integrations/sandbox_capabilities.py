"""Coalesce short-lived, host-only capability probes without caching authorization."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from weakref import WeakKeyDictionary


@dataclass
class CapabilityProbe:
    lock: asyncio.Lock | None = None
    users: int = 0
    identity: tuple[str, int, int] | None = None
    expires: float = 0
    failure: str | None = None


_loops: WeakKeyDictionary[asyncio.AbstractEventLoop, dict[tuple[str, ...], CapabilityProbe]] = (
    WeakKeyDictionary()
)


async def cached_capability(
    binary: Path,
    probe: Callable[[], Awaitable[None]],
    *,
    context: tuple[str, ...] = (),
    success_ttl: float = 10,
    failure_ttl: float = 2,
) -> None:
    probes = _loops.setdefault(asyncio.get_running_loop(), {})
    key = (str(binary), *context)
    if key not in probes and len(probes) >= 128:
        for old, entry in list(probes.items()):
            if not entry.users:
                del probes[old]
                break
    cache = probes.setdefault(key, CapabilityProbe())
    if cache.lock is None:
        cache.lock = asyncio.Lock()
    cache.users += 1
    try:
        async with cache.lock:
            stat = await asyncio.to_thread(binary.stat)
            identity = (str(binary), stat.st_mtime_ns, stat.st_size)
            if cache.identity == identity and cache.expires > time.monotonic():
                if cache.failure is not None:
                    raise OSError(cache.failure)
                return
            try:
                await probe()
            except OSError as error:
                cache.failure = str(error)
                cache.identity, cache.expires = identity, time.monotonic() + failure_ttl
                raise
            else:
                cache.failure = None
                cache.identity, cache.expires = identity, time.monotonic() + success_ttl
    finally:
        cache.users -= 1
        if not cache.users:
            # A contended asyncio lock retains its loop; release it so the weak cache
            # does not keep completed service/test event loops alive.
            cache.lock = None
