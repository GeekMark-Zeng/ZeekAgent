"""Cross the production read-only Windows executor, immutable receipt and CLI verifier."""

import json
import sys
from pathlib import Path

import pytest

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_evidence_index import report
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_harness_tools import execute, replies
from zeekagent.adapters.engines.langgraph.agent.internal.tools.process_tools import command_preview
from zeekagent.adapters.engines.langgraph.verification.evidence_readiness import readiness_gaps
from zeekagent.adapters.engines.langgraph.verification.validation_tools import ValidationTools
from zeekagent.adapters.storage.api.report_receipts import ReportReceiptQueries
from zeekagent.domain.verification import VerificationReport
from zeekagent.verification.cli_transaction_evidence import command_evidence

ENTRY = "book.py"
TEST = "test_store.py"
METHOD = "test_store.Store.test_reopen"
APP = """from pathlib import Path
import os, sys
p = Path(os.environ["ZEEK_VALIDATION_SCRATCH"]) / "record"
if sys.argv[1] == "save":
    p.write_text("reserved")
print(p.read_text())
"""
SUITE = """from pathlib import Path
import sys, unittest, subprocess
def choose_entry():
    return Path(__file__).resolve().parent.joinpath("bo" + "ok.py")
class Store(unittest.TestCase):
    def launch(self, action):
        entry = choose_entry()
        return subprocess.check_output(
            [sys.executable, "-B", str(entry), action, "PRIVATE_FLAG"], text=True
        )
    def test_before(self):
        self.assertEqual(1, 1)
    def test_reopen(self):
        self.assertEqual(self.launch("save").strip(), "reserved")
        self.assertEqual(self.launch("read").strip(), "reserved")
    def test_unrelated(self):
        self.assertEqual(2, 2)
"""


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Native Windows validation")


@pytest.fixture
async def validation(execution, tmp_path, monkeypatch):
    execution[1].settings.working_copies.include = ["file.txt", ENTRY, TEST]
    folder = tmp_path / "project"
    session = await workspace_session(execution, folder)
    (folder / ENTRY).write_text(APP, encoding="utf-8")
    (folder / TEST).write_text(SUITE, encoding="utf-8")
    captured = []
    original = ValidationTools.execute

    async def observe(self, *args, **kwargs):
        captured.append(self.tools)
        return await original(self, *args, **kwargs)

    monkeypatch.setattr(ValidationTools, "execute", observe)
    payloads = await execute(
        execution,
        session,
        mode="sim",
        actions=[
            [
                (
                    "run",
                    {
                        "program": "python",
                        "argv": ["-B", "-m", "unittest", "-v"],
                        "input_paths": [ENTRY, TEST],
                    },
                )
            ]
        ],
    )
    (result,) = replies(payloads[-1])
    assert result.get("exit_code") == 0, result
    (tools,) = captured
    proc = await tools.processes.get(result["process_id"])
    operation = await tools.processes.operations.get(proc.operation_id)
    queries = ReportReceiptQueries(tools.journal.database, tools.run.id)
    action = operation.normalized_action
    data = report({"process_id": proc.id, "test_name": METHOD, "test_path": TEST})
    data.update(dependency_paths=[ENTRY, TEST], process_ids=[proc.id])
    row = data["acceptance_items"][0]
    row.update(
        dependency_paths=[ENTRY, TEST], process_ids=[proc.id], evidence="Reopened the saved record."
    )
    row["scenario"]["assertions"].append(
        {"process_id": proc.id, "test_name": "test_unrelated", "test_path": TEST}
    )
    return tools, queries, proc, action, VerificationReport.model_validate(data), folder


async def test_cli_launches_bind_to_one_passing_method_with_dynamic_script_path(validation):
    tools, queries, proc, action, parsed, folder = validation
    _, observed = await command_evidence(
        queries,
        tools.mutations.writes.store,
        ENTRY,
        parsed,
        [proc],
        {proc.id: action},
    )
    assert observed == {(proc.id, TEST, METHOD): (ENTRY, 2)}
    artifact, raw = await tools.processes.artifacts.content(proc.stderr_artifact_id)
    assert "PRIVATE_FLAG" not in json.dumps(artifact.origin) and "PRIVATE_FLAG" not in raw.decode()
    assert "Ran 3 tests" in raw.decode() and not (folder / "record").exists()
    assert str(Path(folder)) not in json.dumps(artifact.origin)


async def test_readiness_uses_the_same_launch_witness_without_exposing_job_records(validation):
    tools, _, proc, action, _, _ = validation
    logs, launches = {}, {}
    operation = await tools.processes.operations.get(proc.operation_id)
    receipt = await command_preview(
        tools.processes, proc, operation, max_output_bytes=128, logs=logs, launches=launches
    )
    args = (
        "Verify the CLI after restart.",
        [TEST, ENTRY],
        {TEST: SUITE},
        {proc.id: receipt},
        {proc.id: action},
        logs,
    )
    assert "process_restart" in readiness_gaps(*args)
    assert "process_restart" not in readiness_gaps(*args, launches=launches)
    assert "unittest_launch_refs" not in json.dumps(receipt)


@pytest.mark.parametrize(
    "change", ["invocation_id", "generation", "command_digest", "snapshot", "reconciled", "missing"]
)
async def test_dynamic_script_cannot_borrow_an_unrelated_or_reconstructed_launch(
    validation, change, monkeypatch
):
    tools, queries, proc, action, parsed, _ = validation
    metadata = await queries.command_test_inputs(frozenset({proc.id}))
    origin = metadata[proc.id][1]["origin"]
    assert origin.get("unittest_launch_refs")
    if change == "reconciled":
        origin["reconciled_from"] = "another-artifact"
    elif change == "missing":
        origin.pop("unittest_launch_refs")
    elif change == "snapshot":
        action = {**action, "after_snapshot_id": "other"}
    else:
        proc = proc.model_copy(update={change: 99 if change == "generation" else "other"})

    async def replay(identifiers):
        return metadata

    monkeypatch.setattr(queries, "command_test_inputs", replay)
    _, observed = await command_evidence(
        queries, tools.mutations.writes.store, ENTRY, parsed, [proc], {proc.id: action}
    )
    assert not observed
