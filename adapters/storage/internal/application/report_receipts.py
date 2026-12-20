"""Read-only availability of claimed receipts and their pinned inputs within one session."""

from collections.abc import Callable
from typing import Any

from sqlalchemy import select

from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots


class ReportReceiptQueries:
    def __init__(self, database: Database, run_id: str) -> None:
        self._database = database
        self._run_id = run_id

    async def latest_validation(
        self,
        generation: int,
        invocation: str,
        digest: str,
        snapshot_digest: str,
        environment: str,
        *,
        view_digest: str,
        policy_digest: str,
        with_timeout: Callable[[int], str] | None = None,
    ) -> str | None:
        # The latest matching request is authoritative, including failed or unresolved attempts.
        o, p = operations.c, processes.c
        action = o.snapshot_json["normalized_action"]
        query = (
            select(
                p.id,
                action["capture_config_digest"].as_string(),
                action["verification_capture_config_digest"].as_string(),
                action["request_digest"].as_string(),
                action["arguments"]["timeout_seconds"].as_integer(),
            )
            .select_from(
                operations.outerjoin(
                    processes, (p.operation_id == o.id) & (p.run_id == self._run_id)
                )
            )
            .where(
                o.run_id == self._run_id,
                o.snapshot_json["generation"].as_integer() == generation,
                o.snapshot_json["invocation_id"].as_string() == invocation,
                action["tool"].as_string() == "run_validation",
                action["snapshot_digest"].as_string() == snapshot_digest,
                action["environment_digest"].as_string() == environment,
            )
            .order_by(o.snapshot_json["created_at"].as_string().desc(), o.id.desc())
        )
        if with_timeout is None:
            query = query.where(action["request_digest"].as_string() == digest)
        # Bound the search to the recent window. A miss requires real execution.
        async with self._database.engine.connect() as conn:
            candidates = (await conn.execute(query.limit(32 if with_timeout else 1))).all()
        for identifier, view, policy, recorded, deadline in candidates:
            if recorded != digest and not (
                with_timeout
                and type(deadline) is int
                and deadline > 0
                and with_timeout(deadline) == recorded
            ):
                continue
            # Do not look past the newest matching attempt, even on a changed
            # policy, failed process or an operation with no receipt.
            if (view, policy) != (view_digest, policy_digest):
                return None
            return identifier if isinstance(identifier, str) else None
        return None

    async def command_inputs(self, identifiers: frozenset[str]) -> dict[str, list[str]]:
        """Classify citations without exposing commands, output or other sessions' files."""
        scoped = await self.known_ids(identifiers, passing=True)
        if not scoped:
            return {}
        action = operations.c.snapshot_json["normalized_action"]
        query = (
            select(processes.c.id, action["closed_input_paths"])
            .join_from(processes, operations, processes.c.operation_id == operations.c.id)
            .where(
                processes.c.id.in_(scoped),
                operations.c.status == "succeeded",
                action["tool"].as_string() == "run_validation",
                action["execution_scope"].as_string() == "readonly_snapshot",
                action["before_snapshot_id"].as_string() == action["after_snapshot_id"].as_string(),
                action["browser_scenario"].as_string().is_(None),
            )
        )
        async with self._database.engine.connect() as connection:
            return {
                pid: paths
                for pid, paths in await connection.execute(query)
                if isinstance(paths, list) and all(isinstance(p, str) for p in paths)
            }

    async def command_test_inputs(
        self, identifiers: frozenset[str]
    ) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
        """Locate each completed command's original snapshot and its own stderr artifact."""
        if not identifiers:
            return {}
        owned = await self.known_ids(identifiers, passing=True)
        if not owned:
            return {}
        action = operations.c.snapshot_json["normalized_action"]
        query = (
            select(
                processes.c.id,
                file_snapshots.c.snapshot_json["manifest"],
                artifacts.c.snapshot_json,
            )
            .join_from(processes, operations, processes.c.operation_id == operations.c.id)
            .join(file_snapshots, file_snapshots.c.id == action["before_snapshot_id"].as_string())
            .join(
                artifacts,
                artifacts.c.id == processes.c.snapshot_json["stderr_artifact_id"].as_string(),
            )
            .where(
                processes.c.id.in_(owned),
                operations.c.status == "succeeded",
                action["tool"].as_string() == "run_validation",
                action["execution_scope"].as_string() == "readonly_snapshot",
                action["before_snapshot_id"].as_string() == action["after_snapshot_id"].as_string(),
            )
        )
        async with self._database.engine.connect() as connection:
            return {pid: (manifest, log) for pid, manifest, log in await connection.execute(query)}

    async def browser_outputs(self, identifiers: frozenset[str]) -> dict[str, dict[str, Any]]:
        """Find owned Chromium stdout only, never a report-supplied artifact reference."""
        owned = await self.known_ids(identifiers, passing=True)
        if not owned:
            return {}
        action = operations.c.snapshot_json["normalized_action"]
        query = (
            select(processes.c.id, artifacts.c.snapshot_json)
            .join_from(processes, operations, processes.c.operation_id == operations.c.id)
            .join(
                artifacts,
                artifacts.c.id == processes.c.snapshot_json["stdout_artifact_id"].as_string(),
            )
            .where(
                processes.c.id.in_(owned),
                operations.c.status == "succeeded",
                action["tool"].as_string() == "run_validation",
                action["validation_backend"].as_string() == "playwright_sdk",
                action["browser_engine"].as_string() == "chromium",
                operations.c.snapshot_json["result"]["stdout_artifact_id"].as_string()
                == artifacts.c.id,
                action["execution_scope"].as_string() == "readonly_snapshot",
                action["before_snapshot_id"].as_string() == action["after_snapshot_id"].as_string(),
            )
        )
        async with self._database.engine.connect() as connection:
            return {pid: log for pid, log in await connection.execute(query)}

    async def known_ids(self, identifiers: frozenset[str], passing: bool = False) -> frozenset[str]:
        if not identifiers:
            return frozenset()
        current = runs.alias("report_run")
        session_id = (
            select(current.c.session_id).where(current.c.id == self._run_id).scalar_subquery()
        )
        query = (
            select(processes.c.id)
            .join(runs, runs.c.id == processes.c.run_id)
            .where(processes.c.id.in_(identifiers), runs.c.session_id == session_id)
        )
        if passing:
            query = query.where(
                processes.c.status == "exited",
                processes.c.snapshot_json["exit_code"].as_integer() == 0,
                processes.c.snapshot_json["termination_reason"].as_string() == "completed",
            )
        async with self._database.engine.connect() as connection:
            result = await connection.scalars(query)
            return frozenset(result)
