"""Reconstruct verified tap indices from completed owned stdout, never from the model."""

import asyncio
import json
from typing import Any

from zeekagent.domain.artifacts import Artifact
from zeekagent.domain.browser_touch import confirmed_taps
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.operation_receipts import process_output_receipt
from zeekagent.domain.processes import Process
from zeekagent.modules.contracts.api.snapshots import SnapshotWriter
from zeekagent.modules.storage.api.report_receipts import ReportReceiptQueries


def has_tap(scenario: dict[str, Any]) -> bool:
    return any(call.get("tool") == "browser_tap" for call in scenario.get("calls", []))


def owned_browser_stdout(record: Process, artifact: Artifact) -> bool:
    """Only the original complete automatic stream, never an uploaded replacement."""
    if (
        artifact.id != record.stdout_artifact_id
        or artifact.origin.get("kind") != "process"
        or artifact.origin.get("stream") != "stdout"
    ):
        return False
    try:
        process_output_receipt(artifact, record, "stdout")
    except ValueError:
        return False
    return True


def _from_output(
    store: SnapshotWriter,
    record: Process,
    log: dict[str, Any],
    scenario: dict[str, Any],
) -> frozenset[int]:
    try:
        artifact = Artifact.model_validate(log)
        if not owned_browser_stdout(record, artifact):
            return frozenset()
        raw = store.blobs.read(artifact.digest, artifact.byte_length)
        return confirmed_taps(scenario, json.loads(raw))
    except (OSError, ValueError, TypeError, ServiceError, RecursionError):
        return frozenset()


async def bind_touch_receipts(
    queries: ReportReceiptQueries,
    store: SnapshotWriter | None,
    records: list[Process],
    actions: dict[str, dict[str, Any]],
) -> set[str]:
    """The caller already checked the executor, generation and immutable input."""
    pending = {}
    for record in records:
        if record.id not in actions:
            continue
        action = actions[record.id]
        scenario = action.get("browser_scenario") or {}
        if has_tap(scenario):
            pending[record.id] = (record, scenario)
    if not pending:
        return set()
    logs = await queries.browser_outputs(frozenset(pending)) if store else {}
    rejected = set()
    for pid, (record, scenario) in pending.items():
        taps = (
            await asyncio.to_thread(_from_output, store, record, logs[pid], scenario)
            if store and pid in logs
            else frozenset()
        )
        if taps:
            actions[pid] = {**actions[pid], "verified_taps": taps}
        else:
            del actions[pid]
            rejected.add(pid)
    return rejected
