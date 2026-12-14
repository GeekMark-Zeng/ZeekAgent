"""A paired desktop provider for immutable, owned browser executions."""

import asyncio
import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from zeekagent.modules.capabilities.browser.internal.integrations.browser_sdk_runtime import (
    SDK_VERSION,
    shared_assets_digest,
)
from zeekagent.modules.capabilities.browser.internal.integrations.mounted_application import (
    MountedApplication,
)
from zeekagent.modules.capabilities.browser.internal.integrations.record_evidence import digest
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl


@dataclass
class HostExecution:
    id: str
    epoch: str
    root: Path
    scenario: dict[str, Any]
    owner: dict[str, Any]
    host_capability: dict[str, Any]
    reports: asyncio.Queue[Any] = field(default_factory=lambda: asyncio.Queue(2))
    replies: dict[int, tuple[str, asyncio.Future[Any]]] = field(default_factory=dict)
    admission: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    report_space: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    claimed: bool = False
    claim_attempt: str | None = None
    declined: bool = False
    closed: bool = False
    sequence: int = 0
    last_kind: str = ""
    application: MountedApplication | None = None

    def wake_reader(self) -> None:
        # A full queue already wakes the executor. Authority is checked after every receive.
        if not self.reports.full():
            self.reports.put_nowait(None)

    async def wake_on_stop(self, stop: asyncio.Event) -> None:
        await stop.wait()
        self.wake_reader()

    async def next_report(self) -> Any:
        item = await self.reports.get()
        self.report_space.set()
        return item

    def _receipt(self, sequence: int, digest: str) -> asyncio.Future[Any]:
        previous = self.replies.get(sequence)
        if previous is not None:
            if previous[0] != digest:
                raise ValueError("A browser report identity cannot contain different data.")
            return previous[1]
        if sequence != self.sequence + 1 or sequence > 8192:
            raise ValueError("Browser reports must remain ordered and bounded.")
        reply: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self.replies[sequence] = digest, reply
        return reply

    async def admit_report(
        self, sequence: int, digest: str, report: dict[str, Any]
    ) -> asyncio.Future[Any] | None:
        if not self.closed and sequence <= self.sequence:
            return self._receipt(sequence, digest)
        # Serialize only admission to this execution's two slots. The acknowledgement
        # and its durable checkpoint are awaited outside the lock.
        async with self.admission:
            if self.closed:
                return None
            reply = self._receipt(sequence, digest)
            if sequence <= self.sequence:
                return reply
            # A disconnected HTTP waiter can leave a digest reservation, never a
            # consumed sequence without its frame. An identical retry can deliver it.
            while self.reports.full():
                self.report_space.clear()
                await self.report_space.wait()
                if self.closed:
                    return None
            self.reports.put_nowait((report, reply))
            self.sequence, self.last_kind = sequence, report["kind"]
            return reply


class DesktopBrowserHost:
    """Transport state is ephemeral; durable effects remain in ProcessService's journal."""

    def __init__(self, secret: str | None = None):
        self.secret = secret
        self.epoch = ""
        self._last_issued = ""
        self._renewed_from = ""
        self.listening = False
        self.capability: dict[str, Any] = {}
        self.jobs: dict[str, HostExecution] = {}
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue(128)
        self.completed: dict[str, tuple[int, str, Any]] = {}

    def authenticate(self, secret: str | None) -> None:
        if not self.secret or not secret or not secrets.compare_digest(self.secret, secret):
            raise PermissionError("Browser host pairing is required.")

    def register(self, capability: dict[str, Any]) -> str:
        if self.jobs:
            raise ValueError("An active browser host cannot be replaced.")
        if (
            set(capability) != {"protocol", "electron", "chromium", "sdk", "assets", "host"}
            or capability.get("protocol") != 1
            or capability.get("sdk") != SDK_VERSION
            or capability.get("assets") != shared_assets_digest()
            or not all(
                isinstance(capability.get(k), str) and capability[k]
                for k in ("electron", "chromium")
            )
            or not isinstance(capability.get("host"), str)
            or len(capability["host"]) != 64
            or any(char not in "0123456789abcdef" for char in capability["host"])
        ):
            raise ValueError("The browser host protocol or packaged assets do not match.")
        self.capability = dict(capability)
        return self._activate()

    def _activate(self, previous: str = "") -> str:
        self.epoch = self._last_issued = secrets.token_hex(24)
        self._renewed_from = previous
        self.listening = False
        self.events = asyncio.Queue(128)
        self.completed.clear()
        return self.epoch

    def reconnect(self, previous: str) -> str:
        if not previous or not previous.isascii():
            raise PermissionError("The previous browser host registration is unavailable.")
        # A lost renewal response can be fetched again until its event reader takes ownership.
        if self.epoch and secrets.compare_digest(previous, self._renewed_from):
            return self.epoch
        if not secrets.compare_digest(previous, self._last_issued):
            raise PermissionError("The previous browser host registration was superseded.")
        if self.epoch:
            self.disconnected(previous)
        return self._activate(previous)

    def open_events(self, epoch: str) -> asyncio.Queue[dict[str, Any]]:
        self.check_epoch(epoch)
        if self.listening:
            raise ValueError("This browser host already has a control stream.")
        self.listening = True
        self._renewed_from = ""
        return self.events

    def available(self) -> str:
        if not self.listening:
            raise OSError(
                "Paired Electron Chromium browser host is unavailable; progress is preserved."
            )
        return (
            "sha256:"
            + hashlib.sha256(json.dumps(self.capability, sort_keys=True).encode()).hexdigest()
        )

    def check_epoch(self, epoch: str) -> None:
        if not self.epoch or not secrets.compare_digest(self.epoch, epoch):
            raise PermissionError("The browser host epoch is stale.")

    def submit(
        self,
        root: Path,
        scenario: dict[str, Any],
        owner: dict[str, Any],
        application: MountedApplication | None = None,
    ) -> HostExecution:
        self.available()
        job = HostExecution(
            secrets.token_hex(24),
            self.epoch,
            root,
            scenario,
            owner,
            host_capability=dict(self.capability),
            application=application,
        )
        if self.events.full():
            raise OSError("Browser host dispatch is full; no page was started.")
        self.events.put_nowait({"kind": "available", "execution_id": job.id, **owner})
        self.jobs[job.id] = job
        return job

    def get(self, identifier: str, epoch: str) -> HostExecution:
        self.check_epoch(epoch)
        job = self.jobs.get(identifier)
        if job is None or job.closed or job.declined or job.epoch != epoch:
            raise PermissionError("The browser execution lease is unavailable.")
        return job

    def claim(self, identifier: str, epoch: str, attempt: str | None = None) -> dict[str, Any]:
        job = self.get(identifier, epoch)
        if attempt is not None and not re.fullmatch("[a-f0-9]{32}", attempt):
            raise ValueError("Invalid browser claim identity.")
        if job.claimed:
            raise ValueError(
                "The browser execution was already claimed; query its status, do not replay it."
            )
        job.claimed = True
        job.claim_attempt = attempt
        return {"scenario": job.scenario, "owner": job.owner, "execution_id": job.id}

    async def claim_failure(self, identifier: str, epoch: str, attempt: str) -> Any:
        """Revoke a lost, single-use claim before the desktop has started a page."""
        job = self.get(identifier, epoch)
        if (
            not re.fullmatch("[a-f0-9]{32}", attempt)
            or (job.claimed and job.claim_attempt != attempt)
            or job.sequence
            or job.replies
        ):
            raise PermissionError("Browser preparation can no longer be declined.")
        # Revoke synchronously. A delayed claim cannot start after a negative acknowledgement.
        # Only the broker manufactures this first, terminal failure. No action is admitted.
        job.declined = True
        report = {
            "sequence": 1,
            "kind": "fatal",
            "payload": {
                "phase": "preparation",
                "error": "The desktop did not receive the browser assignment. No page started.",
            },
        }
        reply = await job.admit_report(1, "claim-failure", report)
        return await asyncio.shield(reply) if reply is not None else {"continue": False}

    async def resource(self, identifier: str, epoch: str, path: str) -> bytes:
        job = self.get(identifier, epoch)
        if not job.claimed:
            raise PermissionError("Claim the browser execution before reading its resources.")
        files = await asyncio.to_thread(ReadOnlyFiles, job.root, max_file_bytes=16 * 1024 * 1024)
        data = await asyncio.to_thread(files.bytes, path, CaptureControl(5))
        self.get(identifier, epoch)
        if job.application and path == job.scenario["entry_path"]:
            job.application.entry_digest = digest(data)
        return data

    async def report(self, identifier: str, epoch: str, report: dict[str, Any]) -> Any:
        self.check_epoch(epoch)
        digest = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
        completed = self.completed.get(identifier)
        if completed:
            if report.get("sequence") == completed[0] and digest == completed[1]:
                return completed[2]
            raise PermissionError(
                "This browser execution has ended; actions cannot be re-admitted."
            )
        job = self.get(identifier, epoch)
        if not job.claimed or set(report) != {"sequence", "kind", "payload"}:
            raise ValueError("Invalid browser report envelope.")
        sequence = report["sequence"]
        if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
            raise ValueError("Invalid browser report sequence.")
        reply = await job.admit_report(sequence, digest, report)
        return await asyncio.shield(reply) if reply is not None else {"continue": False}

    def close(self, job: HostExecution) -> None:
        if job.closed:
            return
        job.closed = True
        self.jobs.pop(job.id, None)
        while not job.reports.empty():
            job.reports.get_nowait()
        job.report_space.set()
        for _, reply in job.replies.values():
            if not reply.done():
                reply.set_result({"continue": False})
        last = job.replies.get(job.sequence)
        job.replies.clear()
        if job.epoch != self.epoch:
            job.wake_reader()
            return
        if last and not last[1].cancelled():
            digest, reply = last
            ack = reply.result()
            settled_failure = (
                job.last_kind == "fatal" and job.sequence == 1 and ack.get("continue") is True
            )
            if job.last_kind in {"done", "intervened"} or settled_failure:
                self.completed[job.id] = job.sequence, digest, ack
                if len(self.completed) > 128:
                    self.completed.pop(next(iter(self.completed)))
        try:
            self.events.put_nowait({"kind": "close", "execution_id": job.id})
        except asyncio.QueueFull:
            # Losing a close notification must revoke the entire connection, not leave a live page.
            self.disconnected(job.epoch)

    def shutdown(self) -> None:
        """End this service lifetime. An ordinary transport loss can still reconnect."""
        self.disconnected(self.epoch)
        self._last_issued = ""
        self.secret = None
        self.capability.clear()

    def disconnected(self, epoch: str) -> None:
        if epoch and epoch == self.epoch:
            self.epoch = ""
            self._renewed_from = ""
            self.listening = False
            self.completed.clear()
            for job in tuple(self.jobs.values()):
                self.close(job)
