"""Measure individual native approvals from SQLite commit to an actionable painted Studio row."""

import asyncio
import json
import math
import os
import re
import sys
from bisect import bisect_right
from contextlib import asynccontextmanager
from contextvars import ContextVar
from time import time_ns

import pytest
from sqlalchemy import func, select

from tests.api.hyperagent_paired_browser import browser_server, loopback_listener
from tests.api.test_approvals import decide
from tests.api.test_hyperagent_dispatch import accepted, allow_dispatch, dispatch_service, register
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_operations import register as register_operation
from tests.e2e.test_hyperagent_studio_workload import HELPERS, STUDIO, milestone
from tests.runtime.hyperagent_browser_resources import BrowserReplayGroup
from tests.runtime.hyperagent_packaged_inventory import close_packaged_studio
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import (
    notification_event,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import inbox, notifications
from zeekagent.adapters.storage.internal.persistence.tables import events
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.events import EventDraft


def milliseconds():
    return time_ns() / 1_000_000


class StudioReads:
    """Time the actual foreground HTTP responses and the cursor on its existing global SSE."""

    def __init__(self, app):
        self.app = app
        self.cursors = []
        self.served = {}
        self.conversation_reads = 0
        self.wait_sequence = 0
        self.caught_up = asyncio.Event()

    async def __call__(self, scope, receive, send):
        path = scope.get("path")
        feed = path == "/api/v1/events" and b"exclude_deltas=true" in scope["query_string"]
        conversation_page = (
            path == "/api/v1/hyperagent/notifications"
            and b"include_stage_previews=true" in scope["query_string"]
            and b"include_execution_summaries=true" in scope["query_string"]
        )
        if not feed and not conversation_page:
            return await self.app(scope, receive, send)
        if conversation_page:
            self.conversation_reads += 1
        requested = milliseconds()
        body = bytearray()

        async def observe(message):
            data = message.get("body", b"")
            await send(message)
            if feed:
                matches = re.findall(rb'"sequence"\s*:\s*(\d+)', data)
                if matches:
                    sequence = int(matches[-1])
                    self.cursors.append((milliseconds(), sequence))
                    if self.wait_sequence and sequence >= self.wait_sequence:
                        self.caught_up.set()
            elif message["type"] == "http.response.body":
                body.extend(data)
                if not message.get("more_body") and body:
                    at = milliseconds()
                    for row in json.loads(body).get("items", []):
                        if row["purpose"] == "approval" and row["state"] == "pending":
                            self.served.setdefault(
                                row["subject_id"], (requested, at, row["published_at"])
                            )

        return await self.app(scope, receive, observe)

    def cursor_at(self, when):
        index = bisect_right(self.cursors, (when, math.inf))
        return self.cursors[index - 1][1] if index else 0

    async def drain(self, sequence):
        self.caught_up.clear()
        self.wait_sequence = sequence
        if self.cursor_at(milliseconds()) < sequence:
            await asyncio.wait_for(self.caught_up.wait(), 10)
        self.wait_sequence = 0


@asynccontextmanager
async def studio_inbox(root, endpoint):
    profile = root / "profile"
    profile.mkdir()
    (profile / "connection.json").write_text(json.dumps({"mode": "external", "endpoint": endpoint}))
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "APPDATA",
            "COMSPEC",
            "HOMEDRIVE",
            "HOMEPATH",
            "LOCALAPPDATA",
            "PATH",
            "PATHEXT",
            "PROCESSOR_ARCHITECTURE",
            "PROGRAMDATA",
            "SYSTEMDRIVE",
            "SYSTEMROOT",
            "TEMP",
            "TMP",
            "USERPROFILE",
            "WINDIR",
            "USERNAME",
            "USERDOMAIN",
        }
    }
    env.update(
        STUDIO_PROFILE_DIR=str(profile),
        ZEEK_USER_HOME=str(root / "home"),
        STUDIO_NOTICE_ROOT=str(root),
        STUDIO_DEV_SERVER="0",
        STUDIO_NOTICE_APP=os.environ["ZEEK_HYPER_NOTICE_APP"],
    )
    async with BrowserReplayGroup() as group:
        group.launch(
            [
                str(STUDIO / "node_modules/electron/dist/electron.exe"),
                str(HELPERS / "hyperagent-approval-inbox.cjs"),
            ],
            env,
        )
        try:
            ready = await milestone(root, "inbox-ready", group)
            assert ready["rendererNode"] == ["undefined", "undefined"] and ready["sandbox"]
            assert ready["bundleFiles"] > 2
            yield group
        finally:
            await close_packaged_studio(group)


async def ordinary_burst(database, goal, item, anchor, count):
    progress = EventDraft(
        type="hyper.task.changed",
        payload={
            "objective_id": goal,
            "task_id": item["id"],
            "run_status": "running",
            "generation": 1,
            "source_version": 1,
        },
    )
    # Replay native progress and a previously settled notice. Neither changes its source state.
    async with database.transaction() as tx:
        reminder = notification_event(
            "hyper.notification.changed", goal, anchor, 1, epoch=await tx.event_epoch()
        )
        await tx.append_events([progress, reminder] * (count // 2))
        last = await tx.connection.scalar(select(func.max(events.c.sequence)))
    return last, milliseconds()


def distribution(values):
    values = sorted(values)
    return {
        key: round(values[math.ceil(len(values) * fraction) - 1], 2)
        for key, fraction in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99), ("max", 1))
    }


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("ZEEK_HYPER_NOTICE_LOAD") != "1",
    reason="Opt-in native Studio notification and event backlog benchmark",
)
async def test_two_approvals_reach_the_pending_inbox_during_ordinary_event_replay(
    tmp_path, monkeypatch
):
    project = tmp_path / "ledger"
    active = ContextVar("approval_transaction", default=None)
    rows = []
    pairs = int(os.environ.get("ZEEK_HYPER_NOTICE_PAIRS", "50"))
    burst = 2048
    with loopback_listener() as listener:
        port = listener.getsockname()[1]
        async with dispatch_service(
            tmp_path,
            [{"outcome": "Review ledger", "workspace_reference": str(project)}],
            hold_execution=True,
            port=port,
        ) as (app, client, release, invoked, calls):
            db = app.state.connections.business
            await register(client, project)
            goal = await accepted(
                client, await allow_dispatch(client), f'Inspect "{project}".', "ledger"
            )
            (item,) = await dispatched(client, goal, 1)
            await asyncio.wait_for(invoked.wait(), 8)
            native = await app.state.runs.get(item["run_id"])
            marker = await register_operation(app, native, "ordinary-anchor")
            anchor = await app.state.approvals.request(marker.id, high_risk=False)
            assert (
                await decide(client, anchor, decision="reject", key="anchor")
            ).status_code == 200
            async with db.engine.connect() as conn:
                notice = await conn.scalar(
                    select(notifications.c.id).where(notifications.c.subject_id == anchor.id)
                )
                initial_inbox = await conn.scalar(select(func.count()).select_from(inbox))
            assert notice
            before_calls = len(calls)
            append = Transaction.append_event
            commit = db._notify_committed

            async def appended(tx, event):
                stored = await append(tx, event)
                sample = active.get()
                if sample is not None and event.type in {
                    "approval.request",
                    "hyper.notification.published",
                }:
                    sample.setdefault("tx", tx)
                    assert sample["tx"] is tx and event.type not in sample
                    sample[event.type] = milliseconds()
                return stored

            def committed(tx):
                sample = active.get()
                if sample is not None and sample.get("tx") is tx:
                    sample["committed"] = milliseconds()
                commit(tx)

            monkeypatch.setattr(Transaction, "append_event", appended)
            monkeypatch.setattr(db, "_notify_committed", committed)
            traffic = StudioReads(app)
            async with (
                browser_server(traffic, listener),
                studio_inbox(tmp_path, f"http://127.0.0.1:{port}") as group,
            ):
                for index in range(pairs):
                    for loaded in [False, True] if index % 2 == 0 else [True, False]:
                        labels = [
                            f"ledger_check_{index}_{int(loaded)}_{letter}" for letter in ("a", "b")
                        ]
                        operations = [
                            await register_operation(app, native, key=label, action={"tool": label})
                            for label in labels
                        ]
                        if loaded:
                            high, started = await ordinary_burst(db, goal, item, notice, burst)
                        else:
                            high, started = 0, 0

                        async def request(operation):
                            sample = {}
                            token = active.set(sample)
                            try:
                                approval = await app.state.approvals.request(
                                    operation.id, high_risk=False
                                )
                            finally:
                                active.reset(token)
                            assert sample.pop("tx", None) is not None
                            return approval, sample

                        pair = await asyncio.gather(
                            *(request(operation) for operation in operations)
                        )
                        paints = await asyncio.gather(
                            *(milestone(tmp_path, label, group) for label in labels)
                        )
                        for label, (approval, times), paint in zip(
                            labels, pair, paints, strict=True
                        ):
                            requested, served, published = traffic.served[approval.id]
                            assert paint["label"] == label and paint["published"] == published
                            at = times["committed"]
                            painted = paint["painted"]
                            assert (
                                times["approval.request"]
                                <= times["hyper.notification.published"]
                                <= at
                                <= served
                            )
                            assert painted >= served - 2, (painted, served)
                            waiting = (
                                min(burst, max(0, high - traffic.cursor_at(at))) if loaded else 0
                            )
                            rows.append(
                                {
                                    "loaded": loaded,
                                    "approval": approval.id,
                                    "label": label,
                                    "source_to_notice_ms": times["hyper.notification.published"]
                                    - times["approval.request"],
                                    "notice_to_commit_ms": at
                                    - times["hyper.notification.published"],
                                    # A request already in flight can also see a new commit.
                                    "read_after_commit_ms": max(0, requested - at),
                                    "read_duration_ms": served - requested,
                                    "commit_to_list_ms": served - at,
                                    "list_to_paint_ms": painted - served,
                                    "commit_to_paint_ms": painted - at,
                                    "ipc_acknowledgements": paint["acknowledgements"],
                                    "backlog_at_commit": waiting,
                                    "oldest_backlog_ms": at - started if waiting else 0,
                                    "backlog_at_paint": min(
                                        burst, max(0, high - traffic.cursor_at(painted))
                                    )
                                    if loaded
                                    else 0,
                                }
                            )
                        for approval, _ in pair:
                            reply = await decide(
                                client, approval, decision="reject", key=approval.id
                            )
                            assert reply.status_code == 200
                        if loaded:
                            await traffic.drain(high)
                assert len(calls) == before_calls
            async with db.engine.connect() as conn:
                ids = [r["approval"] for r in rows]
                received = set(
                    await conn.execute(
                        select(inbox.c.source_ref, inbox.c.source_version).where(
                            inbox.c.source_ref.in_(ids)
                        )
                    )
                )
                final_inbox = await conn.scalar(select(func.count()).select_from(inbox))
                issued = await conn.scalar(
                    select(func.count())
                    .select_from(notifications)
                    .where(
                        notifications.c.subject_id.in_(ids), notifications.c.purpose == "approval"
                    )
                )
            assert issued == len(ids) == len(set(ids)) == 4 * pairs
            assert received == {(identity, version) for identity in ids for version in (1, 2)}
            assert final_inbox - initial_inbox == len(received)
            release.set()
    keys = [k for k in rows[0] if k.endswith("_ms") or k.startswith("backlog_at")]
    results = {}
    for loaded in (False, True):
        sample = [row for row in rows if row["loaded"] == loaded]
        results["backlog" if loaded else "baseline"] = {
            "cards": len(sample),
            **{key: distribution([row[key] for row in sample]) for key in keys},
            "cards_before_replay_drained": sum(row["backlog_at_paint"] > 0 for row in sample),
            "pairs_before_replay_drained": sum(
                first["backlog_at_paint"] > 0 and second["backlog_at_paint"] > 0
                for first, second in zip(sample[::2], sample[1::2], strict=True)
            ),
        }
    (tmp_path / "approval-latency.json").write_text(
        json.dumps(
            {
                "burst": burst,
                "conversation_reads": traffic.conversation_reads,
                "statistics": results,
                "samples": rows,
            }
        )
    )
    print(json.dumps(results), flush=True)
    assert results["backlog"]["pairs_before_replay_drained"] > 0, (
        "No full pair was observed while the ordinary SSE backlog was still outstanding."
    )
