"""Run a user project's WSGI entry inside the isolated snapshot. Its only transport is stdio."""

import base64
import io
import json
import runpy
import sys
from contextlib import redirect_stdout
from email.parser import BytesHeaderParser
from pathlib import Path
from urllib.parse import unquote_to_bytes, urlsplit
from wsgiref.handlers import BaseCGIHandler


class ResponseBuffer(io.BytesIO):
    def write(self, data: bytes, /) -> int:  # type: ignore[override]
        if self.tell() + len(data) > 1024 * 1024 + 8192:
            raise ValueError("The application response exceeds the snapshot transport boundary.")
        return super().write(data)


class SnapshotHandler(BaseCGIHandler):
    os_environ: dict[str, str] = {}
    headers_sent: bool
    incomplete = False

    def handle_error(self) -> None:
        # WSGI cannot send a replacement status once part of the body was written.
        self.incomplete = self.headers_sent
        super().handle_error()


def main() -> None:
    entry, mount = Path(sys.argv[1]), sys.argv[2]
    sys.path[:0] = [str(entry.resolve().parent), str(Path.cwd())]
    reader, writer = sys.stdin.buffer, sys.stdout.buffer
    with redirect_stdout(sys.stderr):
        application = None
        for raw in reader:
            request = json.loads(raw)
            if application is None:
                application = runpy.run_path(str(entry), run_name="__zeek_wsgi__")["application"]
            address = urlsplit(request["path"])
            body = base64.b64decode(request["body"], validate=True)
            environment = {
                "REQUEST_METHOD": request["method"],
                "SCRIPT_NAME": mount,
                "PATH_INFO": unquote_to_bytes(address.path[len(mount) :]).decode("latin1"),
                "QUERY_STRING": address.query,
                "CONTENT_TYPE": request["content_type"],
                "CONTENT_LENGTH": str(len(body)),
                "SERVER_NAME": "127.0.0.1",
                "SERVER_PORT": str(request["port"]),
                "SERVER_PROTOCOL": "HTTP/1.1",
            }
            with ResponseBuffer() as output:
                handler = SnapshotHandler(
                    io.BytesIO(body),
                    output,
                    sys.stderr,
                    environment,
                    multithread=False,
                    multiprocess=False,
                )
                handler.run(application)
                if handler.incomplete:
                    raise ValueError("The snapshot application interrupted a response in progress.")
                headers, separator, payload = output.getvalue().partition(b"\r\n\r\n")
            if not separator or len(headers) > 8192:
                raise ValueError("Invalid WSGI response.")
            fields = BytesHeaderParser().parsebytes(headers)
            response = {
                "sequence": request["sequence"],
                "status": int(str(fields["Status"]).split()[0]),
                "content_type": str(fields.get("Content-Type", "application/octet-stream")),
                "location": str(fields.get("Location", "")),
                "body": base64.b64encode(payload).decode("ascii"),
            }
            writer.write(json.dumps(response).encode("ascii") + b"\n")
            writer.flush()


if __name__ == "__main__":
    main()
