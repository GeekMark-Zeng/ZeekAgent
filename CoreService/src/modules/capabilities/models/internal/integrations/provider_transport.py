"""Bounded, content-free evidence at the owner-controlled SDK HTTP boundary."""

import json
import re
import zlib
from typing import Any

import httpx2

_LIMIT = 2 * 1024 * 1024
_IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,160}\Z")
_NUMBERS = frozenset(
    {
        "request_count",
        "request_max_tokens",
        "request_max_completion_tokens",
        "request_max_output_tokens",
        "http_status",
        "response_max_output_tokens",
        "reported_input_tokens",
        "reported_output_tokens",
        "reported_reasoning_tokens",
    }
)
_ENUMS = {
    "response_status": {"queued", "in_progress", "completed", "incomplete", "failed", "cancelled"},
    "incomplete_reason": {"max_output_tokens", "content_filter"},
    "observation_limit": {"frame_size", "request_size", "encoding", "malformed_stream"},
}


def safe_transport_evidence(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, Any] = {}
    for key, item in value.items():
        if key in _NUMBERS and type(item) is int and 0 <= item <= 2**63 - 1:
            result[key] = item
        elif key in {"request_id", "response_id"} and isinstance(item, str):
            if _IDENTIFIER.fullmatch(item):
                result[key] = item
        elif key in _ENUMS and isinstance(item, str) and item in _ENUMS[key]:
            result[key] = item
    return result


class ProviderTransportObservation:
    """Observe only this invocation; never modify, retry or retain provider payloads."""

    def __init__(self) -> None:
        self.details: dict[str, Any] = {}
        self._pending = b""
        self._event: list[bytes] = []
        self._size = 0
        self._enabled = False
        self._inflate: Any = None

    def request(self, request: httpx2.Request) -> None:
        self.details = {"request_count": self.details.get("request_count", 0) + 1}
        if len(request.content) > 16 * 1024 * 1024:
            self.details["observation_limit"] = "request_size"
            return
        try:
            payload = json.loads(request.content)
        except (ValueError, UnicodeError, RecursionError):
            return
        if isinstance(payload, dict):
            self.details.update(
                safe_transport_evidence(
                    {
                        f"request_{key}": payload.get(key)
                        for key in ("max_tokens", "max_completion_tokens", "max_output_tokens")
                    }
                )
            )

    def response(self, response: httpx2.Response, *, responses_api: bool) -> None:
        self.details.update(
            safe_transport_evidence(
                {
                    "http_status": response.status_code,
                    "request_id": response.headers.get("x-request-id"),
                }
            )
        )
        self._pending = b""
        self._event = []
        self._size = 0
        self._inflate = None
        self._enabled = responses_api and "text/event-stream" in response.headers.get(
            "content-type", ""
        )
        encoding = (
            "identity"
            if response.is_stream_consumed
            else response.headers.get("content-encoding", "identity").lower()
        )
        if encoding in {"gzip", "deflate"}:
            self._inflate = zlib.decompressobj(31 if encoding == "gzip" else 15)
        elif encoding != "identity":
            self.details["observation_limit"] = "encoding"
            self._enabled = False

    def body(self, data: bytes) -> None:
        if not self._enabled:
            return
        try:
            if self._inflate is None:
                self._feed(data)
            else:
                remaining = data
                while remaining and self._enabled:
                    self._feed(self._inflate.decompress(remaining, _LIMIT))
                    remaining = self._inflate.unconsumed_tail if self._enabled else b""
        except (ValueError, UnicodeError, RecursionError, zlib.error):
            self.details["observation_limit"] = "malformed_stream"
            self._disable()

    def _disable(self) -> None:
        self._enabled = False
        self._pending = b""
        self._event = []
        self._inflate = None

    def _feed(self, data: bytes) -> None:
        for offset in range(0, len(data), 65536):
            self._pending += data[offset : offset + 65536]
            while b"\n" in self._pending:
                line, self._pending = self._pending.split(b"\n", 1)
                line = line.rstrip(b"\r")
                if not line:
                    if self._event:
                        self._observe_event(b"\n".join(self._event))
                    self._event = []
                    self._size = 0
                elif line.startswith(b"data:"):
                    self._event.append(line[5:].lstrip(b" "))
                    self._size += len(line)
                if self._size + len(self._pending) > _LIMIT:
                    self.details["observation_limit"] = "frame_size"
                    self._disable()
                    return
            if self._size + len(self._pending) > _LIMIT:
                self.details["observation_limit"] = "frame_size"
                self._disable()
                return

    def _observe_event(self, data: bytes) -> None:
        if data == b"[DONE]":
            return
        value = json.loads(data)
        kind = value.get("type") if isinstance(value, dict) else None
        if not isinstance(kind, str) or kind not in {
            "response.created",
            "response.completed",
            "response.incomplete",
            "response.failed",
        }:
            return
        response = value.get("response")
        if not isinstance(response, dict):
            return
        fields = {
            "response_id": response.get("id"),
            "response_max_output_tokens": response.get("max_output_tokens"),
            "response_status": response.get("status"),
        }
        incomplete = response.get("incomplete_details")
        if isinstance(incomplete, dict):
            fields["incomplete_reason"] = incomplete.get("reason")
        usage = response.get("usage")
        if isinstance(usage, dict):
            fields.update(
                reported_input_tokens=usage.get("input_tokens"),
                reported_output_tokens=usage.get("output_tokens"),
            )
            output_details = usage.get("output_tokens_details")
            if isinstance(output_details, dict):
                fields["reported_reasoning_tokens"] = output_details.get("reasoning_tokens")
        self.details.update(safe_transport_evidence(fields))
