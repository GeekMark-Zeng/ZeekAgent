"""Bind observed HTTP exchanges to an actual adopted file, browser step and execution lease."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from pydantic import JsonValue

from zeekagent.domain.browser_tools import BrowserCall, BrowserScenario
from zeekagent.modules.capabilities.browser.internal.integrations.record_evidence import (
    RecordObservation,
    digest,
    observe_record,
)
from zeekagent.modules.capabilities.browser.internal.integrations.snapshot_application import (
    ApplicationResponse,
    SnapshotApplication,
)


def expected_values(call: BrowserCall) -> set[str]:
    args = call.arguments
    if call.tool == "browser_verify_form_values":
        values: set[str] = set()
        fields = args.get("fields")
        if not isinstance(fields, list):
            return values
        for field in fields:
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
        self._check_execution: Callable[[], None] | None = None
        self.in_flight = 0
        self.seen: set[str] = set()
        self.exchanges: list[dict[str, Any]] = []
        self.checks: list[dict[str, Any]] = []
        self.wanted: set[str] = set()
        self.records: dict[int, RecordObservation] = {}

    async def open(
        self,
        scenario: BrowserScenario | None = None,
        *,
        check_execution: Callable[[], None] | None = None,
    ) -> None:
        await self.authorize()
        if check_execution is not None:
            check_execution()
        if scenario:
            self.wanted = {v for c in scenario.calls if c.requirement for v in expected_values(c)}
        await self.application.__aenter__()
        if check_execution is not None:
            check_execution()
        self._check_execution = check_execution
        self.active = True

    async def close(self) -> None:
        self.active = False
        self._check_execution = None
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
            observation = await asyncio.to_thread(
                observe_record,
                method,
                path,
                body,
                media,
                response.body,
                response.content_type,
                response.location,
                self.wanted,
            )
            await self.require_active()
            self.records[response.sequence] = observation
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
        if self._check_execution is not None:
            self._check_execution()

    def observe_step(self, scenario: BrowserScenario, index: int, status: str) -> str | None:
        if index == 0 or not self.active or self.entry_digest is None:
            return None
        calls = scenario.calls[:index]
        assertion = calls[-1]
        if (
            not assertion.requirement
            or assertion.tool
            not in {
                "browser_verify_text_visible",
                "browser_verify_value",
                "browser_verify_form_values",
            }
            or any(
                c.tool
                in {"browser_evaluate", "browser_add_init_script", "browser_verify_expression"}
                for c in calls
            )
        ):
            return None
        # Anchor each assertion when the paired renderer acknowledges it. Later traffic
        # cannot qualify an earlier observation. A static mock or a fetched-but-unused file
        # cannot produce the service write, navigation and subsequent read.
        write = None
        read = None
        addressed = None
        navigations = [
            i
            for i, call in enumerate(calls, start=1)
            if call.tool in {"browser_reload", "browser_navigate"}
        ]
        actions = [
            i
            for i, call in enumerate(calls, start=1)
            if call.tool
            in {
                "browser_click",
                "browser_tap",
                "browser_press_key",
                "browser_type",
                "browser_fill_form",
            }
        ]
        for exchange in sorted(self.exchanges, key=lambda e: e["sequence"]):
            if exchange["method"] in {"POST", "PUT", "PATCH"} and any(
                i <= exchange["started_step"] for i in actions
            ):
                write, read, addressed = exchange, None, None
            elif (
                write
                and exchange["method"] == "GET"
                and any(write["settled_step"] < i <= exchange["started_step"] for i in navigations)
            ):
                read = exchange
                if self.records[write["sequence"]].expected_resource == exchange["path_digest"]:
                    addressed = exchange
        # A background poll for a different resource cannot replace the last read of this record.
        read = addressed or read
        if write and read:
            expected = expected_values(assertion)
            saved, reopened = self.records[write["sequence"]], self.records[read["sequence"]]
            confirmed = bool(expected) and expected <= (saved.sent & reopened.received)
            same_record = saved.matches(reopened, read["path_digest"])
            passed = (
                status == "success"
                and confirmed
                and same_record
                and all(200 <= e["status"] < 300 for e in (write, read))
            )
            self.checks.append(
                {
                    "requirement": assertion.requirement,
                    "browser_step": index - 1,
                    "status": "passed" if passed else "failed",
                    "value_confirmed": confirmed,
                    "resource_confirmed": same_record,
                    "write": write,
                    "read": read,
                }
            )
            if status == "success" and not passed:
                if not all(200 <= e["status"] < 300 for e in (write, read)):
                    return (
                        f"The saved record could not be reopened "
                        f"(HTTP {write['status']} / {read['status']})."
                    )
                if not same_record:
                    return (
                        "The page did not reopen the resource identified by the service "
                        "when it was saved."
                    )
                return "The saved and returned data do not confirm the visible assertion."
        return None

    def receipt(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "service_entry": self.application.path,
            "page_digest": self.entry_digest,
            "mount": self.application.mount,
            "checks": self.checks,
        }
