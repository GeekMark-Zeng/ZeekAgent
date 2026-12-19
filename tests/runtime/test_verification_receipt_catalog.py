"""Large valid receipts remain available without enlarging the task contract."""

import json

import pytest
from sqlalchemy import select, update

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run
from zeekagent.adapters.engines.langgraph.verification.verification_reuse import reusable_processes
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.adapters.storage.api.report_receipts import ReportReceiptQueries


async def test_citation_repair_only_sees_scoped_command_inputs(execution, tmp_path, monkeypatch):
    parent, snapshot = await validation_run(
        execution, tmp_path, monkeypatch, input_paths=["file.txt"]
    )
    identifier = next(iter(await reusable_processes(parent, snapshot)))
    ids = frozenset({identifier, "missing"})
    database = parent.journal.database
    assert await ReportReceiptQueries(database, parent.run.id).command_inputs(ids) == {
        identifier: ["file.txt"]
    }
    assert await ReportReceiptQueries(database, "other").command_inputs(ids) == {}


@pytest.mark.parametrize("large", [False, True])
async def test_receipt_catalog_retains_the_complete_result_without_another_execution(
    execution, tmp_path, monkeypatch, large
):
    command = "check " + ("valid_argument " * 2000 if large else "small")
    parent, snapshot = await validation_run(
        execution, tmp_path, monkeypatch, command=command, input_paths=["file.txt"]
    )
    candidates = await reusable_processes(parent, snapshot)
    assert len(candidates) == 1
    ((identifier, candidate),) = candidates.items()
    assert candidate["arguments"]["command"] == command
    assert candidate["assertion_support"]["kind"] == "receipt_only"

    from zeekagent.adapters.engines.langgraph.verification.verification_handoff import (
        receipt_catalog_context,
    )

    artifact_inputs = set()
    context = await receipt_catalog_context(parent, candidates, artifact_inputs=artifact_inputs)
    catalog = json.loads(context)
    assert len(context) < 12000
    if large:
        entry = catalog["receipts"][0]
        assert entry["id"] == identifier
        assert entry["exit_code"] == 0
        assert entry["closed_input_paths"] == ["file.txt"]
        assert entry["assertion_support"] == candidate["assertion_support"]
        assert artifact_inputs == {entry["evidence_artifact_id"]}
        assert entry["read_artifact"] == {"artifact_id": entry["evidence_artifact_id"]}
        assert entry["read_artifact"]["artifact_id"] != identifier
        artifact, content = await parent.processes.artifacts.content(entry["evidence_artifact_id"])
        assert artifact.origin["run_id"] == parent.run.id
        assert json.loads(content) == candidate
    else:
        assert catalog == [candidate]
        assert artifact_inputs == set()
    assert await receipt_catalog_context(parent, candidates) == context
    processes = await parent.processes.list_run(
        parent.run.id, limit=50, cursor=None, snapshot_cursor=None
    )
    assert len(processes.items) == 1


async def test_more_than_eight_matching_receipts_remain_available_to_the_verifier(
    execution, tmp_path, monkeypatch
):
    parent, snapshot = await validation_run(
        execution, tmp_path, monkeypatch, commands=[f"check {index}" for index in range(9)]
    )
    candidates = await reusable_processes(parent, snapshot)
    assert {item["arguments"]["command"] for item in candidates.values()} == {
        f"check {index}" for index in range(9)
    }


async def test_sim_batches_only_equally_owned_small_commands_as_single_read_pages(
    execution, tmp_path, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.verification.verification_handoff import (
        receipt_catalog_context,
    )
    from zeekagent.domain.harness import HarnessPolicy

    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch)
    parent.configuration = parent.configuration.model_copy(
        update={"harness": HarnessPolicy.select("sim", {}, {}, ())}
    )
    source = next(iter((await reusable_processes(parent, snapshot)).values()))
    receipts = {
        str(i): {
            **source,
            "id": str(i),
            "stdout": str(i) * 1700 + "\u2603" * 400,
            "invocation_id": "owner" if i < 4 else "other",
        }
        for i in range(8)
    }
    receipts["2"]["exit_code"] = 1
    receipts["3"]["browser"] = {"steps": []}
    inputs = set()
    encoded = await receipt_catalog_context(parent, receipts, artifact_inputs=inputs)
    entries = json.loads(encoded)["receipts"]
    assert {entry["id"] for entry in entries} == set(receipts)
    assert len(inputs) < len(entries)
    for page in inputs:
        metadata, content = await parent.processes.artifacts.content(page)
        assert metadata.origin["run_id"] == parent.run.id
        records = json.loads(content)
        records = records if isinstance(records, list) else [records]
        assert len({row["invocation_id"] for row in records}) == 1
        keys = {item["id"] for item in entries if item["read_artifact"]["artifact_id"] == page}
        assert keys == {row["id"] for row in records}
        if keys & {"2", "3"}:
            assert len(keys) == 1
        assert len(content.decode()) <= 16384
        for row in records:
            assert receipts[row["id"]] == row
    assert await receipt_catalog_context(parent, receipts) == encoded


async def test_obsolete_recent_receipts_do_not_hide_an_unchanged_older_check(
    execution, tmp_path, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.verification import verification_reuse

    *_, config_path, config = execution
    model = config["providers"]["test"]["definition"]["model_profiles"][0]
    model["context_window_tokens"] = 65536 + model["max_output_tokens"]
    config_path.write_text(json.dumps(config), encoding="utf-8")
    parent, snapshot = await validation_run(
        execution,
        tmp_path,
        monkeypatch,
        commands=["check core", *(f"check stale {index}" for index in range(32))],
    )
    core_operation = select(operations.c.id).where(
        operations.c.snapshot_json["normalized_action"]["arguments"]["command"].as_string()
        == "check core"
    )
    async with parent.journal.database.transaction() as transaction:
        await transaction.connection.execute(
            update(processes)
            .where(processes.c.operation_id.in_(core_operation))
            .values(updated_at="2000-01-01T00:00:00+00:00")
        )
    environment_digest = verification_reuse.environment_digest

    def current_environment(argv):
        if argv[-1] == "check core":
            return environment_digest(argv)
        return "obsolete-runtime"

    monkeypatch.setattr(verification_reuse, "environment_digest", current_environment)
    candidates = await reusable_processes(parent, snapshot)
    assert [item["arguments"]["command"] for item in candidates.values()] == ["check core"]


async def test_reusable_receipt_inputs_include_registered_browser_outputs_only(
    execution, tmp_path, monkeypatch
):
    from sqlalchemy import insert

    from zeekagent.adapters.engines.langgraph.execution.internal.runtime import task_artifact_scope
    from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
    from zeekagent.domain.artifacts import ArtifactUploadMetadata

    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch, command="check")
    candidates = await reusable_processes(parent, snapshot)
    identifier = next(iter(candidates))
    process = await parent.processes.get(identifier)
    uploaded = await parent.processes.artifacts.upload(
        b"[]",
        "text/plain",
        ArtifactUploadMetadata(
            purpose="evidence", session_id=parent.run.session_id, filename="console.jsonl"
        ),
        "browser-console",
    )
    async with parent.journal.database.transaction() as transaction:
        await transaction.connection.execute(
            insert(retention_pins).values(
                target_kind="artifact",
                target_id=uploaded.body["id"],
                owner_kind="operation",
                owner_id=process.operation_id,
                reason="Fixed browser SDK evidence",
            )
        )
    inputs = await task_artifact_scope.receipt_artifact_inputs(
        parent.journal.database, [identifier]
    )
    assert uploaded.body["id"] in inputs
    assert process.stdout_artifact_id in inputs
    assert (
        await task_artifact_scope.receipt_artifact_inputs(
            parent.journal.database, ["unregistered-process"]
        )
        == set()
    )


async def test_many_receipts_use_a_complete_readable_catalog_without_overflowing_the_assignment(
    execution, tmp_path, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.verification.verification_handoff import (
        receipt_catalog_context,
    )

    parent, snapshot = await validation_run(execution, tmp_path, monkeypatch, command="check")
    template = next(iter((await reusable_processes(parent, snapshot)).values()))
    candidates = {
        f"process-catalog-{index}": {
            **template,
            "id": f"process-catalog-{index}",
            "arguments": {"command": f"check {index}"},
        }
        for index in range(40)
    }
    inputs = set()
    context = await receipt_catalog_context(parent, candidates, artifact_inputs=inputs)
    assert len(context) < 12000
    pointer = json.loads(context)
    identifier = pointer["evidence_artifact_id"]
    assert pointer["read_artifact"] == {"artifact_id": identifier}
    assert identifier in inputs
    _, content = await parent.processes.artifacts.content(identifier)
    entries = json.loads(content)["receipts"]
    assert {entry["id"] for entry in entries} == set(candidates)
    assert len(entries) == 40
    for entry in (entries[0], entries[-1]):
        assert entry["evidence_artifact_id"] in inputs
        _, full = await parent.processes.artifacts.content(entry["evidence_artifact_id"])
        assert json.loads(full) == candidates[entry["id"]]


async def test_compact_catalog_keeps_viewport_and_reload_locators_with_their_own_process(
    execution, tmp_path, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.verification.verification_handoff import (
        receipt_catalog_context,
    )

    parent, _ = await validation_run(execution, tmp_path, monkeypatch, command="check")
    candidates = {
        "desktop": {
            "browser": {"engine": "chromium", "assertions": 3, "details": "x" * 13000},
            "exit_code": 0,
            "assertion_viewports": {"1280px": [2, 3, 5]},
            "touch_assertions": [2],
            "reload_pairs": [[3, 5]],
        },
        "default": {
            "browser": {"engine": "chromium", "assertions": 1},
            "exit_code": 0,
            "assertion_viewports": {"no_browser_resize": [1]},
        },
    }
    context = await receipt_catalog_context(parent, candidates)
    assert len(context) < 12000
    entries = {entry["id"]: entry for entry in json.loads(context)["receipts"]}
    assert entries["desktop"]["assertion_viewports"] == {"1280px": [2, 3, 5]}
    assert entries["desktop"]["touch_assertions"] == [2]
    assert entries["desktop"]["reload_pairs"] == [[3, 5]]
    assert entries["default"]["assertion_viewports"] == {"no_browser_resize": [1]}
    assert "reload_pairs" not in entries["default"] and "touch_assertions" not in entries["default"]
