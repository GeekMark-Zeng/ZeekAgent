"""Transfer a stopped native owner offline using only loopback provider fixtures."""

import base64
import hashlib
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
from contextlib import closing, contextmanager

import pytest

from tests.compatibility import native_service
from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_files import _scope_request
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("ZEEK_NATIVE_HTTP") != "1",
    reason="Build the native service and maintenance CLI first.",
)


class Transfer:
    def __init__(self, root):
        self.source = root / "state"
        self.target = root / "state.recovered"
        self.backup = root / "sealed"
        self.key = "ZEEK_BACKUP_NATIVE_CONTINUATION"
        self.env = {
            **os.environ,
            self.key: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
        }
        self.requests = []

    def command(self, name, *args, rejected=False):
        step = subprocess.run(
            [native_service.BIN / "zeekagent-migrate.exe", name, *args],
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
        if rejected:
            assert step.returncode != 0
            return None
        assert step.returncode == 0, step.stderr
        return json.loads(step.stdout)

    def copy(self):
        saved = self.command(
            "backup", "--source", self.source, "--target", self.backup, "--key-env", self.key
        )
        self.original = hashlib.sha256((self.source / "native.sqlite3").read_bytes()).digest()
        self.review = self.command(
            "restore",
            "--backup",
            self.backup,
            "--backup-sha256",
            saved["backup_sha256"],
            "--target",
            self.target,
            "--key-env",
            self.key,
        )
        assert self.review["stage"] == "review"
        assert "unfinished_execution" in self.review["review"]["blockers"]

    def options(self):
        return ["--target", self.target, "--review-sha256", self.review["review_sha256"]]

    def prepare(self, rejected=False, *, pending=None, remaining=False):
        pending = pending or self.before
        item = self.command(
            "prepare-resume",
            *self.options(),
            "--source",
            self.source,
            "--operator",
            "offline-test",
            "--session-id",
            pending["session_id"],
            "--run-id",
            pending["id"],
            rejected=rejected,
        )
        if item is not None:
            assert item["stage"] == "review"
            problems = ["source_ownership"]
            if remaining:
                problems.append("unfinished_execution")
            assert item["review"]["blockers"] == problems
            assert item["review_sha256"] != self.review["review_sha256"]
            self.review = item

    def activate(self, rejected=False):
        return self.command("activate", *self.options(), "--source", self.source, rejected=rejected)


@contextmanager
def frozen(tmp_path, status="waiting_input", *, sessions=1, project=None, source=None):
    sample = Transfer(tmp_path)
    if source is not None:
        sample.source = source
        sample.target = source.with_name(source.name + ".recovered")

    def respond(body):
        if scope := _scope_request(body):
            return scope
        sample.requests.append(body)
        if status == "paused" and len(sample.requests) <= 3:
            return response(
                tool="search_tools", query="unknown", load=True, name=f"c{len(sample.requests)}"
            )
        if status == "waiting_input" and len(sample.requests) <= sessions:
            return response(tool="ask_user", prompt="Which region?")
        if status == "waiting_approval":
            if len(sample.requests) == 1:
                return response(tool="search_tools", query="web_fetch", load=True, name="discover")
            if len(sample.requests) == 2:
                return response(tool="web_fetch", url=endpoint, allow_private=True, name="inspect")
        return response("Done.")

    chat = route(respond)

    def serve(method, path, data):
        if method == "GET":
            assert path == "/v1"
            return 200, b"One reviewed request", "text/plain"
        return chat(method, path, data)

    with local_model(serve) as (endpoint, observed):
        sample.observed = observed
        with native_client(sample.source) as client:
            provider(client, endpoint, tools=True)
            sample.pending = []
            for _ in range(sessions):
                first = begin(
                    client,
                    "Ask me which region.",
                    project,
                    harness_mode="sim" if status == "paused" else "standard",
                )
                current = resource(client, run_path(first), FINAL)
                assert current["status"] == status
                sample.pending.append(current)
                title = resource(client, f"/jobs/{first['title_job_id']}", FINAL)
                assert title["status"] == "succeeded"
            sample.before = sample.pending[0]
            sample.path = "/runs/" + sample.before["id"]
            if status == "waiting_input":
                (sample.question,) = resource(client, sample.path + "/questions")["items"]
            if status == "waiting_approval":
                (sample.approval,) = resource(client, sample.path + "/snapshot")["approvals"]
        sample.copy()
        yield sample


def test_an_unanswered_question_requires_a_new_explicit_answer_and_one_owner(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "source.txt").write_text("Private workspace", encoding="ascii")
    with frozen(tmp_path, project=project) as sample:
        sample.command("activate", *sample.options(), rejected=True)
        sample.prepare()
        sample.command("activate", *sample.options(), rejected=True)
        sample.prepare(rejected=True)
        assert sample.activate()["stage"] == "activated"
        assert (
            hashlib.sha256((sample.source / "native.sqlite3").read_bytes()).digest()
            == sample.original
        )
        assert (sample.source / "restore.pending.json").is_file()
        sample.command(
            "backup",
            "--source",
            sample.source,
            "--target",
            tmp_path / "blocked",
            "--key-env",
            sample.key,
            rejected=True,
        )
        with native_client(sample.target) as client:
            current = resource(client, sample.path)
            assert current["status"] == "waiting_input"
            assert current["version"] > sample.before["version"]
            assert current["checkpoint_ref"] != sample.before["checkpoint_ref"]
            assert len(sample.requests) == 1
            (question,) = resource(client, sample.path + "/questions")["items"]
            assert question["prompt"] == sample.question["prompt"]
            payload = {
                "kind": "answer",
                "question_id": question["id"],
                "expected_generation": current["generation"],
                "input": {"content_blocks": [{"type": "text", "text": "Central"}]},
            }
            post(
                client,
                sample.path + "/inputs",
                payload,
                status=202,
                headers={"If-Match": f'"{current["version"]}"'},
            )
            done = resource(
                client, sample.path, ("succeeded", "failed", "recovery_required", "paused")
            )
            assert done["status"] == "succeeded", done.get("reason")
            assert len(sample.requests) == 2
            assert "Central" in str(sample.requests[-1]["messages"][-1]["content"])
            assert len(resource(client, sample.path + "/invocations")["items"]) == 1
            session = resource(client, "/sessions/" + current["session_id"])
            assert session["permission_level"] == "workspace_readonly"
            assert (project / "source.txt").read_text(encoding="ascii") == "Private workspace"


def test_switching_the_workspace_after_review_cannot_redirect_the_pending_run(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    with frozen(tmp_path, project=project) as sample:
        sample.prepare()
        project.rename(tmp_path / "previous")
        project.mkdir()
        sample.activate(rejected=True)
        assert sample.command("status", "--target", sample.target)["stage"] == "review"
        assert not (sample.source / "restore.pending.json").exists()


def test_a_verified_pause_stays_idle_until_the_new_checkpoint_is_resumed(tmp_path):
    with frozen(tmp_path, "paused") as sample:
        sample.prepare()
        sample.activate()
        with native_client(sample.target) as client:
            current = resource(client, sample.path)
            assert current["status"] == "paused"
            assert len(sample.requests) == 3
            post(
                client,
                sample.path + "/resume",
                {
                    "expected_version": current["version"],
                    "expected_generation": current["generation"],
                    "checkpoint_ref": current["checkpoint_ref"],
                    "action": "continue",
                },
                status=202,
                headers={"If-Match": f'"{current["version"]}"'},
            )
            done = resource(client, sample.path, ("succeeded", "failed", "recovery_required"))
            assert done["status"] == "succeeded", done.get("reason")
            assert len(sample.requests) == 4


def test_an_advanced_source_never_loses_a_new_answer(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        with native_client(sample.source) as client:
            post(
                client,
                sample.path + "/inputs",
                {
                    "kind": "answer",
                    "question_id": sample.question["id"],
                    "expected_generation": sample.before["generation"],
                    "input": {"content_blocks": [{"type": "text", "text": "West"}]},
                },
                status=202,
                headers={"If-Match": f'"{sample.before["version"]}"'},
            )
            assert resource(client, sample.path, ("succeeded", "failed"))["status"] == "succeeded"
        sample.activate(rejected=True)
        assert not (sample.source / "restore.pending.json").exists()
        assert sample.command("status", "--target", sample.target)["stage"] == "review"
        assert len(sample.requests) == 2


def test_an_unavailable_source_preserves_read_only_history_without_reviving_work(tmp_path):
    with frozen(tmp_path) as sample:
        sample.source.rename(tmp_path / "preserved")
        sample.prepare(rejected=True)
        sample.activate(rejected=True)
        result = sample.command("verify-profile", *sample.options(), "--views")
        assert result["views"]["sessions"] == 1
        assert result["views"]["checkpoints"] > 0
        assert not sample.source.exists()
        assert len(sample.requests) == 1


@pytest.mark.parametrize("choice", ["reject", "approve"])
def test_a_pending_action_needs_a_fresh_one_time_decision_after_restoration(tmp_path, choice):
    with frozen(tmp_path, "waiting_approval") as sample:
        sample.prepare()
        sample.activate()
        with native_client(sample.target) as client:
            current = resource(client, sample.path)
            assert current["status"] == "waiting_approval"
            path = "/approvals/" + sample.approval["id"]
            approval = resource(client, path)
            assert approval["version"] > sample.approval["version"]
            assert approval["allowed_grant_scopes"] == ["none"]
            assert approval["action_digest"] == sample.approval["action_digest"]
            assert len(sample.requests) == 2

            def decision(version):
                return client.post(
                    "/api/v1" + path + "/decisions",
                    headers={"If-Match": f'"{version}"', "Idempotency-Key": f"decision-{version}"},
                    json={
                        "decision": choice,
                        "action_digest": approval["action_digest"],
                        "expected_version": version,
                        "grant_scope": "none",
                    },
                )

            assert decision(sample.approval["version"]).status_code == 412
            assert decision(approval["version"]).status_code == 200
            done = resource(client, sample.path, ("succeeded", "failed", "recovery_required"))
            assert done["status"] == "succeeded", done.get("reason")
            assert len(sample.requests) == 3
            gets = [path for method, path, _ in sample.observed if method == "GET"]
            assert gets == (["/v1"] if choice == "approve" else [])
            if choice == "approve":
                assert "One reviewed request" in str(sample.requests[-1]["messages"][-1])


def test_each_unfinished_owner_requires_its_own_independent_handoff(tmp_path):
    with frozen(tmp_path, sessions=2) as sample:
        first, second = sample.pending
        sample.prepare(remaining=True)
        sample.activate(rejected=True)
        sample.prepare(rejected=True, pending={**first, "session_id": second["session_id"]})
        sample.prepare(rejected=True, pending=first)
        sample.prepare(pending=second)
        summary = sample.command("verify-profile", *sample.options(), "--views")
        assert summary["views"]["runs"] == 2
        sample.activate()
        with native_client(sample.target) as client:
            for run in sample.pending:
                assert resource(client, "/runs/" + run["id"])["status"] == "waiting_input"
            assert len(sample.requests) == 2


def test_retired_source_cannot_be_registered_as_a_working_directory(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        with native_client(sample.target) as client:
            response = client.post(
                "/api/v1/workspaces",
                headers={"Idempotency-Key": "register-retired-root"},
                json={"root_path": str(sample.source)},
            )
            assert response.status_code == 403, response.status_code


def test_a_restored_owner_can_create_a_new_project_outside_the_retired_source(tmp_path):
    from tests.compatibility.test_native_coordination import configure
    from tests.compatibility.test_native_workspace_registration import entry, job, submit

    project = tmp_path / "fresh"
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        with native_client(sample.target) as client:
            epoch = configure(client, enabled=True)
            item = submit(client, epoch, f'Create an empty workspace at "{project}".')
            created = job(client, entry(client, item)["job_id"])
            assert created["outcome"] == "created" and project.is_dir()
            assert resource(client, sample.path)["status"] == "waiting_input"
            assert len(sample.requests) == 1


def test_an_identical_replacement_source_does_not_own_the_original_run(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        preserved = tmp_path / "other"
        sample.source.rename(preserved)
        shutil.copytree(preserved, sample.source)
        sample.activate(rejected=True)
        assert sample.command("status", "--target", sample.target)["stage"] == "review"
        assert not (sample.source / "restore.pending.json").exists()
        assert len(sample.requests) == 1


def test_changing_a_backup_identity_and_rehashing_cannot_relabel_the_encrypted_data(tmp_path):
    with frozen(tmp_path) as sample:
        header = sample.backup / "backup.json"
        data = json.loads(header.read_bytes())
        assert len(data["source_identity"]) == 64
        data["source_identity"] = "a" * 64
        raw = json.dumps(data, separators=(",", ":")).encode()
        header.write_bytes(raw)
        output = tmp_path / "other.recovered"
        sample.command(
            "restore",
            "--backup",
            sample.backup,
            "--backup-sha256",
            hashlib.sha256(raw).hexdigest(),
            "--target",
            output,
            "--key-env",
            sample.key,
            rejected=True,
        )
        assert not output.exists()


def _assert_start_rejected(directory):
    nonce = secrets.token_hex(16)
    process = subprocess.run(
        [
            native_service.BIN / "zeekagent-server.exe",
            "--data-dir",
            directory,
            "--port",
            "0",
            "--nonce",
            nonce,
        ],
        input=f"browser_pair {secrets.token_hex(32)}\nshutdown\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
    )
    assert process.returncode != 0
    kind, message = process.stdout.strip().split(" ", 1)
    assert kind == "STUDIO_CORE_ERROR"
    assert json.loads(message)["nonce"] == nonce


def test_a_damaged_owner_marker_prevents_both_writers_from_starting(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        _assert_start_rejected(sample.source)
        guard = sample.source / "restore.pending.json"
        guard.write_text("incomplete", encoding="ascii")
        _assert_start_rejected(sample.target)
        _assert_start_rejected(sample.source)
        assert guard.read_text(encoding="ascii") == "incomplete"
        assert len(sample.requests) == 1


@pytest.mark.parametrize("change", ["timestamp", "size", "wal"])
def test_an_in_place_change_to_the_retired_database_stops_startup(tmp_path, change):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        original = sample.source / "native.sqlite3"
        before = original.stat()
        if change == "wal":
            (sample.source / "native.sqlite3-wal").write_bytes(b"pending")
        elif change == "size":
            with original.open("ab") as out:
                out.write(b"unexpected")
            os.utime(original, ns=(before.st_atime_ns, before.st_mtime_ns))
        else:
            os.utime(original, ns=(before.st_atime_ns, before.st_mtime_ns + 5_000_000_000))
        assert original.stat().st_ino == before.st_ino
        _assert_start_rejected(sample.target)
        assert len(sample.requests) == 1


def test_an_open_original_cannot_be_retired_while_a_service_owns_it(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        with native_client(sample.source) as original:
            sample.activate(rejected=True)
            assert resource(original, sample.path)["status"] == "waiting_input"
            assert not (sample.source / "restore.pending.json").exists()
            assert sample.command("status", "--target", sample.target)["stage"] == "review"


def test_a_missing_ancestor_fence_cannot_authorize_another_pending_writer(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        other = Transfer(tmp_path)
        other.source = sample.target
        other.target = tmp_path / "state.recovered.recovered"
        other.backup = tmp_path / "second-backup"
        other.before = sample.before
        other.copy()
        guard = sample.source / "restore.pending.json"
        preserved = tmp_path / "preserved.json"
        guard.rename(preserved)
        other.prepare(rejected=True)
        assert (
            other.command("verify-profile", *other.options(), "--views")["views"]["sessions"] == 1
        )
        other.activate(rejected=True)
        preserved.rename(guard)
        with native_client(sample.target) as client:
            assert resource(client, sample.path)["status"] == "waiting_input"
            assert len(sample.requests) == 1


def test_an_interrupted_commit_reuses_only_the_same_owner_marker(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        # Hold a read snapshot in the rollback journal. The activation can
        # reserve the writer and fence the source, but cannot commit.
        location = (sample.target / "native.sqlite3").as_uri() + "?mode=ro"
        with closing(sqlite3.connect(location, uri=True)) as reader:
            reader.execute("BEGIN")
            assert reader.execute("SELECT count(*) FROM zeek_runs").fetchone() == (1,)
            sample.activate(rejected=True)
            marker = (sample.source / "restore.pending.json").read_bytes()

        assert sample.command("status", "--target", sample.target)["stage"] == "review"
        _assert_start_rejected(sample.source)
        _assert_start_rejected(sample.target)
        assert sample.activate()["stage"] == "activated"
        assert (sample.source / "restore.pending.json").read_bytes() == marker
        assert len(sample.requests) == 1
