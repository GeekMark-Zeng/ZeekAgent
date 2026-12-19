"""Project facts respect read authority, size limits and actual invocation provenance."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage

from tests.integration.test_git_reads import repository as repository
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_skills import system_text
from zeekagent.adapters.engines.langgraph.context.internal.runtime.project_context import (
    bounded_brief,
    collect_brief,
    lightweight,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.workspace_files import (
    WorkspaceFileService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.adapters.storage.internal.application.jobs import JobService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import TurnCreate
from zeekagent.domain.working_copies import WorkingCopy


def copy_at(root):
    now = datetime.now(UTC)
    return WorkingCopy(
        id="copy_test",
        version=1,
        created_at=now,
        updated_at=now,
        workspace_id="workspace",
        session_id="session",
        root_path=str(root),
        kind="snapshot",
        base_snapshot_id="snapshot",
        status="ready",
        job_id="job",
    )


async def test_manifest_hints_are_bounded_data_and_never_expose_script_bodies(tmp_path):
    raw = json.dumps({"name": "demo", "scripts": {"test": "echo PRIVATE_COMMAND_VALUE"}}).encode()
    (tmp_path / "package.json").write_bytes(raw)
    (tmp_path / ".env").write_text("PRIVATE_CREDENTIAL_VALUE")
    reads = []

    async def authorize(name, arguments):
        reads.append((name, arguments["path"]))

    facts = await collect_brief(
        copy_at(tmp_path), "isolated", {"list_directory", "read_file"}, authorize
    )
    assert facts["execution_os"] == "linux" and facts["shell_default"] == "sh"
    assert facts["shell_working_directory"] == "/workspace"
    assert facts["command_forms"] == ["program_argv", "shell_script"]
    assert facts["shell_availability_probed"] is False
    assert facts["manifests"] == [
        {
            "path": "package.json",
            "digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
            "declared_name": "demo",
            "script_names": ["test"],
            "scripts_truncated": False,
        }
    ]
    assert "PRIVATE_" not in json.dumps(facts)
    assert {path for name, path in reads if name == "read_file"} == {"package.json"}


async def test_web_entry_titles_distinguish_candidates_without_source_or_script_bodies(tmp_path):
    (tmp_path / "index.html").write_text(
        "<html><head><title>Snake &amp; Arcade</title><script>PRIVATE_SCRIPT</script></head>"
        "<body>PRIVATE_BODY</body></html>",
        encoding="utf-8",
    )
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "index.html").write_text("<title>Target\n Tap</title>", encoding="utf-8")
    (candidate / "nested").mkdir()
    (candidate / "nested/index.html").write_text("<title>PRIVATE_DEEP</title>", encoding="utf-8")
    authorized = []

    async def authorize(name, arguments):
        authorized.append((name, arguments["path"]))

    facts = await collect_brief(
        copy_at(tmp_path), "trusted_local", {"list_directory", "read_file"}, authorize
    )
    entries = {entry["path"]: entry for entry in facts["root_entries"]}
    assert entries["index.html"]["index_title"] == "Snake & Arcade"
    assert entries["candidate"]["index_title"] == "Target Tap"
    assert "PRIVATE_" not in json.dumps(facts)
    assert authorized.count(("read_file", "candidate/index.html")) == 2
    assert not any("nested" in path for _, path in authorized)


@pytest.mark.parametrize("revoke_after_read", [False, True])
async def test_entry_title_denial_never_exposes_content(tmp_path, monkeypatch, revoke_after_read):
    from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles

    (tmp_path / "index.html").write_text("<title>PRIVATE_TITLE</title>", encoding="utf-8")
    read = ReadOnlyFiles.bytes
    opened = []
    checks = 0

    def observed(files, path, control):
        opened.append(path)
        return read(files, path, control)

    monkeypatch.setattr(ReadOnlyFiles, "bytes", observed)

    async def authorize(name, arguments):
        nonlocal checks
        if name == "read_file":
            checks += 1
            if not revoke_after_read or checks > 1:
                raise ServiceError(ErrorCode.PERMISSION_DENIED, "Denied", 403)

    facts = await collect_brief(
        copy_at(tmp_path), "trusted_local", {"list_directory", "read_file"}, authorize
    )
    assert "PRIVATE_TITLE" not in json.dumps(facts)
    assert opened == (["index.html"] if revoke_after_read else [])


@pytest.mark.parametrize("content", [b"x" * 17000, b"\xff\xfePRIVATE_BINARY"])
async def test_unreadable_entry_titles_are_omitted_without_hiding_project_inventory(
    tmp_path, content
):
    (tmp_path / "index.html").write_bytes(content)

    async def authorize(name, arguments):
        pass

    facts = await collect_brief(
        copy_at(tmp_path), "trusted_local", {"list_directory", "read_file"}, authorize
    )
    assert facts["root_entries"] == [{"path": "index.html", "kind": "file"}]
    assert "PRIVATE_BINARY" not in json.dumps(facts)


async def test_denied_manifest_is_not_read_or_reported_as_a_detected_configuration(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "PRIVATE_PROJECT_NAME"')

    async def authorize(name, arguments):
        if name == "read_file":
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "Denied", 403)

    facts = await collect_brief(
        copy_at(tmp_path), "trusted_local", {"list_directory", "read_file"}, authorize
    )
    assert facts["manifests"] == []
    assert facts["omissions"] == [
        {"path": "pyproject.toml", "reason": "unavailable_or_not_permitted"}
    ]
    assert "PRIVATE_PROJECT_NAME" not in json.dumps(facts)


async def test_root_read_denial_propagates_before_enumerating_project_files(tmp_path):
    async def authorize(name, arguments):
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Denied", 403)

    with pytest.raises(ServiceError) as error:
        await collect_brief(copy_at(tmp_path), "trusted_local", {"list_directory"}, authorize)
    assert error.value.status_code == 403


async def test_manifest_changes_have_new_source_digests_and_oversized_manifests_are_omitted(
    tmp_path,
):
    async def authorize(name, arguments):
        pass

    target = tmp_path / "pyproject.toml"
    target.write_text('[project]\nname = "first"')
    first = await collect_brief(
        copy_at(tmp_path), "trusted_local", {"list_directory", "read_file"}, authorize
    )
    target.write_text('[project]\nname = "second"')
    second = await collect_brief(
        copy_at(tmp_path), "trusted_local", {"list_directory", "read_file"}, authorize
    )
    assert first["manifests"][0]["digest"] != second["manifests"][0]["digest"]
    target.write_text("x" * 17000)
    third = await collect_brief(
        copy_at(tmp_path), "trusted_local", {"list_directory", "read_file"}, authorize
    )
    assert not third["manifests"] and third["omissions"]


async def test_optional_brief_fits_available_space_without_modifying_observed_facts(tmp_path):
    async def authorize(name, arguments):
        pass

    for index in range(32):
        (tmp_path / ("project_file_" + str(index) + "x" * 90)).write_text("")
    facts = await collect_brief(copy_at(tmp_path), "trusted_local", {"list_directory"}, authorize)
    original = json.dumps(facts, sort_keys=True)
    result = bounded_brief(facts, 500)
    assert result is not None
    assert result[1]["overview_shortened"] is True
    assert len(result[1]["root_entries"]) < 32
    assert json.dumps(facts, sort_keys=True) == original
    assert bounded_brief(facts, 10) is None


def test_greetings_are_lightweight_but_images_and_real_work_are_not():
    assert lightweight([HumanMessage("Hello!")])
    assert not lightweight([HumanMessage("Hello, fix the failing tests.")])
    assert not lightweight(
        [
            HumanMessage(
                content=[
                    {"type": "text", "text": "Hello"},
                    {"type": "image_url", "image_url": {"url": "https://example.test/image.png"}},
                ]
            )
        ]
    )


async def test_actual_model_context_records_the_exact_project_brief(execution, tmp_path):
    runs, driver, _, requests, path, config = execution
    config["settings"]["pipeline"] = {"intent": "off"}
    path.write_text(json.dumps(config))
    project = tmp_path / "project"
    session = await workspace_session(execution, project)
    resource = await ResourceService(runs.database).get_session(session)
    copies = WorkspaceFileService(
        runs.database,
        driver.settings,
        JobService(runs.database),
        ArtifactService(runs.database, driver.settings),
    )
    copy = await copies.get(resource.working_copy_id)
    (Path(copy.root_path) / "pyproject.toml").write_text(
        '[project]\nname = "observed-project"\n[tool.pytest.ini_options]\ntestpaths = ["tests"]'
    )
    entries = ["module_" + str(idx) + "_" + "x" * 85 for idx in range(24)]
    for entry in entries:
        (Path(copy.root_path) / entry).touch()
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Explain the project layout."}]}
        ),
        "project-layout",
    )
    run = await runs.get(accepted.body["run_id"])
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert "observed-project" in system_text(requests[-1])
    context = await ContextService(runs.database).get(session_id=session)
    brief = next(d.details for d in context.diagnostics if d.code == "project_brief")
    assert brief["snapshot"]["manifests"][0]["declared_name"] == "observed-project"
    assert set(entries) <= {item["path"] for item in brief["snapshot"]["root_entries"]}
    assert brief["block_digest"].startswith("sha256:")


async def test_permission_revoked_during_manifest_read_omits_the_observed_content(tmp_path):
    (tmp_path / "package.json").write_text('{"name":"REVOKED_PROJECT"}')
    count = 0

    async def authorize(name, arguments):
        nonlocal count
        if name == "read_file":
            count += 1
            if count == 2:
                raise ServiceError(ErrorCode.PERMISSION_DENIED, "Revoked", 403)

    facts = await collect_brief(
        copy_at(tmp_path), "trusted_local", {"list_directory", "read_file"}, authorize
    )
    assert count == 2
    assert not facts["manifests"] and facts["omissions"]
    assert "REVOKED_PROJECT" not in json.dumps(facts)


async def test_detached_workspace_brief_reports_its_own_changes(repository):
    original, root, _ = repository
    (root / "file.txt").write_text("Changed in copy")

    async def authorize(name, arguments):
        pass

    copy = copy_at(root).model_copy(update={"kind": "worktree"})
    facts = await collect_brief(copy, "trusted_local", {"list_directory", "git_status"}, authorize)
    assert facts["git_branch"] == "HEAD"
    assert facts["git_status"]["entries"] == [{"status": " M", "path": "file.txt"}]
    assert (original / "file.txt").read_text() == "first\n"


@pytest.mark.parametrize("packed", [False, True])
async def test_direct_workspace_brief_reports_the_existing_branch(repository, packed):
    from tests.persistence.test_workspace_capture import native

    original, _, _ = repository
    if packed:
        native(original, "pack-refs", "--all", "--prune")

    async def authorize(name, arguments):
        pass

    copy = copy_at(original).model_copy(update={"kind": "worktree", "storage_mode": "workspace"})
    facts = await collect_brief(copy, "trusted_local", {"list_directory", "git_status"}, authorize)
    assert facts["git_branch"] == native(original, "branch", "--show-current").decode().strip()
    assert facts["storage_mode"] == "workspace"
    assert facts["git_status"]["scope"] == "workspace"
