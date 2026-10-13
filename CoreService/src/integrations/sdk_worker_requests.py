"""Adapt a native Requests session to the existing owner-brokered HTTPX transport."""

import importlib
from typing import Any


def owned_requests_session(http: Any) -> Any:
    requests = importlib.import_module("requests")

    class Body:
        def __init__(self, response: Any) -> None:
            self.response = response
            self.chunks = iter(response.iter_bytes())
            self.pending = b""

        def read(self, amount: int | None = None, **kwargs: Any) -> bytes:
            if amount == 0:
                return b""
            if amount is None or amount < 0:
                value, self.pending = self.pending, b""
                return value + b"".join(self.chunks)
            while not self.pending:
                self.pending = next(self.chunks, b"")
                if not self.pending:
                    return b""
            value, self.pending = self.pending[:amount], self.pending[amount:]
            return value

        def stream(self, amount: int | None = None, **kwargs: Any) -> Any:
            # Do not wait for a full buffer: partial tool deltas must remain live.
            while data := self.read(amount or 65536):
                yield data

        def close(self) -> None:
            self.response.close()

        def release_conn(self) -> None:
            self.close()

    class Adapter(requests.adapters.BaseAdapter):  # type: ignore[misc,name-defined]
        def send(self, request: Any, **kwargs: Any) -> Any:
            body = request.body
            if body is not None and not isinstance(body, (str, bytes)):
                raise ValueError("This SDK bridge accepts only encoded request bodies.")
            response = http.send(
                http.build_request(
                    request.method, request.url, headers=request.headers, content=body
                ),
                stream=True,
            )
            result = requests.Response()
            result.status_code = response.status_code
            result.headers = requests.structures.CaseInsensitiveDict(response.headers)
            result.url = str(response.url)
            result.reason = response.reason_phrase
            result.request = request
            result.raw = Body(response)
            result.encoding = requests.utils.get_encoding_from_headers(result.headers)
            return result

        def close(self) -> None:
            pass

    session = requests.Session()
    session.trust_env = False
    session.mount("http://", Adapter())
    session.mount("https://", Adapter())
    return session
