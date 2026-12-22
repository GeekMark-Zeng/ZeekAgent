"""Public checkpoint replay retains only instructions admitted by the selected boundary."""

import json
import os

import pytest

from tests.compatibility.native_service import local_model, native_client, post, resource
from tests.compatibility.test_native_acceptance import assignment, reviewer
from tests.compatibility.test_native_coordination import launch, plan, wait_for
from tests.compatibility.test_native_files import _scope_request
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Requires the native server."
)


def reviewed_replay(client, run, checkpoint):
    path = f"/runs/{run['id']}"
    headers = {"If-Match": f'"{run["version"]}"'}
    body = {
        "expected_generation": run["generation"],
        "checkpoint_ref": checkpoint["checkpoint_ref"],
    }
    preview = post(client, path + "/resume-previews", body, headers=headers)
    return post(
        client,
        path + "/resume",
        {
            **body,
            "action": "replay",
            "expected_version": run["version"],
            "preview_id": preview["id"],
            "impact_digest": preview["impact_digest"],
        },
        status=202,
        headers=headers,
    )


def replay_input(client, before, point, assignment_index=0):
    admitted = reviewed_replay(client, before, point)
    actual = resource(client, f"/runs/{admitted['run_id']}", FINAL)
    assert actual["status"] == "succeeded", actual
    assert actual["execution_limit"]["work_item_id"] == before["execution_limit"]["work_item_id"]
    assert actual["execution_limit"]["permission_level"] == "workspace_readonly"
    items = resource(client, f"/sessions/{before['session_id']}/messages")["items"]
    users = [m for m in items if m.get("turn_id") == actual["turn_id"] and m["role"] == "user"]
    assert [i for i, user in enumerate(users) if user["source_ids"]] == [assignment_index]
    return [b["text"] for user in users for b in user["content_blocks"] if b["type"] == "text"]


@pytest.mark.parametrize("cut", [1, 2])
def test_answer_history_cannot_be_lost_or_borrowed_from_a_later_checkpoint(tmp_path, cut):
    folder = tmp_path / "inventory"
    folder.mkdir()
    fact = "The manifest records region Central and edition Blue as available options."
    (folder / "policy.md").write_text(fact, encoding="utf-8")
    instruction = f'Report the selected region and edition for "{folder}".'
    answers = ["Picked Central", "Picked Blue"]
    questions = iter(["Which region?", "Which edition?"])

    def reply(body):
        if "Propose the outcomes" in str(body["messages"][0]):
            return response(json.dumps(plan(instruction, folder)))
        if scope := _scope_request(body):
            return scope
        if reviewer(body):
            if body["messages"][-1]["role"] != "tool":
                return response(tool="read_file", name="review", path="policy.md")
            return response(
                tool="submit_verification",
                name="reviewed",
                observations=[
                    {
                        "criterion_id": part["criterion_id"],
                        "finding": fact,
                        "citations": [{"path": "policy.md", "quote": fact}],
                    }
                    for part in assignment(body)["assigned"]
                ],
            )
        if body.get("tools") and (prompt := next(questions, None)):
            return response(
                tool="ask_user", name="region" if "region" in prompt else "edition", prompt=prompt
            )
        return response("Selection recorded.")

    with local_model(route(reply)) as (url, _), native_client(tmp_path / "native") as client:
        _, _, task = launch(
            client,
            url,
            folder,
            instruction,
            permission_level="workspace_readonly",
            harness_mode="standard",
            verification_strategy="standard",
        )
        path = f"/runs/{task['run_id']}"
        points = f"/sessions/{task['session_id']}/checkpoints"
        active = resource(client, path, FINAL)
        selected = []
        for answer in answers:
            assert active["status"] == "waiting_input", active
            question = next(
                q
                for q in resource(client, path + "/questions")["items"]
                if q["status"] == "pending"
            )
            post(
                client,
                path + "/inputs",
                {
                    "kind": "answer",
                    "question_id": question["id"],
                    "expected_generation": active["generation"],
                    "input": {"content_blocks": [{"type": "text", "text": answer}]},
                },
                status=202,
                headers={"If-Match": f'"{active["version"]}"'},
            )
            active = wait_for(
                client,
                path,
                lambda r, previous=active["version"], prior=question["id"]: (
                    r["version"] > previous
                    and (
                        r["status"] in FINAL
                        and r["status"] != "waiting_input"
                        or r["status"] == "waiting_input"
                        and any(
                            q["id"] != prior and q["status"] == "pending"
                            for q in resource(client, path + "/questions")["items"]
                        )
                    )
                ),
            )
            selected.append(resource(client, points)["items"][0])
        assert active["status"] == "succeeded"
        blocks = replay_input(client, active, selected[cut - 1])
        assert blocks == [instruction, *answers[:cut]]


def test_replay_after_live_adoption_preserves_both_user_messages_once(tmp_path):
    from tests.compatibility.test_native_adoption import Case
    from tests.compatibility.test_native_task_routing import adopted_session

    case = Case(tmp_path / "inventory", live=True)
    with local_model(route(case.reply)) as (url, _), native_client(tmp_path / "native") as client:
        _, _, task = adopted_session(client, url, case)
        run = resource(client, f"/runs/{task['run_id']}")
        path = f"/sessions/{run['session_id']}"
        expected = [
            block["text"]
            for message in resource(client, path + "/messages")["items"]
            if message["role"] == "user"
            for block in message["content_blocks"]
            if block["type"] == "text"
        ]
        assert len(expected) == 2
        selected = resource(client, path + "/checkpoints")["items"][0]
        assert replay_input(client, run, selected, 1) == expected


def test_replaying_the_replayed_turn_does_not_double_the_private_prefix_or_copy_its_attribution(
    tmp_path,
):
    from tests.compatibility.test_native_adoption import Case
    from tests.compatibility.test_native_task_routing import adopted_session

    case = Case(tmp_path / "inventory", live=True)
    with local_model(route(case.reply)) as (url, _), native_client(tmp_path / "native") as client:
        _, path, task = adopted_session(client, url, case)
        initial = resource(client, f"/runs/{task['run_id']}")
        points = f"/sessions/{initial['session_id']}/checkpoints"
        before = replay_input(client, initial, resource(client, points)["items"][0], 1)
        source = resource(client, path)["run_id"]
        assert source != initial["id"]
        run = resource(client, f"/runs/{source}")
        assert replay_input(client, run, resource(client, points)["items"][0], 1) == before


def test_personal_continuation_requires_the_original_agent_configuration(tmp_path):
    import sqlite3
    from contextlib import closing

    from tests.compatibility.test_native_coordination import dispatch_case
    from tests.compatibility.test_native_task_controls import open_signed_review

    profile = tmp_path / "profile"
    folder = tmp_path / "inventory"
    folder.mkdir()
    text, _, exchange = dispatch_case(folder)
    with local_model(route(exchange)) as (url, calls):
        with native_client(profile) as client:
            _, _, path, task = open_signed_review(client, url, folder, text)
            old = resource(client, "/runs/" + task["run_id"], FINAL)
            assert old["status"] == "succeeded"
        # Simulate the loss of part of the frozen policy in this stopped test profile.
        with closing(sqlite3.connect(profile / "native.sqlite3")) as db, db:
            changed = db.execute(
                """UPDATE zeek_config_snapshots
                SET snapshot_json=json_remove(snapshot_json,'$.agent_binding')
                WHERE id=(SELECT config_snapshot_id FROM zeek_runs WHERE id=?)
                AND json_type(snapshot_json,'$.agent_binding')='object'""",
                (task["run_id"],),
            )
            assert changed.rowcount == 1
        before = len(calls)
        with native_client(profile) as client:
            post(
                client,
                f"/sessions/{task['session_id']}/turns",
                {
                    "development_id": task["development_id"],
                    "development_action": "continue",
                    "input": {"content_blocks": [{"type": "text", "text": "Check again."}]},
                },
                status=503,
            )
            assert resource(client, path)["run_id"] == task["run_id"]
            assert len(calls) == before
