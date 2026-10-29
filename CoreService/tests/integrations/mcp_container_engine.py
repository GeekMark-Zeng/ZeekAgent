"""Explicit Docker test double bridging a real host MCP subprocess to framed socket traffic."""

import json
import socket
import subprocess
import sys
import threading
from types import SimpleNamespace

from tests.integrations.test_container_process import FakeEngine
from zeekagent.modules.capabilities.processes.internal.integrations.process_flags import (
    creation_flags,
)


class DuplexContainer:
    def __init__(self, options):
        self.options = options
        self.attrs = {"Config": {"Labels": options["labels"]}, "State": {"Running": False}}
        self.client_socket, self.server_socket = socket.socketpair()
        self.process = None
        self.threads = []
        self.lock = threading.Lock()
        self.removed = False

    def reload(self):
        pass

    def attach_socket(self, *, params):
        assert params["stdin"] == params["stdout"] == params["stderr"] == 1
        return self.client_socket

    def start(self):
        request = json.loads(self.options["command"][0])
        # This is deliberately a host process test double, not an isolation test.
        argv = [sys.executable, *request["argv"][1:]]
        self.process = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={**__import__("os").environ, **request["environment"]},
            creationflags=creation_flags(),
        )
        self.attrs["State"]["Running"] = True

        def output(stream, kind):
            try:
                for data in iter(stream.readline, b""):
                    with self.lock:
                        self.server_socket.sendall(
                            bytes([kind, 0, 0, 0]) + len(data).to_bytes(4, "big") + data
                        )
            except (OSError, ValueError):
                pass

        def input():
            try:
                while data := self.server_socket.recv(65536):
                    self.process.stdin.write(data)
                    self.process.stdin.flush()
            except (OSError, ValueError):
                pass

        for function, args in (
            (output, (self.process.stdout, 1)),
            (output, (self.process.stderr, 2)),
            (input, ()),
        ):
            thread = threading.Thread(target=function, args=args, daemon=True)
            self.threads.append(thread)
            thread.start()

    def exec_run(self, command, *, user):
        assert user == "0:0"
        return SimpleNamespace(exit_code=0)

    def remove(self, *, force):
        assert force
        self.removed = True
        try:
            self.server_socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.server_socket.close()
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
            self.process.wait(timeout=5)
            for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
                stream.close()
        for thread in self.threads:
            thread.join(timeout=5)
            assert not thread.is_alive()
        self.attrs["State"]["Running"] = False


class DuplexEngine(FakeEngine):
    def create(self, **options):
        super().create(**options)
        container = DuplexContainer(options)
        self.created[-1] = container
        return container
