"""Exercise actual service requests in the browser's read-only input snapshot."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="Native snapshot isolation requires Windows")
async def test_an_interrupted_wsgi_response_cannot_deliver_a_partial_success(tmp_path):
    from zeekagent.modules.capabilities.browser.api.snapshot_application import SnapshotApplication

    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "stream.py").write_text(
        "def application(env, start_response):\n"
        "    start_response('200 OK', [('Content-Type', 'text/plain')])\n"
        "    yield b'incomplete'\n"
        "    raise ValueError('The request could not finish.')\n",
        encoding="utf-8",
    )
    async with SnapshotApplication(root, tmp_path / "data", "stream.py", "/api", ()) as service:
        with pytest.raises(OSError):
            await service.request("GET", "/api/data", "", b"")


@pytest.mark.skipif(sys.platform != "win32", reason="Native snapshot isolation requires Windows")
@pytest.mark.parametrize("nested_profile", [False, True], ids=["default-profile", "nested-profile"])
async def test_snapshot_service_receives_save_and_reopen_in_one_owned_instance(
    tmp_path, nested_profile
):
    from zeekagent.modules.capabilities.browser.api.snapshot_application import SnapshotApplication

    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "ledger.py").write_text(
        "import json\n"
        "records = {}\n"
        "def application(environ, start_response):\n"
        "    assert environ['SCRIPT_NAME'] == '/api'\n"
        "    if environ['REQUEST_METHOD'] == 'POST':\n"
        "        records['7'] = json.load(environ['wsgi.input'])\n"
        "        start_response('201 Created', [('Content-Type', 'application/json')])\n"
        '        return [b\'{"record_id":"7"}\']\n'
        "    start_response('200 OK', [('Content-Type', 'application/json')])\n"
        "    return [json.dumps(records.get(environ['PATH_INFO'].split('/')[-1])).encode()]\n",
        encoding="utf-8",
    )
    data = tmp_path / "data"
    if nested_profile:
        while len(str(data)) < 165:
            data /= "workspace-profile"
    async with SnapshotApplication(root, data, "ledger.py", "/api", ()) as service:
        saved = await service.request(
            "POST", "/api/records", "application/json", b'{"name":"dock"}'
        )
        assert saved.status == 201 and saved.content_type == "application/json"
        record_id = json.loads(saved.body)["record_id"]
        reopened = await service.request("GET", f"/api/records/{record_id}", "", b"")
        assert reopened.status == 200 and json.loads(reopened.body) == {"name": "dock"}
        with pytest.raises(ValueError):
            await service.request("GET", "/unrelated/7", "", b"")
    assert sorted(p.name for p in root.iterdir()) == ["ledger.py"]


@pytest.mark.skipif(sys.platform != "win32", reason="Native snapshot isolation requires Windows")
@pytest.mark.parametrize(
    "external_profile", [True, False], ids=["separate-profile", "no-private-root"]
)
async def test_snapshot_service_keeps_its_temporary_profile_outside_the_source(
    tmp_path, monkeypatch, external_profile
):
    from zeekagent.modules.capabilities.browser.api.snapshot_application import SnapshotApplication

    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "app.py").write_text(
        "import json, os\ndef application(env, start):\n"
        "    start('200 OK', [('Content-Type', 'application/json')])\n"
        "    paths = [os.environ['ZEEK_VALIDATION_SCRATCH'], os.environ['TEMP']]\n"
        "    return [json.dumps(paths).encode()]\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(root))
    profile = (tmp_path if external_profile else root) / "data"
    service = SnapshotApplication(root, profile, "app.py", "/api", ())
    if external_profile:
        async with service:
            response = await service.request("GET", "/api/temp", "", b"")
            assert response.status == 200
            scratch, system_temp = map(Path, json.loads(response.body))
            assert profile in scratch.parents and system_temp.is_relative_to(scratch)
            assert await asyncio.to_thread(scratch.is_dir)
        assert not await asyncio.to_thread(scratch.exists)
    else:
        with pytest.raises(ValueError, match="private stdio directory overlaps"):
            async with service:
                pytest.fail("A private writable directory was unavailable")
    assert [path.name for path in root.iterdir()] == ["app.py"]


@pytest.mark.skipif(sys.platform != "win32", reason="Native snapshot isolation requires Windows")
async def test_queued_request_rechecks_permission_and_a_lost_receipt_cannot_repeat_a_write(
    tmp_path,
):
    from zeekagent.modules.capabilities.browser.api.snapshot_application import (
        MountedApplication,
        SnapshotApplication,
    )

    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "counter.py").write_text(
        "count = 0\ndef application(env, start_response):\n"
        "    global count\n    if env['REQUEST_METHOD'] == 'POST': count += 1\n"
        "    start_response('200 OK', [('Content-Type', 'text/plain')])\n"
        "    return [str(count).encode()]\n",
        encoding="utf-8",
    )
    entered, resume = asyncio.Event(), asyncio.Event()
    checks = 0
    revoked = False

    async def permit():
        nonlocal checks
        checks += 1
        if checks == 2:
            entered.set()
            await resume.wait()
        if revoked:
            raise PermissionError("Withdrawn")

    mount = MountedApplication(
        SnapshotApplication(root, tmp_path / "data", "counter.py", "/api", ()), {}, permit
    )
    await mount.open()
    mount.step = 1
    identity = str(uuid4())
    try:
        first = asyncio.create_task(mount.exchange(identity, "POST", "/api/count", "", b"", 80))
        await asyncio.wait_for(entered.wait(), 3)
        second = asyncio.create_task(
            mount.exchange(str(uuid4()), "POST", "/api/count", "", b"", 80)
        )
        revoked = True
        resume.set()
        results = await asyncio.gather(first, second, return_exceptions=True)
        assert all(isinstance(result, PermissionError) for result in results)
        revoked = False
        with pytest.raises(ValueError, match="already been used"):
            await mount.exchange(identity, "POST", "/api/count", "", b"", 80)
        current = await mount.exchange(str(uuid4()), "GET", "/api/count", "", b"", 80)
        assert current.body == b"0"
        committed = str(uuid4())
        await mount.exchange(committed, "POST", "/api/count", "", b"", 80)
        with pytest.raises(ValueError, match="already been used"):
            await mount.exchange(committed, "POST", "/api/count", "", b"", 80)
        assert (await mount.exchange(str(uuid4()), "GET", "/api/count", "", b"", 80)).body == b"1"
    finally:
        resume.set()
        await mount.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Native snapshot isolation requires Windows")
@pytest.mark.parametrize(
    ("method", "read_path", "item", "location", "created", "expected"),
    [
        ("POST", "/api/records/7", {"name": "different record"}, "", {"record_id": "7"}, "failed"),
        (
            "POST",
            "/api/records/8",
            {"id": "8", "name": "original record"},
            "",
            {"id": "7"},
            "failed",
        ),
        (
            "POST",
            "/api/records/7",
            {"id": "8", "name": "original record"},
            "",
            {"id": "7"},
            "failed",
        ),
        (
            "POST",
            "/api/records/7",
            {"id": "7", "name": "original record"},
            "",
            {"id": "7"},
            "passed",
        ),
        (
            "POST",
            "/api/archive/by-key?key=7",
            {"name": "original record"},
            "/api/archive/by-key?key=7",
            {},
            "passed",
        ),
        ("POST", "/api/records/7", {"name": "original record"}, "/outside/7", {}, "failed"),
        ("PUT", "/api/records/7", {"id": "8", "name": "original record"}, "", {}, "failed"),
        ("PATCH", "/api/records/7", {"id": "7", "name": "original record"}, "", {}, "passed"),
        (
            "PATCH",
            "/api/records/7",
            {"id": "8", "name": "original record"},
            "",
            {"id": "8"},
            "failed",
        ),
    ],
)
async def test_a_joint_receipt_requires_the_saved_record_and_its_visible_value(
    tmp_path,
    method,
    read_path,
    item,
    location,
    created,
    expected,
):
    from zeekagent.domain.browser_tools import BrowserScenario
    from zeekagent.modules.capabilities.browser.api.snapshot_application import (
        MountedApplication,
        SnapshotApplication,
    )

    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "ledger.py").write_text(
        "def application(env, start_response):\n"
        "    if env['REQUEST_METHOD'] != 'GET':\n"
        f"        headers = [('Content-Type', 'application/json'), ('Location', {location!r})]\n"
        "        start_response('201 Created', headers)\n"
        f"        return [{json.dumps(created).encode()!r}]\n"
        "    start_response('200 OK', [('Content-Type', 'application/json')])\n"
        f"    return [{json.dumps(item).encode()!r}]\n",
        encoding="utf-8",
    )

    async def permit():
        return None

    scenario = BrowserScenario.model_validate(
        {
            "entry_path": "page.html",
            "input_paths": ["."],
            "entry_mode": "http",
            "service": {"handoff_id": "adopted", "entry_path": "ledger.py"},
            "calls": [
                {"tool": "browser_click", "arguments": {"target": "#save"}},
                {"tool": "browser_reload", "arguments": {}},
                {
                    "tool": "browser_verify_text_visible",
                    "arguments": {"text": "original record"},
                    "requirement": "Reopen the saved record.",
                },
            ],
        }
    )
    mount = MountedApplication(
        SnapshotApplication(root, tmp_path / "data", "ledger.py", "/api", ()), {}, permit
    )
    await mount.open(scenario)
    try:
        mount.entry_digest = "sha256:" + "a" * 64
        mount.step = 1
        response = await mount.exchange(
            str(uuid4()),
            method,
            "/api/records" if method == "POST" else "/api/records/7",
            "application/json",
            b'{"id":"7","name":"original record"}',
            80,
        )
        assert response.location == (location if location.startswith("/api/") else None)
        mount.step = 2
        await mount.exchange(str(uuid4()), "GET", read_path, "", b"", 80)
        if expected == "passed":
            await mount.exchange(str(uuid4()), "GET", "/api/poll", "", b"", 80)
        mount.observe_step(scenario, 3, "success")
        check = mount.receipt()["checks"][0]
        assert check["status"] == expected and check["read"]["sequence"] == 2
    finally:
        await mount.close()
