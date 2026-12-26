"""Run declared workspace commands in the real offline Windows process broker."""

import os
import sqlite3
import stat
from contextlib import closing

import pytest

from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_acceptance import reviewer
from tests.compatibility.test_native_coordination import wait_for
from tests.compatibility.test_native_files import _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path
from tests.compatibility.test_native_shell_scope import shell

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1" or os.name != "nt",
    reason="Requires Windows process isolation and the native service.",
)


def command(script, writes, **options):
    return {"program": "node", "argv": ["-e", script], "write_paths": writes, **options}


def observation(case):
    final = resource(case.client, case.path, FINAL, seconds=30)
    assert final["status"] in ("succeeded", "failed"), (final["status"], final.get("reason"))
    if final["status"] == "failed":
        assert "Verification" in final["reason"], final.get("reason")
    return _tool_messages(case.requests[-1])[-1]


@pytest.mark.parametrize("publish", [False, True])
def test_shell_can_change_its_private_copy_and_publishes_only_explicit_files(tmp_path, publish):
    project = tmp_path / "project"
    project.mkdir()
    target = project / "file.txt"
    target.write_bytes(b"before")
    writes = ["file.txt"] if publish else []
    script = """
        const fs = require("node:fs");
        console.log(fs.readFileSync("file.txt", "utf8"));
        fs.writeFileSync("file.txt", "generated");
    """
    if not publish:
        script += 'fs.writeFileSync("scratch.log", "discarded");'
    with shell(tmp_path, command(script, writes)) as case:
        result = observation(case)
        assert result.get("execution_scope") == "command_snapshot", result
        assert result["exit_code"] == 0 and "before" in result["stdout"], result.get("stderr")
        assert result["published_paths"] == writes
        assert result["input_snapshot_id"] and result["input_snapshot_digest"].startswith("sha256:")
        assert target.read_bytes() == (b"generated" if publish else b"before")
        assert not (project / "scratch.log").exists()
        assert resource(case.client, case.path + "/changes")["total"] == int(publish)


@pytest.mark.parametrize(
    "extra",
    [
        'fs.writeFileSync("unexpected.txt", "not declared")',
        'fs.mkdirSync("unexpected")',
        'fs.mkdirSync(".zeek"); fs.writeFileSync(".zeek/generated", "hidden")',
    ],
)
def test_an_undeclared_difference_prevents_every_live_write(tmp_path, extra):
    project = tmp_path / "project"
    project.mkdir()
    output = project / "declared.txt"
    output.write_bytes(b"initial")
    script = 'const fs=require("node:fs"); fs.writeFileSync("declared.txt","changed");' + extra
    with shell(tmp_path, command(script, ["declared.txt"])) as case:
        result = observation(case)
        assert output.read_bytes() == b"initial", result
        assert result["published_paths"] == []
        assert "error" in result or result["exit_code"] != 0
        assert not (project / "unexpected.txt").exists()
        assert not (project / "unexpected").exists()
        assert resource(case.client, case.path + "/changes")["total"] == 0


def test_private_failure_preserves_observations_but_leaves_the_project_unchanged(tmp_path):
    script = """
        require("node:fs").writeFileSync("declared.txt","not published");
        console.error("controlled failure");
        process.exitCode = 17;
    """
    with shell(tmp_path, command(script, ["declared.txt"])) as case:
        result = observation(case)
        assert result["exit_code"] == 17 and "controlled failure" in result["stderr"]
        assert result["published_paths"] == []
        assert not (case.project / "declared.txt").exists()


def test_explicit_ignored_output_includes_only_its_authorized_initial_content(tmp_path):
    cache = tmp_path / "project" / ".cache"
    cache.mkdir(parents=True)
    (cache / "source.txt").write_bytes(b"initial")
    (cache / "other.txt").write_bytes(b"private")
    script = """
        const fs = require("node:fs");
        if (fs.existsSync(".cache/other.txt")) throw Error("sibling must remain excluded");
        fs.appendFileSync(".cache/source.txt", " change");
    """
    with shell(tmp_path, command(script, [".cache/source.txt"])) as case:
        result = observation(case)
        assert (cache / "source.txt").read_bytes() == b"initial change", result
        assert result["published_paths"] == [".cache/source.txt"]
        assert (cache / "other.txt").read_bytes() == b"private"


def test_one_command_can_create_multiple_siblings_and_delete_a_declared_file(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "old.txt").write_bytes(b"previous")
    script = """
        const fs = require("node:fs");
        fs.mkdirSync("nested/out", { recursive: true });
        fs.writeFileSync("nested/out/first.bin", Buffer.from([0,255,1]));
        fs.writeFileSync("nested/out/second.txt", "new");
        fs.unlinkSync("old.txt");
    """
    writes = ["nested/out/first.bin", "nested/out/second.txt", "old.txt"]
    with shell(tmp_path, command(script, writes)) as case:
        result = observation(case)
        assert result["published_paths"] == writes, result
        assert (project / writes[0]).read_bytes() == b"\x00\xff\x01"
        assert (project / writes[1]).read_bytes() == b"new"
        assert not (project / writes[2]).exists()
        changes = resource(case.client, case.path + "/changes")
        assert sorted(item["path"] for item in changes["files"]) == writes
        barrier = resource(case.client, "/operations/" + result["publication_operation_id"])
        assert barrier["status"] == "succeeded"
        assert barrier["normalized_action"]["source_operation_id"] == result["operation_id"]


@pytest.mark.parametrize("kind", ["conflict", "steer"])
def test_late_conflict_or_steering_blocks_all_file_publication(tmp_path, kind):
    project = tmp_path / "project"
    project.mkdir()
    target = project / "last.txt"
    target.write_bytes(b"before")
    script = """
        const fs = require("node:fs");
        fs.writeFileSync("first.txt","first output");
        fs.writeFileSync("last.txt","last output");
        setTimeout(() => console.log("complete"), 2000);
    """
    with shell(tmp_path, command(script, ["first.txt", "last.txt"])) as case:
        wait_for(case.client, case.path + "/processes", lambda data: bool(data["items"]))
        if kind == "conflict":
            target.write_bytes(b"independent")
        else:
            run = resource(case.client, case.path)
            post(
                case.client,
                case.path + "/inputs",
                {
                    "kind": "steer",
                    "expected_generation": run["generation"],
                    "input": {"content_blocks": [{"type": "text", "text": "Do not change files."}]},
                },
                status=202,
                headers={"If-Match": f'"{run["version"]}"'},
            )
        result = observation(case)
        assert not (project / "first.txt").exists(), result
        assert target.read_bytes() == (b"independent" if kind == "conflict" else b"before")
        assert resource(case.client, case.path + "/changes")["total"] == 0


@pytest.mark.parametrize(
    "arguments",
    [
        command("console.log(1)", ["*.txt"]),
        command("console.log(1)", ["a.txt", "A.txt"]),
        command("console.log(1)", ["../file"]),
        command("console.log(1)", ["a", "a/file"]),
        command("console.log(1)", [], input_paths=["missing.txt"]),
        {"program": "node", "argv": ["missing.cjs"], "write_paths": []},
        command(
            "console.log(1)", [], sandbox_permissions="require_escalated", justification="test"
        ),
    ],
)
def test_invalid_or_incomplete_inputs_never_start_a_process(tmp_path, arguments):
    with shell(tmp_path, arguments) as case:
        assert "error" in observation(case)
        assert not resource(case.client, case.path + "/processes")["items"]


def test_an_intersected_scope_permits_only_its_declared_output(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    first = project / "first.txt"
    first.write_bytes(b"original")
    prompt = "Only modify first.txt."
    calls = []

    def reply(body):
        tools = {item["function"]["name"] for item in body.get("tools", [])}
        if "resolve_task_scope" in tools:
            return response(
                tool="resolve_task_scope",
                action="restrict",
                evidence=prompt,
                write_scope={
                    "allow": [{"kind": "file", "path": "first.txt", "operations": ["write"]}],
                    "deny": [],
                },
                release_ids=[],
                question="",
            )
        if reviewer(body):
            return response(tool="report_missing_evidence", reason="No independent evidence.")
        if "run_shell" not in tools:
            return response(tool="search_tools", query="run_shell", load=True, name="select")
        calls.append(body)
        if len(calls) <= 2:
            name = "other.txt" if len(calls) == 1 else "first.txt"
            script = f'require("node:fs").writeFileSync("{name}", "published")'
            return response(tool="run_shell", name=name, **command(script, [name]))
        return response("Recorded.")

    with local_model(route(reply)) as (endpoint, _), native_client(tmp_path / "profile") as client:
        provider(client, endpoint, tools=True)
        session = begin(
            client, prompt, project, permission_level="workspace_full", harness_mode="standard"
        )
        path = run_path(session)
        final = resource(client, path, FINAL, seconds=30)
        assert len(calls) == 3, (final["status"], final.get("reason"))
        denied, confirmed = _tool_messages(calls[-1])[-2:]
        assert "error" in denied
        assert confirmed.get("published_paths") == ["first.txt"], confirmed
        assert not (project / "other.txt").exists()
        assert first.read_bytes() == b"published"
        assert len(resource(client, path + "/processes")["items"]) == 1


def test_loss_of_the_second_write_registration_quarantines_the_partial_batch_across_restart(
    tmp_path,
):
    # Inject a database error only in this fixture's second file operation.
    # The first effect uses the ordinary process broker and mutation journal.
    database = tmp_path / "profile" / "native.sqlite3"

    def interrupt():
        assert database.is_file()
        with closing(sqlite3.connect(database)) as db, db:
            db.execute(
                """CREATE TRIGGER interrupt_second_file BEFORE INSERT ON zeek_operations
                WHEN json_extract(NEW.snapshot_json,'$.target.command_publication_id') IS NOT NULL
                  AND json_extract(NEW.snapshot_json,'$.target.path')='last.txt'
                BEGIN SELECT RAISE(ABORT,'Fixture interrupted the next file'); END"""
            )

    script = """
        const fs = require("node:fs");
        fs.writeFileSync("first.txt", "first");
        fs.writeFileSync("last.txt", "last");
    """
    with shell(tmp_path, command(script, ["first.txt", "last.txt"]), setup=interrupt) as case:
        run = resource(case.client, case.path, FINAL, seconds=30)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("DROP TRIGGER interrupt_second_file")
        assert run["status"] == "recovery_required", (run["status"], run.get("reason"))
        first = case.project / "first.txt"
        assert first.read_bytes() == b"first" and not (case.project / "last.txt").exists()
        first.write_bytes(b"independent edit")
        case.restart()
        restored = resource(case.client, case.path)
        assert restored["status"] == "recovery_required"
        unknown = [
            op
            for op in resource(case.client, case.path + "/operations")["items"]
            if op["status"] == "unknown"
        ]
        assert {op["normalized_action"]["tool"] for op in unknown} == {
            "apply_command_changes",
            "run_command",
        }
        post(
            case.client,
            case.path + "/resume",
            {
                "action": "continue",
                "expected_generation": restored["generation"],
                "expected_version": restored["version"],
                "checkpoint_ref": restored["checkpoint_ref"],
            },
            headers={"If-Match": f'"{restored["version"]}"'},
            status=409,
        )
        assert (
            first.read_bytes() == b"independent edit" and not (case.project / "last.txt").exists()
        )
        assert len(resource(case.client, case.path + "/processes")["items"]) == 1


def test_a_private_command_cannot_read_service_exclusions_as_declared_outputs(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / ".env").write_bytes(b"Synthetic ignored text.")
    args = command('console.log(require("node:fs").readFileSync(".env","utf8"))', [".env"])
    with shell(tmp_path, args) as case:
        assert "error" in observation(case)
        assert not resource(case.client, case.path + "/processes")["items"]
        assert "Synthetic ignored text." not in str(case.requests)


def test_unwritable_last_destination_blocks_the_first_publication(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    first, last = project / "first.txt", project / "last.txt"
    first.write_bytes(b"before")
    last.write_bytes(b"protected")
    last.chmod(stat.S_IREAD)
    script = """
        const fs = require("node:fs");
        fs.writeFileSync("first.txt", "first");
        fs.writeFileSync("last.txt", "last");
    """
    try:
        with shell(tmp_path, command(script, ["first.txt", "last.txt"])) as case:
            final = resource(case.client, case.path, FINAL, seconds=30)
            assert first.read_bytes() == b"before", final["status"]
            assert last.read_bytes() == b"protected"
            assert observation(case)["published_paths"] == []
    finally:
        last.chmod(stat.S_IWRITE)
