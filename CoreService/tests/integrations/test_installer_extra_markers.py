"""Real wheel installation handles version-shaped extras without ambient pip dependencies."""

import asyncio
import functools
import hashlib
import threading
import zipfile
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from zeekagent.domain.installations import InstallationSettings, PluginRequirements
from zeekagent.modules.capabilities.processes.internal.integrations.package_installation import (
    environment_python,
    prepare_dependency_environment,
)


@contextmanager
def wheel_index(root: Path):
    artifacts = root / "artifacts"
    artifacts.mkdir(parents=True)
    wheel = artifacts / "zeek_marker_probe-1.0-py3-none-any.whl"
    metadata = (
        "Metadata-Version: 2.1\nName: zeek-marker-probe\nVersion: 1.0\n"
        "Provides-Extra: v1\nProvides-Extra: hosting\n"
        'Requires-Dist: zeek-unselected-extra; extra == "v1"\n'
    )
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("zeek_marker_probe/__init__.py", 'VALUE = "installed"\n')
        archive.writestr("zeek_marker_probe-1.0.dist-info/METADATA", metadata)
        archive.writestr(
            "zeek_marker_probe-1.0.dist-info/WHEEL",
            "Wheel-Version: 1.0\nGenerator: zeek-test\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        )
        archive.writestr("zeek_marker_probe-1.0.dist-info/RECORD", "")
    index = root / "simple/zeek-marker-probe"
    index.mkdir(parents=True)
    (index / "index.html").write_text(
        f'<a href="/artifacts/{wheel.name}">{wheel.name}</a>', encoding="utf-8"
    )

    class Handler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(root)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield PluginRequirements.model_validate(
            {
                "index_url": f"http://127.0.0.1:{server.server_port}/simple",
                "packages": [
                    {
                        "name": "zeek-marker-probe",
                        "version": "1.0",
                        "sha256": [hashlib.sha256(wheel.read_bytes()).hexdigest()],
                    }
                ],
            }
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


async def test_real_install_accepts_version_shaped_extras_without_selecting_them(tmp_path):
    target = tmp_path / "environment"
    with wheel_index(tmp_path / "index") as requirements:
        await prepare_dependency_environment(
            target, requirements, InstallationSettings(install_timeout_seconds=60)
        )
    process = await asyncio.create_subprocess_exec(
        str(environment_python(target)),
        "-I",
        "-c",
        "import importlib.util, zeek_marker_probe; print(zeek_marker_probe.VALUE); "
        "assert importlib.util.find_spec('zeek_unselected_extra') is None",
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=15)
    assert process.returncode == 0, stderr.decode()
    assert stdout.strip() == b"installed"
