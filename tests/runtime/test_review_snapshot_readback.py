"""Only a scoped review can read the exact test revisions of its own edit."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.tools.artifact_readback import (
    read_artifact_result,
)
from zeekagent.adapters.engines.langgraph.verification.primary_collection import CollectionTools
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.domain.errors import ServiceError


@pytest.mark.parametrize(
    "boundary",
    ["owned", "denied", "generation", "other_copy", "not_test", "no_reader", "view", "other_run"],
)
async def test_review_compares_authorized_revisions_of_one_edit(execution, tmp_path, boundary):
    runs, driver, *_ = execution
    folder = tmp_path / "project"
    session = await workspace_session(execution, folder)
    path = "library.py" if boundary == "not_test" else "test_library.py"
    (folder / path).write_bytes(b"assert 1")
    install_transport(
        execution,
        [
            (
                "edit_file",
                {
                    "path": path,
                    "expected_digest": content_digest(b"assert 1"),
                    "edits": [{"old_text": "assert 1", "new_text": "assert 2"}],
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    copy, copies, _ = await services(execution, session)
    (op,) = await effect_rows(runs, run.id)
    assert op["status"] == "succeeded"
    tools = object.__new__(CollectionTools)
    tools.run = (await runs.get(run.id)).model_copy(
        update={"generation": op["generation"] + int(boundary == "generation")}
    )
    if boundary == "other_run":
        tools.run = tools.run.model_copy(update={"id": "run_other"})
    tools.configuration = SimpleNamespace(model_binding=None, workspace_id=copy.workspace_id)
    tools.web = SimpleNamespace(artifacts=copies.artifacts)
    tools.tools = [] if boundary == "no_reader" else [SimpleNamespace(name="read_file")]
    tools.journal = SimpleNamespace(database=runs.database)
    tools.observer = SimpleNamespace(invocation_id=op["invocation_id"])
    tools.read_view = object() if boundary == "view" else None
    tools.copy = AsyncMock(return_value=copy if boundary != "other_copy" else None)
    tools.may_read = AsyncMock(return_value=boundary != "denied")
    for side, expected in (("before", "assert 1"), ("after", "assert 2")):
        request = {"artifact_id": op["result"][side + "_file_artifact_id"]}
        if boundary == "owned":
            assert json.loads(await read_artifact_result(tools, request))["text"] == expected
            tools.may_read.assert_awaited_with(path)
        else:
            with pytest.raises(ServiceError) as error:
                await read_artifact_result(tools, request)
            assert error.value.status_code in (403, 415)
