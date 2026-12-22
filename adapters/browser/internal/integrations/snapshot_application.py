"""Serve a single scenario's mounted application without exposing a host network address."""

import asyncio
import base64
import binascii
import json
import re
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from pathlib import Path
from types import TracebackType
from typing import Self
from urllib.parse import urlsplit

from zeekagent.adapters.browser.internal.integrations.record_evidence import (
    mounted_location,
)
from zeekagent.adapters.processes.api.native_stdio import (
    NativeStdioChannel,
    NativeStdioSpec,
)
from zeekagent.domain.file_snapshots import validate_snapshot_path

MAX_BODY = 1024 * 1024
METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"})


@cache
def worker_source() -> str:
    return (
        files("zeekagent.resources")
        .joinpath("project-runners/wsgi_adapter.py")
        .read_text(encoding="utf-8")
    )


async def snapshot_application_args(path: str, mount: str) -> tuple[str, ...]:
    return ("-I", "-S", "-u", "-c", await asyncio.to_thread(worker_source), path, mount)


@dataclass(frozen=True)
class ApplicationResponse:
    status: int
    content_type: str
    body: bytes
    sequence: int
    location: str | None = None


class SnapshotApplication:
    def __init__(
        self, root: Path, data_dir: Path, path: str, mount: str, denied_paths: tuple[Path, ...]
    ):
        self.path = validate_snapshot_path(path)
        if not path.endswith(".py") or not re.fullmatch(r"(?:/[a-zA-Z0-9_-]+)+", mount):
            raise ValueError("Select a Python WSGI entry and one named URL prefix.")
        self.mount = mount
        self.root, self.data_dir, self.denied_paths = root, data_dir, denied_paths
        self.channel: NativeStdioChannel | None = None
        self.serial = asyncio.Lock()
        self.sequence = 0

    async def __aenter__(self) -> Self:
        spec = NativeStdioSpec(
            root=self.root,
            data_dir=self.data_dir,
            argv=(sys.executable, *await snapshot_application_args(self.path, self.mount)),
            denied_paths=self.denied_paths,
            directory_name="browser-service-sandboxes",
        )
        self.channel = NativeStdioChannel(spec, max_bytes=MAX_BODY * 2)
        await self.channel.open()
        return self

    async def __aexit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        if self.channel:
            await self.channel.close()

    async def request(
        self,
        method: str,
        path: str,
        content_type: str,
        body: bytes,
        *,
        port: int = 80,
        before_send: Callable[[], Awaitable[None]] | None = None,
    ) -> ApplicationResponse:
        url = urlsplit(path)
        if (
            method not in METHODS
            or len(path) > 4096
            or url.scheme
            or url.netloc
            or url.fragment
            or not (url.path == self.mount or url.path.startswith(self.mount + "/"))
            or not 1 <= port <= 65535
            or len(body) > MAX_BODY
            or len(content_type) > 256
            or not all(32 <= ord(ch) < 127 for ch in content_type)
        ):
            raise ValueError("The request is outside this browser service mount.")
        async with self.serial:
            channel = self.channel
            if channel is None or channel.closed:
                raise OSError("The snapshot application has ended.")
            if before_send:
                await before_send()
            self.sequence += 1
            envelope = dict(
                sequence=self.sequence,
                method=method,
                path=path,
                port=port,
                content_type=content_type,
                body=base64.b64encode(body).decode("ascii"),
            )
            try:
                async with asyncio.timeout(10):
                    await asyncio.to_thread(
                        channel.write, json.dumps(envelope).encode("ascii") + b"\n"
                    )
                    return await asyncio.to_thread(
                        self._response, channel, self.sequence, path, port
                    )
            except BaseException:
                # The write may have reached the application. Discard the uncertain stream.
                await channel.close()
                raise

    def _response(
        self, channel: NativeStdioChannel, sequence: int, path: str, port: int
    ) -> ApplicationResponse:
        output = bytearray()
        while not output.endswith(b"\n"):
            frame = channel.read_frame()
            if frame is None:
                raise OSError("The snapshot application ended before returning its response.")
            kind, data = frame
            if kind == 1:
                output.extend(data)
                if len(output) > MAX_BODY * 2:
                    raise OSError("The snapshot application response exceeded its boundary.")
        try:
            reply = json.loads(output)
            status, content_type = reply["status"], reply["content_type"]
            body = base64.b64decode(reply["body"], validate=True)
            if (
                reply["sequence"] != sequence
                or type(status) is not int
                or not 200 <= status <= 599
                or not isinstance(content_type, str)
                or len(content_type) > 256
                or not all(32 <= ord(ch) < 127 for ch in content_type)
                or len(body) > MAX_BODY
            ):
                raise ValueError
        except (ValueError, KeyError, TypeError, binascii.Error) as error:
            raise OSError("The snapshot application returned an invalid response.") from error
        location = reply.get("location")
        target = (
            mounted_location(location, path, port, self.mount)
            if isinstance(location, str)
            else None
        )
        return ApplicationResponse(status, content_type, body, sequence, target)
