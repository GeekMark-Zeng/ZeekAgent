"""Container-local HTTP proxy; all remote bytes travel over the owned Docker control stream."""

import asyncio
import base64
import contextlib
import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

FRAME_LIMIT = 64 * 1024
CHUNK_SIZE = 32 * 1024


class ProxyPeer:
    def __init__(self, capacity: int = 10) -> None:
        self.capacity = asyncio.Semaphore(capacity)
        self.output_lock = asyncio.Lock()
        self.clients: dict[int, asyncio.StreamWriter] = {}
        self.pending: dict[int, asyncio.Future[bool]] = {}
        self.handshakes: dict[int, asyncio.Event] = {}
        self.tasks: set[asyncio.Task[Any]] = set()
        self.counter = 0

    async def send(self, value: dict[str, Any]) -> None:
        data = json.dumps(value, separators=(",", ":")).encode() + b"\n"
        if len(data) > FRAME_LIMIT:
            raise ValueError("Proxy control frame exceeded its limit.")

        def write() -> None:
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()

        async with self.output_lock:
            await asyncio.to_thread(write)

    async def receive(self) -> None:
        while data := await asyncio.to_thread(sys.stdin.buffer.readline, FRAME_LIMIT + 1):
            if len(data) > FRAME_LIMIT or not data.endswith(b"\n"):
                raise ValueError("Invalid proxy control frame.")
            value = json.loads(data)
            identifier = value["id"]
            writer = self.clients.get(identifier)
            if writer is None:
                continue
            if value["kind"] == "opened":
                future = self.pending.get(identifier)
                if future is not None and not future.done():
                    future.set_result(True)
            elif value["kind"] == "closed":
                future = self.pending.get(identifier)
                if future is not None and not future.done():
                    future.set_result(False)
                else:
                    writer.close()
            elif value["kind"] == "data":
                await self.handshakes[identifier].wait()
                data = base64.b64decode(value["data"], validate=True)
                if len(data) > CHUNK_SIZE:
                    raise ValueError("Proxy data exceeded its limit.")
                writer.write(data)
                async with asyncio.timeout(30):
                    await writer.drain()
            else:
                raise ValueError("Unknown proxy control message.")

    async def client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        self.tasks.add(task)
        identifier = 0
        try:
            if self.capacity.locked():
                writer.write(b"HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n\r\n")
                await writer.drain()
                return
            async with self.capacity:
                async with asyncio.timeout(15):
                    header = await reader.readuntil(b"\r\n\r\n")
                method, target, version = header.split(b"\r\n", 1)[0].decode("ascii").split(" ")
                if version not in {"HTTP/1.0", "HTTP/1.1"} or not method.isalpha():
                    raise ValueError("Unsupported proxy request.")
                tunnel = method == "CONNECT"
                parsed = urlsplit("//" + target if tunnel else target)
                if (
                    not parsed.hostname
                    or parsed.username is not None
                    or parsed.password is not None
                    or (not tunnel and parsed.scheme != "http")
                    or parsed.fragment
                    or (tunnel and (parsed.path or parsed.query))
                ):
                    raise ValueError("Invalid proxy destination.")
                port = parsed.port or (443 if tunnel else 80)
                self.counter += 1
                identifier = self.counter
                self.clients[identifier] = writer
                self.handshakes[identifier] = asyncio.Event()
                ready = asyncio.get_running_loop().create_future()
                self.pending[identifier] = ready
                await self.send(
                    {"kind": "open", "id": identifier, "host": parsed.hostname, "port": port}
                )
                async with asyncio.timeout(15):
                    permitted = await ready
                self.pending.pop(identifier, None)
                if not permitted:
                    writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
                    await writer.drain()
                    return
                if tunnel:
                    writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                    await writer.drain()
                else:
                    route = parsed.path or "/"
                    if parsed.query:
                        route += "?" + parsed.query
                    headers = []
                    for line in header.split(b"\r\n")[1:-2]:
                        name, separator, _ = line.partition(b":")
                        if not separator or not name or name[:1].isspace():
                            raise ValueError("Invalid proxy header.")
                        if name.lower() not in {
                            b"host",
                            b"connection",
                            b"proxy-authorization",
                            b"proxy-connection",
                        }:
                            headers.append(line)
                    request = (
                        f"{method} {route} HTTP/1.1\r\n".encode("ascii")
                        + b"\r\n".join(
                            [
                                f"Host: {parsed.netloc}".encode("ascii"),
                                b"Connection: close",
                                *headers,
                            ]
                        )
                        + b"\r\n\r\n"
                    )
                    await self.send(
                        {
                            "kind": "data",
                            "id": identifier,
                            "data": base64.b64encode(request).decode("ascii"),
                        }
                    )
                self.handshakes[identifier].set()
                while data := await reader.read(CHUNK_SIZE):
                    await self.send(
                        {
                            "kind": "data",
                            "id": identifier,
                            "data": base64.b64encode(data).decode("ascii"),
                        }
                    )
        except (
            OSError,
            ValueError,
            TimeoutError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
        ):
            pass
        finally:
            self.tasks.discard(task)
            self.pending.pop(identifier, None)
            handshake = self.handshakes.pop(identifier, None)
            if handshake is not None:
                handshake.set()
            self.clients.pop(identifier, None)
            if identifier:
                with contextlib.suppress(OSError):
                    await self.send({"kind": "close", "id": identifier})
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()

    async def run(self, ready_file: str | None) -> None:
        server = await asyncio.start_server(self.client, "127.0.0.1", 0, limit=16 * 1024)
        port = server.sockets[0].getsockname()[1]
        try:
            async with server:
                await self.send({"kind": "ready", "port": port})
                if ready_file is not None:

                    def publish() -> None:
                        target = Path(ready_file)
                        temporary = target.with_suffix(".tmp")
                        temporary.write_text(json.dumps({"port": port}), encoding="utf-8")
                        temporary.replace(target)

                    await asyncio.to_thread(publish)
                await self.receive()
        finally:
            tasks = list(self.tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


if __name__ == "__main__":
    config = json.loads(sys.argv[1])
    asyncio.run(ProxyPeer(config["max_connections"]).run(config.get("ready_file")))
