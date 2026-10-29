"""Install a hash-locked test wheel through a real local index into a private Python environment."""

import asyncio
import base64
import hashlib
import io
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.api.test_installations import create_plan, execute, finished, write_plugin
from tests.api.test_run_execution import running_service as running_service
from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    NativeExecutor,
)
from zeekagent.modules.capabilities.processes.internal.integrations.package_installation import (
    environment_python,
)


def wheel_bytes():
    files = {
        "zeek_package_probe/__init__.py": b"raise RuntimeError('Do not import')\n",
        "zeek_package_probe-1.0.0.dist-info/METADATA": (
            b"Metadata-Version: 2.1\nName: zeek-package-probe\nVersion: 1.0.0\n\n"
        ),
        "zeek_package_probe-1.0.0.dist-info/WHEEL": (
            b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        ),
    }
    records = [
        f"{path},sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()},{len(data)}"
        for path, data in files.items()
    ]
    files["zeek_package_probe-1.0.0.dist-info/RECORD"] = (
        "\n".join(records) + "\nzeek_package_probe-1.0.0.dist-info/RECORD,,\n"
    ).encode()
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for path, data in files.items():
            archive.writestr(path, data)
    return output.getvalue()


@pytest.mark.parametrize("valid_hash", [True, False])
async def test_real_wheel_installation_is_hash_checked_and_cannot_import_core_dependencies(
    running_service, tmp_path, valid_hash
):
    app, client, _, _ = running_service
    wheel = wheel_bytes()
    digest = hashlib.sha256(wheel).hexdigest()
    downloaded = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            downloaded.append(self.path)
            if self.path.startswith("/packages/"):
                data, media = wheel, "application/octet-stream"
            elif self.path.rstrip("/") == "/simple/zeek-package-probe":
                data, media = (
                    (
                        '<a href="/packages/zeek_package_probe-1.0.0-py3-none-any.whl'
                        f'#sha256={digest}">Wheel</a>'
                    ).encode(),
                    "text/html",
                )
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", media)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        source = tmp_path / "wheel-plugin"
        write_plugin(source)
        manifest_path = source / "plugin.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["requirements"] = {
            "index_url": f"http://127.0.0.1:{server.server_port}/simple",
            "packages": [
                {
                    "name": "zeek-package-probe",
                    "version": "1.0.0",
                    "sha256": [digest if valid_hash else "0" * 64],
                }
            ],
        }
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        response = await create_plan(client, source, "plugin")
        assert response.status_code == 201, response.text
        assert any(
            (digest if valid_hash else "0" * 64) in value
            for value in response.json()["dependencies"]
        )
        assert not downloaded
        accepted = await execute(client, response.json())
        job = await finished(client, accepted.json()["job_id"])
        if not valid_hash:
            assert job["status"] == "failed", job
            assert (await client.get("/api/v1/plugins")).json()["items"] == []
            return
        assert job["status"] == "succeeded", job
        assert any(value.startswith("/packages/") for value in downloaded)
        root = app.state.settings.data_dir / "environments" / job["result"]["environment_id"]

        async def discard(name, data):
            pass

        probe = await NativeExecutor().run(
            [
                str(environment_python(root)),
                "-I",
                "-c",
                "import importlib.util,json,sys; print(json.dumps({'prefix':sys.prefix,"
                "'installed':importlib.util.find_spec('zeek_package_probe') is not None,"
                "'core':importlib.util.find_spec('fastapi') is not None}))",
            ],
            tmp_path,
            discard,
            timeout_seconds=10,
            max_output_bytes=4096,
        )
        assert probe.exit_code == 0, probe.stderr
        observed = json.loads(probe.stdout)
        assert Path(observed["prefix"]) == root
        assert observed["installed"] is True and observed["core"] is False
    finally:
        await asyncio.to_thread(server.shutdown)
        server.server_close()
        await asyncio.to_thread(thread.join, 5)
