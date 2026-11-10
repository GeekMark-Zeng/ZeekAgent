"""Formal checks receive their acceptance tree and observed dependencies, not neighbors."""

import json

import pytest

from tests.integrations.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import document_decision as decision
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_graph import document_report as report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from zeekagent.modules.contracts.api.blob_identity import content_digest
from zeekagent.modules.storage.api.agent_task_repository import AgentTaskRepository


@pytest.mark.parametrize("poisoned_dependency", [False, True])
async def test_formal_checks_cannot_enumerate_search_or_read_neighboring_projects(
    execution, tmp_path, poisoned_dependency
):
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Review the changed guide."}],
    )
    root = tmp_path / "project"
    (root / "AGENTS.md").write_text("Respect inherited verification rules.\n", encoding="utf-8")
    for directory in ("target", "neighbor", "shared"):
        (root / directory).mkdir()
    (root / "target/README.md").write_text("Required target behavior.\n", encoding="utf-8")
    (root / "neighbor/private.md").write_text("NEIGHBOR_SECRET\n", encoding="utf-8")
    (root / "shared/codec.py").write_text("def decode(value): return value\n", encoding="utf-8")
    (root / "shared/AGENTS.md").write_text("Respect shared dependency rules.\n", encoding="utf-8")
    (root / "neighbor/AGENTS.md").write_text("NEIGHBOR_RULE\n", encoding="utf-8")
    (root / "shared/unrelated.py").write_text("SHARED_SECRET\n", encoding="utf-8")
    main_calls = 0
    review_calls = 0
    reviewer_payloads = []
    repaired = False

    async def respond(payload):
        nonlocal main_calls, review_calls, repaired
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if schema_name(payload) == "VerificationReport":
            reviewer_payloads.append(payload)
            review_calls += 1
            if poisoned_dependency:
                if review_calls == 1:
                    return json_stream(
                        {
                            **report(
                                "failed", dependencies=["target/guide.md", "neighbor/private.md"]
                            ),
                            "affected_paths": ["target/guide.md"],
                        }
                    )
                return json_stream(report(dependencies=["target/guide.md"]))
            if review_calls == 1:
                return tool_stream(
                    [
                        ("list_directory", {"path": "."}),
                        ("search_content", {"path": ".", "pattern": "SECRET"}),
                        ("read_file", {"path": "target/README.md"}),
                        ("read_file", {"path": "shared/codec.py"}),
                    ]
                )
            if review_calls == 2:
                return tool_stream([("read_file", {"path": "neighbor/private.md"})])
            return json_stream(report(dependencies=["target/guide.md", "shared/codec.py"]))
        main_calls += 1
        if main_calls == 1:
            return tool_stream([("read_file", {"path": "shared/codec.py"})])
        if main_calls == 2:
            return tool_stream([("write_file", {"path": "target/guide.md", "content": "Guide.\n"})])
        if poisoned_dependency and review_calls >= 1 and not repaired:
            repaired = True
            return tool_stream(
                [
                    (
                        "write_file",
                        {
                            "path": "target/guide.md",
                            "content": "Corrected guide.\n",
                            "expected_digest": content_digest(b"Guide.\n"),
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.phases
    tasks = await AgentTaskRepository(execution[0].database, run.development_id).list()
    assert len(tasks) == 1 + int(poisoned_dependency)
    for task in tasks:
        assert task.contract.read_paths is not None
        assert {(target.kind, target.path) for target in task.contract.read_paths} == {
            ("subtree", "target"),
            ("file", "shared/codec.py"),
            ("file", "shared/AGENTS.md"),
            ("file", "AGENTS.md"),
        }
    observed = json.dumps(reviewer_payloads)
    assert "NEIGHBOR_SECRET" not in observed
    assert "SHARED_SECRET" not in observed
    assert "NEIGHBOR_RULE" not in observed
    if not poisoned_dependency:
        assert "neighbor/private.md" in observed
        assert "outside this task's admitted read scope" in observed
        assert "Required target behavior." in observed
        assert "def decode(value): return value" in observed
        assert "Respect shared dependency rules." in observed
    assert not (tasks[0].contract.writable_paths)
    listings = [
        json.loads(message["content"])
        for payload in reviewer_payloads
        for message in payload["messages"]
        if message["role"] == "tool"
        and isinstance(message["content"], str)
        and '"entries"' in message["content"]
    ]
    if not poisoned_dependency:
        assert listings
        assert {entry["path"] for entry in listings[0]["entries"]} == {
            "AGENTS.md",
            "shared",
            "target",
        }
    assert "Respect inherited verification rules." in observed


async def test_deleted_only_unit_does_not_admit_unrelated_files_to_satisfy_input_admission(
    execution, tmp_path
):
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Review the removal."}],
    )
    removed = False

    async def respond(payload):
        nonlocal removed
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        if schema_name(payload) == "VerificationReport":
            return json_stream(report(dependencies=["file.txt"]))
        if not removed:
            removed = True
            return tool_stream(
                [
                    (
                        "delete_file",
                        {
                            "path": "file.txt",
                            "expected_digest": content_digest(b"copy content"),
                        },
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    run = await start(execution, session)
    assert run.status == "succeeded", run.phases
    tasks = await AgentTaskRepository(execution[0].database, run.development_id).list()
    assert len(tasks) == 1
    assert tasks[0].contract.read_paths == []
    assert not (tmp_path / "project/file.txt").exists()
