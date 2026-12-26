"""An activated owner can hand off native work without releasing any predecessor."""

import hashlib
import json
import os
import sqlite3
from contextlib import closing

import pytest

from tests.compatibility.native_service import native_client, post, resource
from tests.compatibility.rust_history.test_native_resume import (
    Transfer,
    _assert_start_rejected,
    frozen,
)
from tests.compatibility.rust_history.test_native_resume import (
    pytestmark as native_only,
)
from tests.compatibility.rust_history.test_server_cutover import exercise

pytestmark = native_only


def follow_up(root, original, name="next"):
    step = Transfer(root)
    step.source = original.target
    step.target = original.target.with_name(original.target.name + ".recovered")
    step.backup = root / name
    step.before = original.before
    step.copy()
    return step


def imported(root, *, complete):
    exercise(root)
    target = root / "synthetic" / "core-dev.native"
    owner = Transfer(root)
    state = owner.command("cutover-status", "--target", target)
    if complete:
        state = owner.command(
            "cutover-complete",
            "--target",
            target,
            "--binding-sha256",
            state["binding_sha256"],
        )
        assert state["log"][-1]["reason"] == "observation_complete"
    return target


def answer(target, sample):
    with native_client(target) as client:
        current = resource(client, sample.path)
        assert current["status"] == "waiting_input"
        assert len(sample.requests) == 1
        post(
            client,
            sample.path + "/inputs",
            {
                "kind": "answer",
                "question_id": sample.question["id"],
                "expected_generation": current["generation"],
                "input": {"content_blocks": [{"type": "text", "text": "Central"}]},
            },
            status=202,
            headers={"If-Match": f'"{current["version"]}"'},
        )
        assert (
            resource(client, sample.path, ("succeeded", "failed", "recovery_required"))["status"]
            == "succeeded"
        )
        assert len(sample.requests) == 2


def test_a_new_native_question_after_completed_cutover_has_one_live_owner(tmp_path):
    source = imported(tmp_path, complete=True)
    with frozen(tmp_path, source=source) as sample:
        sample.prepare()
        sample.activate()
        _assert_start_rejected(source)
        _assert_start_rejected(source.with_suffix(""))
        answer(sample.target, sample)


def test_an_activated_successor_can_pass_the_same_unanswered_question_to_the_next_generation(
    tmp_path,
):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        step = follow_up(tmp_path, sample)
        step.prepare()
        step.activate()
        _assert_start_rejected(sample.source)
        _assert_start_rejected(sample.target)
        with native_client(step.target) as client:
            assert resource(client, sample.path)["status"] == "waiting_input"
            assert len(sample.requests) == 1
        answer(step.target, sample)


@pytest.mark.parametrize("choice", ["reject", "approve"])
def test_each_handoff_requires_its_own_unspent_approval_version(tmp_path, choice):
    with frozen(tmp_path, "waiting_approval") as sample:
        sample.prepare()
        sample.activate()
        path = "/approvals/" + sample.approval["id"]
        with native_client(sample.target) as client:
            renewed = resource(client, path)
        step = follow_up(tmp_path, sample)
        step.prepare()
        step.activate()
        with native_client(step.target) as client:
            item = resource(client, path)
            assert item["version"] > renewed["version"] > sample.approval["version"]
            assert item["allowed_grant_scopes"] == ["none"]

            def decide(version):
                return client.post(
                    "/api/v1" + path + "/decisions",
                    headers={"If-Match": f'"{version}"', "Idempotency-Key": f"decide-{version}"},
                    json={
                        "decision": choice,
                        "expected_version": version,
                        "grant_scope": "none",
                        "action_digest": item["action_digest"],
                    },
                )

            for prior in (sample.approval, renewed):
                assert decide(prior["version"]).status_code == 412
            assert not [m for m, _, _ in sample.observed if m == "GET"]
            assert decide(item["version"]).status_code == 200
            assert (
                resource(client, sample.path, ("succeeded", "failed", "recovery_required"))[
                    "status"
                ]
                == "succeeded"
            )
            assert [p for m, p, _ in sample.observed if m == "GET"] == (
                ["/v1"] if choice == "approve" else []
            )


def test_open_observation_never_authorizes_a_pending_backup_writer(tmp_path):
    source = imported(tmp_path, complete=False)
    with frozen(tmp_path, source=source) as sample:
        sample.prepare(rejected=True)
        sample.activate(rejected=True)
        sample.command("activate", *sample.options(), rejected=True)
        assert not (sample.source / "restore.pending.json").exists()
        assert (source.with_suffix("") / "restore.pending.json").is_file()
        assert len(sample.requests) == 1


def test_the_imported_owner_guard_is_still_required_after_a_native_transfer(tmp_path):
    source = imported(tmp_path, complete=True)
    with frozen(tmp_path, source=source) as sample:
        sample.prepare()
        sample.activate()
        first = source.with_suffix("") / "restore.pending.json"
        first.rename(tmp_path / "preserved.json")
        _assert_start_rejected(sample.target)
        assert (sample.source / "restore.pending.json").is_file()
        assert len(sample.requests) == 1


def restore_finished(initial):
    saved = initial.command(
        "backup", "--source", initial.source, "--target", initial.backup, "--key-env", initial.key
    )
    initial.review = initial.command(
        "restore",
        "--backup",
        initial.backup,
        "--backup-sha256",
        saved["backup_sha256"],
        "--target",
        initial.target,
        "--key-env",
        initial.key,
    )


def test_a_backup_of_terminal_runs_cannot_bypass_unfinished_observation(tmp_path):
    sample = Transfer(tmp_path)
    sample.source = imported(tmp_path, complete=False)
    restore_finished(sample)
    sample.command("activate", *sample.options(), rejected=True)
    assert sample.review["review"]["blockers"] == ["incomplete_cutover"]
    assert sample.command("verify-profile", *sample.options(), "--views")["views"]["sessions"] == 1
    assert (sample.source.with_suffix("") / "restore.pending.json").is_file()


def test_terminal_history_after_observation_retains_independent_restoration(tmp_path):
    sample = Transfer(tmp_path)
    sample.source = imported(tmp_path, complete=True)
    restore_finished(sample)
    assert sample.review["review"]["blockers"] == []
    restored = sample.command("activate", *sample.options())
    assert restored["stage"] == "activated"
    with native_client(sample.target) as client:
        assert len(resource(client, "/sessions")["items"]) == 1


def test_new_native_work_in_an_activated_independent_restore_can_be_transferred(tmp_path):
    initial = Transfer(tmp_path)
    initial.backup = tmp_path / "original-backup"
    with native_client(initial.source) as client:
        assert resource(client, "/health")["storage"] == "ready"
    restore_finished(initial)
    assert initial.review["review"]["blockers"] == []
    initial.command("activate", *initial.options())
    with frozen(tmp_path, source=initial.target) as sample:
        sample.prepare()
        sample.activate()
        _assert_start_rejected(initial.target)
        answer(sample.target, sample)


def test_unsettled_effects_remain_in_review_across_a_second_restore(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        with closing(sqlite3.connect(sample.target / "native.sqlite3")) as db, db:
            db.execute("""
                INSERT INTO zeek_operations(id,version,created_at,updated_at,owner_key,
                    logical_key,run_id,generation,status,snapshot_json)
                SELECT 'unconfirmed',1,created_at,updated_at,'run:'||id,'unconfirmed',id,
                    generation,'unknown',json_object('id','unconfirmed','status','unknown',
                    'generation',generation,'run_id',id)
                FROM zeek_runs LIMIT 1
            """)
        step = follow_up(tmp_path, sample)
        assert "unsettled_effects" in step.review["review"]["blockers"]
        step.prepare(rejected=True)
        step.activate(rejected=True)
        assert not (step.source / "restore.pending.json").exists()
        assert len(sample.requests) == 1


@pytest.mark.parametrize("fault", ["marker", "replacement", "journal", "stamp"])
def test_startup_needs_every_retired_ancestor_unchanged(tmp_path, fault):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        step = follow_up(tmp_path, sample)
        step.prepare()
        step.activate()
        oldest = sample.source
        if fault == "marker":
            (oldest / "restore.pending.json").write_text("invalid", encoding="ascii")
        elif fault == "replacement":
            oldest.rename(tmp_path / "preserved-source")
            oldest.mkdir()
        elif fault == "journal":
            (oldest / "native.sqlite3-wal").write_bytes(b"pending")
        else:
            file = oldest / "native.sqlite3"
            prior = file.stat()
            os.utime(file, ns=(prior.st_atime_ns, prior.st_mtime_ns + 10_000_000))
        _assert_start_rejected(step.target)
        _assert_start_rejected(step.source)
        assert len(sample.requests) == 1


def test_a_changed_ancestor_inventory_prevents_a_second_activation(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        step = follow_up(tmp_path, sample)
        step.prepare()
        config = sample.source / "config.yaml"
        config.write_bytes(config.read_bytes() + b"\n")
        step.activate(rejected=True)
        assert not (step.source / "restore.pending.json").exists()
        assert step.command("status", "--target", step.target)["stage"] == "review"
        assert len(sample.requests) == 1


def test_all_predecessors_remain_private_after_a_third_handoff(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        middle = follow_up(tmp_path, sample)
        middle.prepare()
        middle.activate()
        latest = follow_up(tmp_path, middle, "third")
        latest.prepare()
        latest.activate()
        owners = [sample.source, sample.target, middle.target]
        for owner in owners:
            _assert_start_rejected(owner)
        with native_client(latest.target) as client:
            for i, owner in enumerate(owners):
                reply = client.post(
                    "/api/v1/workspaces",
                    headers={"Idempotency-Key": f"ancestor-{i}"},
                    json={"root_path": str(owner)},
                )
                assert reply.status_code == 403
        answer(latest.target, sample)


def test_a_historical_owner_cannot_be_reclassified_from_a_native_looking_checkpoint(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.activate()
        with closing(sqlite3.connect(sample.target / "native.sqlite3")) as db, db:
            db.execute("""
                INSERT INTO zeek_history_runs(run_id,session_id,config_id,source_digest,
                    config_bytes_digest,held,held_reason)
                SELECT id,session_id,config_snapshot_id,'history','held',1,'legacy_boundary'
                FROM zeek_runs LIMIT 1
            """)
        step = follow_up(tmp_path, sample)
        step.prepare(rejected=True)
        step.activate(rejected=True)
        assert not (step.source / "restore.pending.json").exists()
        assert len(sample.requests) == 1


@pytest.mark.parametrize("changed", ["permission", "approval"])
def test_a_stale_decision_boundary_cannot_be_renewed_on_the_next_transfer(tmp_path, changed):
    with frozen(tmp_path, "waiting_approval") as sample:
        sample.prepare()
        sample.activate()
        with closing(sqlite3.connect(sample.target / "native.sqlite3")) as db, db:
            if changed == "permission":
                db.execute("UPDATE zeek_sessions SET permission_revision=permission_revision+1")
            else:
                db.execute("""
                    UPDATE zeek_approvals SET version=version+1,
                    snapshot_json=json_set(snapshot_json,'$.version',version+1)
                    WHERE status='pending'
                """)
        step = follow_up(tmp_path, sample)
        step.prepare(rejected=True)
        step.activate(rejected=True)
        assert not (step.source / "restore.pending.json").exists()
        assert not [m for m, _, _ in sample.observed if m == "GET"]


def test_an_unactivated_restore_cannot_delegate_its_suspended_run(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        sample.command(
            "backup",
            "--source",
            sample.target,
            "--target",
            tmp_path / "forbidden",
            "--key-env",
            sample.key,
            rejected=True,
        )
        assert not (tmp_path / "forbidden").exists()
        assert not (sample.source / "restore.pending.json").exists()
        _assert_start_rejected(sample.target)


def test_an_earlier_review_without_a_fast_stamp_still_requires_its_complete_inventory(tmp_path):
    with frozen(tmp_path) as sample:
        sample.prepare()
        # Reproduce the v1 review emitted before the optional retired-file
        # stamp was introduced. The old authenticated inventory is unchanged.
        with closing(sqlite3.connect(sample.target / "native.sqlite3")) as db, db:
            (raw,) = db.execute("SELECT review_json FROM zeek_backup_review").fetchone()
            prior = json.loads(raw)
            del prior["origin"]["retired_stamp"]
            saved = json.dumps(prior, separators=(",", ":"))
            digest = hashlib.sha256(saved.encode()).hexdigest()
            db.execute(
                "UPDATE zeek_backup_review SET review_json=?,review_digest=?", (saved, digest)
            )
            sample.review["review_sha256"] = digest
        sample.activate()
        with native_client(sample.target) as client:
            assert resource(client, sample.path)["status"] == "waiting_input"
        config = sample.source / "config.yaml"
        config.write_bytes(config.read_bytes() + b"\n")
        _assert_start_rejected(sample.target)
        assert len(sample.requests) == 1
