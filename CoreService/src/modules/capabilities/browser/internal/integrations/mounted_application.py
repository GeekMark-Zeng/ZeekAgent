"""Bind observed HTTP exchanges to an actual adopted file, browser step and execution lease."""

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import parse_qsl
from uuid import UUID

from pydantic import JsonValue

from zeekagent.domain.browser_tools import BrowserCall, BrowserScenario
from zeekagent.modules.capabilities.browser.internal.integrations.snapshot_application import (
    ApplicationResponse,
    SnapshotApplication,
)


def digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def expected_values(call: BrowserCall) -> set[str]:
    args = call.arguments
    if call.tool == "browser_verify_form_values":
        values = set()
        for field in args.get("fields", []):
            value = field.get("value") if isinstance(field, dict) else None
            if isinstance(value, str) and value:
                values.add(value)
            elif isinstance(value, (int, float, bool)):
                values.add(json.dumps(value))
        return values
    if call.tool not in {"browser_verify_text_visible", "browser_verify_value"}:
        return set()
    value = args.get("text") if call.tool == "browser_verify_text_visible" else args.get("value")
    return {value} if isinstance(value, str) and value else set()


def matching_values(body: bytes, media: str, wanted: set[str]) -> set[str]:
    if not body or not wanted:
        return set()
    kind = media.partition(";")[0].strip().lower()
    try:
        if kind == "application/json" or kind.endswith("+json"):
            nodes = [json.loads(body)]
        elif kind == "application/x-www-form-urlencoded":
            nodes = [
                v for _, v in parse_qsl(body.decode(), keep_blank_values=True, max_num_fields=8192)
            ]
        elif kind == "text/plain":
            nodes = [body.decode()]
        else:
            return set()
    except (ValueError, UnicodeError, RecursionError):
        return set()
    found: set[str] = set()
    while nodes and found != wanted:
        node = nodes.pop()
        if isinstance(node, dict):
            nodes.extend(node.values())
        elif isinstance(node, list):
            nodes.extend(node)
        elif isinstance(node, (str, int, float, bool)) and node is not None:
            value = node if isinstance(node, str) else json.dumps(node)
            if value in wanted:
                found.add(value)
    return found


class MountedApplication:
    def __init__(
        self,
        application: SnapshotApplication,
        source: dict[str, JsonValue],
        authorize: Callable[[], Awaitable[None]],
    ):
        self.application, self.source, self.authorize = application, source, authorize
        self.step = -1
        self.entry_digest: str | None = None
        self.active = False
        self.in_flight = 0
        self.seen: set[str] = set()
        self.exchanges: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []
        self.wanted: set[str] = set()
        self.values: dict[int, tuple[set[str], set[str]]] = {}

    async def open(self, scenario: BrowserScenario | None = None) -> None:
        await self.authorize()
        if scenario:
            self.wanted = {v for c in scenario.calls if c.requirement for v in expected_values(c)}
        await self.application.__aenter__()
        self.active = True

    async def close(self) -> None:
        self.active = False
        await self.application.__aexit__(None, None, None)

    async def exchange(
        self,
        identity: str,
        method: str,
        path: str,
        media: str,
        body: bytes,
        port: int,
    ) -> ApplicationResponse:
        if not self.active or self.step < 0:
            raise PermissionError("The automatic browser service lease has ended.")
        if (
            str(UUID(identity)) != identity
            or identity in self.seen
            or len(self.seen) >= 512
            or self.in_flight >= 16
        ):
            raise ValueError(
                "The browser request identity has already been used or is unavailable."
            )
        self.seen.add(identity)
        self.in_flight += 1
        try:
            started = -1

            async def before_send() -> None:
                nonlocal started
                await self.require_active()
                started = self.step

            response = await self.application.request(
                method, path, media, body, port=port, before_send=before_send
            )
            sent, received = await asyncio.to_thread(
                lambda: (
                    matching_values(body, media, self.wanted),
                    matching_values(response.body, response.content_type, self.wanted),
                )
            )
            await self.require_active()
            self.values[response.sequence] = (sent, received)
            self.exchanges.append(
                {
                    "sequence": response.sequence,
                    "method": method,
                    "path_digest": digest(path.encode()),
                    "request_digest": digest(body),
                    "status": response.status,
                    "response_digest": digest(response.body),
                    "started_step": started,
                    "settled_step": self.step,
                }
            )
            return response
        finally:
            self.in_flight -= 1

    async def require_active(self) -> None:
        await self.authorize()
        if not self.active:
            raise PermissionError("The browser service lease has ended.")

    def observe_step(self, scenario: BrowserScenario, index: int, status: str) -> None:
        if index == 0 or not self.active or self.entry_digest is None:
            return
        calls = scenario.calls[:index]
        assertion = calls[-1]
        if (
            not assertion.requirement
            or assertion.tool
            not in {
                "browser_verify_text_visible",
                "browser_verify_value",
                "browser_verify_form_values",
                "browser_verify_element_visible",
                "browser_verify_list_visible",
            }
            or any(
                c.tool
                in {"browser_evaluate", "browser_add_init_script", "browser_verify_expression"}
                for c in calls
            )
        ):
            return
        # Anchor each assertion when the paired renderer acknowledges it. Later traffic
        # cannot qualify an earlier observation. A static mock or a fetched-but-unused file
        # cannot produce the service write, navigation and subsequent read.
        write = None
        read = None
        navigations = [
            i
            for i, call in enumerate(calls, start=1)
            if call.tool in {"browser_reload", "browser_navigate"}
        ]
        actions = [
            i
            for i, call in enumerate(calls, start=1)
            if call.tool
            in {"browser_click", "browser_press_key", "browser_type", "browser_fill_form"}
        ]
        for exchange in sorted(self.exchanges, key=lambda e: e["sequence"]):
            if exchange["method"] in {"POST", "PUT", "PATCH"} and any(
                i <= exchange["started_step"] for i in actions
            ):
                write, read = exchange, None
            elif (
                write
                and exchange["method"] == "GET"
                and any(write["settled_step"] < i <= exchange["started_step"] for i in navigations)
            ):
                read = exchange
        if write and read:
            expected = expected_values(assertion)
            confirmed = bool(expected) and expected <= (
                self.values[write["sequence"]][0] & self.values[read["sequence"]][1]
            )
            passed = (
                status == "success"
                and confirmed
                and all(200 <= e["status"] < 300 for e in (write, read))
            )
            self.checks.append(
                {
                    "requirement": assertion.requirement,
                    "browser_step": index - 1,
                    "status": "passed" if passed else "failed",
                    "value_confirmed": confirmed,
                    "write": write,
                    "read": read,
                }
            )

    def receipt(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "service_entry": self.application.path,
            "page_digest": self.entry_digest,
            "mount": self.application.mount,
            "checks": self.checks,
        }
