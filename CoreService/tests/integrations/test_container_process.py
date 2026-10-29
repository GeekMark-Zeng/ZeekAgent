"""Validate the actual Docker SDK request contract and lifecycle using an explicit fake engine."""

import asyncio
import io
import json
import tarfile
import threading
from types import SimpleNamespace

import pytest

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.modules.capabilities.processes.internal.integrations.container_engine import (
    container_options,
)
from zeekagent.modules.capabilities.processes.internal.integrations.container_process import (
    ContainerExecutor,
)


class FakeContainer:
    def __init__(self, options, chunks, block):
        self.options, self.chunks, self.block = options, chunks, block
        self.attrs = {
            "Config": {"Labels": options["labels"]},
            "State": {"Running": False, "ExitCode": 0},
        }
        self.stopped = threading.Event()
        self.stream_closed = False
        self.removed = False
        self.started = False

    def reload(self):
        pass

    def attach(self, **kwargs):
        assert kwargs == {"stream": True, "demux": True, "logs": True}
        container = self

        class Stream:
            def __iter__(self):
                yield from container.chunks
                if container.block:
                    container.stopped.wait(5)
                container.attrs["State"]["Running"] = False

            def close(self):
                container.stream_closed = True
                container.stopped.set()

        return Stream()

    def start(self):
        self.started = True
        self.attrs["State"]["Running"] = True

    def kill(self):
        self.attrs["State"].update(Running=False, ExitCode=137)
        self.stopped.set()

    def remove(self, *, force):
        assert force
        self.removed = True
        self.stopped.set()

    def exec_run(self, command, *, user):
        assert user == "0:0"
        assert command[-1] == "import os; os.utime('/run/zeek/heartbeat', None)"
        return SimpleNamespace(exit_code=0)

    def get_archive(self, path, *, chunk_size):
        assert path == "/run/zeek/result.json" and chunk_size == 4096
        raw = b'{"exit_code":0,"reason":"completed"}'
        result = io.BytesIO()
        with tarfile.open(fileobj=result, mode="w") as archive:
            member = tarfile.TarInfo("result.json")
            member.size = len(raw)
            archive.addfile(member, io.BytesIO(raw))
        return iter([result.getvalue()]), {"size": len(raw)}


class FakeEngine:
    def __init__(self, chunks=((b"out", None), (None, b"err")), block=False):
        self.chunks, self.block = chunks, block
        self.containers = self
        self.created = []
        self.closed = False

    def create(self, **kwargs):
        import docker
        import requests

        class Adapter(requests.adapters.BaseAdapter):
            def send(self, request, **options):
                response = requests.Response()
                response.status_code = 201 if request.method == "POST" else 200
                response.request = request
                if request.method == "POST":
                    payload = json.loads(request.body)
                    assert payload["HostConfig"]["NetworkMode"] == "none"
                    assert payload["HostConfig"]["ReadonlyRootfs"] is True
                    body = {"Id": "container-test", "Warnings": []}
                else:
                    body = {"Id": "container-test", "Config": {"Labels": kwargs["labels"]}}
                response._content = json.dumps(body).encode()
                return response

            def close(self):
                pass

        # The real public create API validates and serializes the complete SDK request.
        client = docker.DockerClient(base_url="http://127.0.0.1:2375", version="1.45")
        try:
            client.api.mount("http://", Adapter())
            assert client.containers.create(**kwargs).id == "container-test"
        finally:
            client.close()
        result = FakeContainer(kwargs, self.chunks, self.block)
        self.created.append(result)
        return result

    def close(self):
        self.closed = True


def executor(tmp_path, engine):
    settings = SandboxSettings(enabled=True, image="sha256:" + "a" * 64)
    return ContainerExecutor(
        settings,
        tmp_path,
        tmp_path / "data",
        "operation-one",
        "zeek-test",
        connect=lambda _: engine,
    )


async def test_container_wire_is_local_bounded_and_only_mounts_the_working_copy(tmp_path):
    engine = FakeEngine()
    collected = []

    async def output(name, data):
        collected.append((name, data))

    result = await executor(tmp_path, engine).run(
        ["/bin/sh", "-c", "echo out"], tmp_path, output, timeout_seconds=2, max_output_bytes=1024
    )
    assert (result.stdout, result.stderr, result.exit_code, result.reason) == (
        b"out",
        b"err",
        0,
        "completed",
    )
    container = engine.created[0]
    assert collected == [("stdout", b"out"), ("stderr", b"err")]
    options = container.options
    assert options["network_mode"] == "none" and options["read_only"] is True
    assert options["volumes"] == {str(tmp_path): {"bind": "/workspace", "mode": "rw"}}
    assert options["cap_drop"] == ["ALL"] and set(options["cap_add"]) == {
        "SETUID",
        "SETGID",
        "KILL",
    }
    assert options["security_opt"] == ["no-new-privileges:true"]
    assert not options["privileged"] and not options["stdin_open"]
    assert options["restart_policy"] == {"Name": "no"}
    request = json.loads(options["command"][0])
    assert request["uid"] > 0 and request["gid"] > 0
    assert request["cwd"] == "/workspace"
    assert "environment" not in options
    assert container.stream_closed and container.removed and engine.closed


@pytest.mark.parametrize("stop_kind", ["cancel", "timeout", "output"])
async def test_container_stop_bounds_output_and_removes_owned_container(tmp_path, stop_kind):
    engine = FakeEngine(chunks=((b"123456", None),), block=True)
    stop = asyncio.Event()

    async def output(name, data):
        if stop_kind == "cancel":
            stop.set()

    result = await executor(tmp_path, engine).run(
        ["/bin/sh", "-c", "sleep 30"],
        tmp_path,
        output,
        timeout_seconds=0.2 if stop_kind == "timeout" else 2,
        max_output_bytes=3 if stop_kind == "output" else 100,
        stop=stop,
    )
    assert (
        result.reason == {"cancel": "cancelled", "timeout": "timeout", "output": "error"}[stop_kind]
    )
    assert result.stdout == (b"123" if stop_kind == "output" else b"123456")
    assert engine.created[0].removed and engine.created[0].stream_closed and engine.closed


async def test_task_cancellation_closes_the_stream_and_joins_its_reader(tmp_path):
    engine = FakeEngine(block=True)
    ready = asyncio.Event()

    async def output(name, data):
        ready.set()

    task = asyncio.create_task(
        executor(tmp_path, engine).run(
            ["/bin/sh"], tmp_path, output, timeout_seconds=5, max_output_bytes=1024
        )
    )
    await asyncio.wait_for(ready.wait(), 3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 3)
    assert engine.created[0].removed and engine.created[0].stream_closed and engine.closed


def test_disabled_sandbox_and_outside_cwd_are_rejected_before_container_creation(tmp_path):
    with pytest.raises(ServiceError):
        container_options(SandboxSettings(), tmp_path, tmp_path, ["sh"], "id", "owner", "op", 2)
    with pytest.raises(ValueError):
        container_options(
            SandboxSettings(enabled=True, image="sha256:" + "a" * 64),
            tmp_path,
            tmp_path.parent,
            ["sh"],
            "id",
            "owner",
            "op",
            2,
        )


@pytest.mark.parametrize(
    "endpoint", ["tcp://127.0.0.1:2375", "ssh://server", "https://engine.example"]
)
def test_remote_or_ambient_engine_targets_are_not_accepted(endpoint):
    with pytest.raises(ValueError):
        SandboxSettings(endpoint=endpoint)


async def test_already_stopped_request_does_not_create_a_container(tmp_path):
    engine = FakeEngine()
    stop = asyncio.Event()
    stop.set()

    async def output(name, data):
        raise AssertionError("No output is expected before creation.")

    result = await executor(tmp_path, engine).run(
        ["sh"], tmp_path, output, timeout_seconds=2, max_output_bytes=1024, stop=stop
    )
    assert result.reason == "cancelled"
    assert engine.created == [] and engine.closed
