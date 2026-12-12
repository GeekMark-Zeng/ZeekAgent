"""The standalone process optimization must never retain later service lifetimes."""

import os
import subprocess
import sys

import pytest


@pytest.mark.skipif(sys.implementation.name != "cpython", reason="CPython process lifetime")
def test_process_preparation_leaves_runtime_cycles_collectable(tmp_path):
    script = """
import asyncio, gc, sys, weakref
from pathlib import Path
initial = gc.get_freeze_count()
from zeekagent.config import AppSettings
from zeekagent.modules.service.api.app import create_app, prepare_service_process
assert gc.get_freeze_count() == initial
threshold = gc.get_threshold()
prepare_service_process()
frozen = gc.get_freeze_count()
assert frozen > initial and gc.isenabled() and gc.get_threshold() == threshold

async def one_lifetime():
    app = create_app(AppSettings(data_dir=Path(sys.argv[1])))
    async with app.router.lifespan_context(app):
        assert await app.state.connections.ready()
        handles = [weakref.ref(value) for value in (
            app, app.state.runs, app.state.dispatcher, app.state.job_dispatcher,
            app.state.credentials, app.state.connections,
        )]
        prepare_service_process()
    return handles

for _ in range(2):
    handles = asyncio.run(one_lifetime())
    prepare_service_process()
    gc.collect()
    assert not any(handle() is not None for handle in handles)
    assert gc.isenabled() and gc.get_threshold() == threshold
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "data")],
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "ZEEK_USER_HOME": str(tmp_path / "home")},
    )
    assert result.returncode == 0, result.stderr
