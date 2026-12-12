"""Move the static import graph out of repeated collections in an owned server process."""

import asyncio
import gc
import sys
import threading

_prepared = False


def prepare_service_process() -> None:
    """Run once in a dedicated process, before creating an event loop or reading user data.

    Never call this from create_app or a library lifespan. A process-wide freeze is
    appropriate only for a fresh server whose next action is to build its first app.
    Runtime objects still participate in normal cyclic collection, at the same thresholds.
    """
    global _prepared
    if _prepared:
        return
    _prepared = True
    if (
        sys.implementation.name != "cpython"
        or not gc.isenabled()
        or sys.gettrace() is not None
        or threading.active_count() != 1
    ):
        return
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        return
    # Release import-time cycles before retaining the static object graph.
    gc.collect()
    gc.freeze()
