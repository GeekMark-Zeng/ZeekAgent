"""Real native coordinator, isolated workspaces and a loopback model. No production data."""

import json
import os
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, local_model, native_client, post, resource
from tests.compatibility.test_native_acceptance import reviewer
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    configure,
    dispatch_case,
    install,
    launch,
    objective,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service.",
)


def submit(client, path, epoch, text):
    result = post(client, path + "/inputs", {"database_epoch": epoch, "text": text}, status=202)
    assert_design_schema("HyperInputReceipt", result)
    return result


def test_local_status_has_its_own_message_revision_without_altering_the_plan(tmp_path):
    with native_client(tmp_path) as client:
        epoch = configure(client, enabled=True)
        path = objective(client, epoch, "Compare both receipts.")
        before = resource(client, path)
        incoming = submit(client, path, epoch, "/status")
        assert incoming["input_revision"] == 2
        assert resource(client, path) == before
        receipt = resource(client, path + "/reviews/" + incoming["input_id"])
        assert_design_schema("HyperInquiryReceipt", receipt)
        assert receipt["status"] == "recorded" and receipt["snapshot"]["plan_revision"] == 1
        latest = resource(client, path + "/inputs")
        assert_design_schema("HyperInputPage", latest)
        assert latest["items"][0]["inquiry"] == receipt
        work = submit(client, path, epoch, "Verify totals.")
        assert work["input_revision"] == 3
        assert [i["input_revision"] for i in resource(client, path + "/requirements")["items"]] == [
            3,
            1,
        ]


def test_status_keeps_the_running_workspace_highlight_after_the_run_finishes(tmp_path):
    folder = tmp_path / "Ledger"
    folder.mkdir()
    text, received, exchange = dispatch_case(folder)
    entered, release = Event(), Event()

    def held(data):
        if len(received) == 1:
            entered.set()
            assert release.wait(10)
        return exchange(data)

    with local_model(route(held)) as (url, calls), native_client(tmp_path / "profile") as client:
        try:
            path, _, task = launch(client, url, folder, text)
            assert entered.wait(5)
            epoch = resource(client, ROOT)["database_epoch"]
            count = len(calls)
            asked = submit(client, path, epoch, "/status")
            review = path + "/reviews/" + asked["input_id"]
            snapshot = resource(client, review)["snapshot"]
            assert_design_schema("HyperProgressSnapshot", snapshot)
            assert snapshot["activities"] == {"running": 1}
            assert snapshot.get("highlights") == [
                {
                    "task_id": task["id"],
                    "workspace_name": task["workspace_name"],
                    "outcome": task["outcome"],
                    "activity": "running",
                }
            ]
            assert len(calls) == count
        finally:
            release.set()
        assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
        assert resource(client, review)["snapshot"] == snapshot
        assert resource(client, path + "/progress")["activities"] == {"execution_finished": 1}


def test_progress_prioritizes_an_unavailable_workspace_and_keeps_full_activity_totals(tmp_path):
    folders = [tmp_path / name for name in ("Sales", "Returns", "Supplies", "Imports", "Exports")]
    lines = [f'Review the entries in "{folder}".' for folder in folders]
    draft = {
        "summary": "Review all entries",
        "proposals": [
            {"outcome": f"Review {folder.name} entries", "workspace_reference": str(folder)}
            for folder in folders
        ],
        "source_assignments": [
            {"quote": line, "owner_index": index, "participant_indices": [index]}
            for index, line in enumerate(lines)
        ],
        "dependencies": [],
    }
    with (
        local_model(route(lambda _: response(json.dumps(draft)))) as (url, calls),
        native_client(tmp_path / "profile") as client,
    ):
        epoch = install(client, url)
        for folder in folders:
            folder.mkdir()
            post(client, "/workspaces", {"root_path": str(folder)})
        path = objective(client, epoch, "\n".join(lines))
        goal = wait_plan(client, path)
        assert goal["planning"]["status"] == "proposed"
        tasks = resource(client, ROOT + "/tasks?objective_id=" + goal["id"])["items"]
        assert len(tasks) == 5
        tasks.sort(key=lambda row: row["id"])
        retired = tasks.pop()
        endpoint = API + "/workspaces/" + retired["workspace_id"]
        headers = {"Idempotency-Key": "archive", "If-Match": client.get(endpoint).headers["etag"]}
        client.patch(endpoint, headers=headers, json={"archived": True}).raise_for_status()
        progress = resource(client, path + "/progress")
        assert_design_schema("HyperProgressSnapshot", progress)
        assert progress["activities"] == {"workspace_unavailable": 1, tasks[0]["activity"]: 4}
        assert [row["task_id"] for row in progress["highlights"]] == [
            retired["id"],
            tasks[0]["id"],
            tasks[1]["id"],
        ]
        assert len(calls) == 1


def test_progress_identifies_the_published_input_revision_after_a_local_question(tmp_path):
    from tests.compatibility.test_native_dialogue import dialogue, resolved_order, say

    folder = tmp_path / "Stock"
    folder.mkdir()
    (folder / "guide.txt").write_text("Inventory is public.", encoding="utf-8")
    handler, _ = dialogue(folder)
    with local_model(route(handler)) as (url, _), native_client(tmp_path / "profile") as client:
        epoch = install(client, url, dispatch=True)
        post(client, "/workspaces", {"root_path": str(folder)})
        first = say(
            client,
            epoch,
            f'Inspect guide.txt in "{folder}" and summarize it.',
            preferences={
                "model_ref": MODEL,
                "permission_level": "workspace_full",
                "verification_strategy": "standard",
                "harness_mode": "standard",
            },
        )
        resolved_order(client, first)
        path = ROOT + "/objectives/" + first["objective_id"]
        assert submit(client, path, epoch, "/status")["input_revision"] == 2
        follow = say(
            client,
            epoch,
            "Follow up on the current task and check the inventory wording.",
            goal=first["objective_id"],
        )
        resolved_order(client, follow)
        completed = resource(client, path)["completion"]
        progress = resource(client, path + "/progress")
        assert progress["delivery_id"] == completed["id"]
        assert progress["delivery_revision"] == completed["input_revision"] == 3


def test_review_remains_local_and_blocked_without_any_eligible_workspace_report(tmp_path):
    with native_client(tmp_path) as client:
        epoch = configure(client, enabled=True)
        path = objective(client, epoch, "Review the receipt on disk.")
        review = submit(client, path, epoch, "/review")
        saved = resource(client, path + "/reviews/" + review["input_id"])
        assert_design_schema("HyperInquiryReceipt", saved)
        assert saved["status"] == "blocked" and saved["reason"] == "model_not_configured"
        assert len(resource(client, path + "/requirements")["items"]) == 1
        second = objective(client, epoch, "Check another receipt.")
        assert client.get(API + second + "/reviews/" + review["input_id"]).status_code == 404


def test_explicit_review_is_one_read_only_call_bound_to_the_current_reports(tmp_path):
    folder = tmp_path / "Published"
    folder.mkdir()
    text, _, exchange = dispatch_case(folder)
    observed = []

    def reply(data):
        if "available workspace reports" in data["messages"][0]["content"]:
            (channel,) = data["tools"]
            assert channel["type"] == "function"
            assert channel["function"]["name"] == "HyperReviewAdvice"
            assert channel["function"]["parameters"]["additionalProperties"] is False
            observed.append(data)
            return response(
                json.dumps({"summary": "Signed.", "source_numbers": [1], "next_steps": []})
            )
        return exchange(data)

    with (
        local_model(route(reply)) as (endpoint, calls),
        native_client(tmp_path / "profile") as client,
    ):
        path, _, task = launch(client, endpoint, folder, text)
        assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
        epoch = resource(client, ROOT)["database_epoch"]
        completed = resource(client, path)
        count = len(calls)
        submit(client, path, epoch, "/status")
        assert len(calls) == count
        review = submit(client, path, epoch, "/review check the stated risks.")
        result = wait_for(
            client,
            path + "/reviews/" + review["input_id"],
            lambda item: item["status"] not in ("queued", "running"),
        )
        assert_design_schema("HyperInquiryReceipt", result)
        assert result["status"] == "answered", result
        assert result["sources"][0]["run_id"] == task["run_id"]
        assert result["analysis"]["summary"] == "Signed."
        assert len(observed) == 1 and len(calls) == count + 1
        assert resource(client, path) == completed


def workspaces(client, root):
    producer, recipient = root / "Producer", root / "Recipient"
    producer.mkdir()
    recipient.mkdir()
    a = post(client, "/workspaces", {"root_path": str(producer)})
    b = post(client, "/workspaces", {"root_path": str(recipient)})
    rule = {
        "producer_workspace_id": a["id"],
        "recipient_workspace_id": b["id"],
        "path": "release.md",
        "required_result": "Signed release note",
    }
    return producer, recipient, rule


def withdraw(client, path, epoch, rule, status=200):
    return post(
        client,
        path + "/file-handoffs/" + rule["id"] + "/withdraw",
        {"database_epoch": epoch},
        headers={"If-Match": f'"{rule["version"]}"'},
        status=status,
    )


def test_file_designation_is_local_source_scoped_and_withdrawal_requires_a_current_version(
    tmp_path,
):
    profile = tmp_path / "state"
    with native_client(profile) as client:
        epoch = configure(client, enabled=True)
        _, _, rule = workspaces(client, tmp_path)
        path = objective(client, epoch, "Work on a signed note.", file_handoffs=[rule])
        source = resource(client, path + "/inputs")
        assert_design_schema("HyperInputPage", source)
        (item,) = source["items"][0]["file_handoffs"]
        assert item["status"] == "active"
        changed = withdraw(client, path, epoch, item)
        assert_design_schema("HyperFileHandoffState", changed)
        assert changed["status"] == "revoked"
        withdraw(client, path, epoch, item, 412)
    with native_client(profile) as client:
        assert resource(client, path + "/inputs")["items"][0]["file_handoffs"] == [changed]


@pytest.mark.parametrize(
    "leaf", ["../unsafe", ".env.local", ".git/config", ".zeek/key", "notes/*", "secret.pem"]
)
def test_unsafe_designation_is_rejected_before_the_model_or_a_work_order(tmp_path, leaf):
    with native_client(tmp_path / "state") as client:
        epoch = configure(client, enabled=True)
        _, _, rule = workspaces(client, tmp_path)
        post(
            client,
            ROOT + "/objectives",
            {
                "database_epoch": epoch,
                "text": "Read release notes.",
                "file_handoffs": [{**rule, "path": leaf}],
            },
            status=422,
        )
        assert not resource(client, ROOT + "/objectives")["items"]
        assert not resource(client, ROOT + "/conversations")["items"]


NOTE = "Signed \u0394 release, 03\n"
PURPOSE = "Signed release note"


def assurance(lines, path, changed):
    return response(
        tool="submit_verification",
        name="inspect",
        status="passed",
        summary="I inspected the recorded release and its signature.",
        findings=[],
        affected_paths=[path] if changed else [],
        dependency_paths=[path],
        process_ids=[],
        acceptance_items=[
            {
                "requirement": text,
                "status": "passed",
                "evidence_kind": "inspection",
                "evidence": "Observed signed release 03 in the local release document.",
                "dependency_paths": [path],
                "process_ids": [],
            }
            for text in lines
        ],
    )


def handoff_model(paths, traces, partial=False):
    producer, recipient = paths
    write = f'Write release.md in "{producer}" containing the signed release note.'
    consume = f'Check the signed release note against local.md in "{recipient}".'
    plan = {
        "summary": "Exchange the signed release.",
        "proposals": [
            {"outcome": "Create signed release", "workspace_reference": str(producer)},
            {"outcome": "Compare signed release", "workspace_reference": str(recipient)},
        ],
        "dependencies": [{"upstream_index": 0, "downstream_index": 1, "required_result": PURPOSE}],
        "source_assignments": [
            {"quote": write, "owner_index": 0, "participant_indices": [0]},
            {"quote": consume, "owner_index": 1, "participant_indices": [1]},
        ],
    }

    def reply(data):
        if "Propose the outcomes" in str(data["messages"][0]):
            traces.append(("plan", None))
            return response(json.dumps(plan))
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            traces.append(("review", data["messages"][-1]))
            return response(
                tool="report_missing_evidence", reason="The document was not available."
            )
        results = _tool_messages(data)
        tools = {v["function"]["name"] for v in data.get("tools", [])}
        if "Create signed release" in str(data["messages"]):
            traces.append(("writer", results[-1:]))
            assert not tools & {"list_handoffs", "read_handoff"}
            if not results:
                return response(tool="write_file", name="publish", path="release.md", content=NOTE)
            if len(results) == 1:
                return response(tool="read_file", name="read-note", path="release.md")
            if len(results) == 2:
                return assurance([write], "release.md", True)
            return response("Signed release note written.")
        traces.append(("reader", results[-1:]))
        assert {"read_handoff", "list_handoffs"} <= tools
        if not results:
            return response(tool="list_handoffs", name="list")
        grant = results[0]["items"][0]["id"]
        if len(results) == 1:
            return response(tool="read_handoff", name="first", handoff_id=grant, length=8)
        if len(results) == 2 and not partial:
            return response(
                tool="read_handoff",
                name="last",
                handoff_id=grant,
                offset=results[-1]["next_offset"],
            )
        if len(results) == 3 - partial:
            return response(tool="read_file", name="read-note", path="local.md")
        if len(results) == 4 - partial:
            return assurance([consume], "local.md", False)
        return response("Compared the signed release.")

    return write + "\n" + consume, reply


def exchange_fixture(root, client, endpoint, rule, text, *, mode="standard"):
    epoch = install(client, endpoint, dispatch=True)
    (root / "Recipient" / "local.md").write_text(NOTE, encoding="utf-8")
    path = objective(
        client,
        epoch,
        text,
        file_handoffs=[rule],
        execution_settings={
            "model_ref": MODEL,
            "harness_mode": mode,
            "verification_strategy": "standard",
            "permission_level": "workspace_full",
        },
    )
    plan = wait_plan(client, path)
    assert plan["planning"]["status"] == "proposed", plan
    queue = ROOT + "/tasks?objective_id=" + plan["id"]
    batch = wait_for(client, queue, lambda r: len(r["items"]) == 2)
    producer = next(t for t in batch["items"] if t["workspace_id"] == rule["producer_workspace_id"])
    recipient = next(t for t in batch["items"] if t["id"] != producer["id"])
    return path, epoch, ROOT + "/tasks/" + producer["id"], ROOT + "/tasks/" + recipient["id"]


@pytest.mark.parametrize(
    ("partial", "mode"), [(False, "standard"), (True, "standard"), (False, "sim")]
)
def test_target_reads_only_the_immutable_grant_and_closure_requires_full_coverage(
    tmp_path, partial, mode
):
    traces = []
    profile = tmp_path / "state"
    with native_client(profile) as client:
        producer, recipient, rule = workspaces(client, tmp_path)
        text, handler = handoff_model((producer, recipient), traces, partial)
        with local_model(route(handler)) as (endpoint, calls):
            path, epoch, source, sink = exchange_fixture(
                tmp_path, client, endpoint, rule, text, mode=mode
            )
            first = wait_for(client, source, lambda value: value.get("run_id"))
            sent = resource(client, "/runs/" + first["run_id"], FINAL)
            assert sent["harness_mode"] == "standard"
            assert sent["status"] == "succeeded", (sent.get("reason"), traces)
            dep = resource(client, sink + "/dependencies")
            assert_design_schema("HyperPrerequisitePage", dep)
            (edge,) = dep["items"]
            assert edge.get("handoff"), (edge, resource(client, source), traces)
            grant = edge["handoff"]
            second = wait_for(client, sink, lambda value: value.get("run_id"))
            ran = resource(client, "/runs/" + second["run_id"], FINAL)
            assert ran["harness_mode"] == "standard"
            assert ran["status"] == "succeeded", (ran.get("reason"), traces)
            after = resource(client, sink + "/dependencies")["items"][0]
            assert after["state"] == ("available" if partial else "read"), traces
            assert resource(client, path)["closure"] == ("open" if partial else "completed")
            read = [v[0] for tag, v in traces if tag == "reader" and v and v[0].get("receipt_id")]
            assert "".join(r["text"] for r in read) == (NOTE[:8] if partial else NOTE)
            assert len({r["receipt_id"] for r in read}) == 1
            (producer / "release.md").write_text("Intervening edit", encoding="utf-8")
            descriptor = (
                "/handoffs/" + grant["id"] + "/source?objective_id=" + path.rsplit("/", 1)[-1]
            )
            target = sink + descriptor
            meta = resource(client, target)
            assert_design_schema("HyperHandoffFileSource", meta)
            assert meta["run_id"] == first["run_id"] and meta["digest"] == grant["digest"]
            assert client.get(API + source + descriptor).status_code == 404
            assert resource(client, sink + "/joint-attempts")["items"] == []
            assert len(calls) >= 1
    with native_client(profile) as client:
        assert resource(client, target) == meta
        approved = resource(client, path + "/inputs")["items"][0]["file_handoffs"][0]
        withdraw(client, path, epoch, approved)
        assert client.get(API + target).status_code == 404
        assert resource(client, path)["closure"] == "open"
        assert "handoff" not in resource(client, sink + "/dependencies")["items"][0]


def test_withdraw_during_inference_settles_the_call_without_releasing_a_new_action(tmp_path):
    import threading

    profile = tmp_path / "state"
    entered, proceed = threading.Event(), threading.Event()
    traces = []
    with native_client(profile) as client:
        producer, recipient, rule = workspaces(client, tmp_path)
        text, handler = handoff_model((producer, recipient), traces)

        def intercept(data):
            results = _tool_messages(data)
            if results and results[-1].get("receipt_id") and results[-1]["next_offset"] is None:
                entered.set()
                assert proceed.wait(8)
                return response(tool="write_file", name="late", path="late.md", content=NOTE)
            return handler(data)

        with local_model(route(intercept)) as (endpoint, calls):
            path, epoch, _, sink = exchange_fixture(tmp_path, client, endpoint, rule, text)
            try:
                assert entered.wait(8)
                receiver = resource(client, sink)
                start = len(calls)
                approved = resource(client, path + "/inputs")["items"][0]["file_handoffs"][0]
                withdraw(client, path, epoch, approved)
            finally:
                proceed.set()
            ran = resource(client, "/runs/" + receiver["run_id"], FINAL)
            assert ran["status"] in ("failed", "cancelled"), ran.get("reason")
            assert not (recipient / "late.md").exists()
            assert resource(client, path)["closure"] == "open"
            assert len(calls) == start


def test_native_backup_retains_a_partial_delivery_without_importing_the_grant(tmp_path):
    import base64
    import secrets
    import subprocess

    from tests.compatibility.native_service import BIN

    profile = tmp_path / "state"
    destination = tmp_path / "converted"
    sealed = tmp_path / "protected"
    traces = []
    with native_client(profile) as client:
        producer, recipient, rule = workspaces(client, tmp_path)
        text, handler = handoff_model((producer, recipient), traces, partial=True)
        with local_model(route(handler)) as (endpoint, _):
            path, epoch, initial, sink = exchange_fixture(tmp_path, client, endpoint, rule, text)
            last = wait_for(client, sink, lambda v: v.get("run_id"))
            ran = resource(client, "/runs/" + last["run_id"], FINAL)
            assert ran["status"] == "succeeded", ran.get("reason")
            grant = resource(client, sink + "/dependencies")["items"][0]["handoff"]
            producer_task = resource(client, initial)

    def command(name, *args):
        result = subprocess.run(
            [BIN / "zeekagent-migrate.exe", name, *args],
            capture_output=True,
            timeout=30,
            text=True,
            encoding="utf-8",
            env=environment,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    key = "ZEEK_BACKUP_HANDOFF_TEST"
    environment = {
        **os.environ,
        key: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
    }
    archive = command("backup", "--source", profile, "--target", sealed, "--key-env", key)
    recovery = command(
        "restore",
        "--backup",
        sealed,
        "--backup-sha256",
        archive["backup_sha256"],
        "--target",
        destination,
        "--key-env",
        key,
    )
    assert not recovery["review"]["blockers"]
    command("activate", "--target", destination, "--review-sha256", recovery["review_sha256"])
    with native_client(destination) as client:
        goal = resource(client, path)
        assert goal["review_required"] and goal["closure"] == "open"
        paused = resource(client, path + "/progress")
        assert paused["review_required"] and not paused.get("highlights")
        descriptor = sink + "/handoffs/" + grant["id"] + "/source?objective_id=" + goal["id"]
        assert client.get(API + descriptor).status_code == 404
        first = resource(client, path + "/restore-review?limit=1")
        assert_design_schema("HyperRestoreReview", first)
        assert first["database_epoch"] != epoch and first["task_count"] == 2
        assert first["comparison"] == "original_unavailable"
        assert first["eligibility"] == "execution_recorded"
        second = resource(client, path + "/restore-review?cursor=" + first["next_cursor"])
        tasks = first["items"] + second["items"]
        assert {t["task_id"] for t in tasks} == {producer_task["id"], last["id"]}
        leaves = resource(client, path + "/restore-review/tasks/" + producer_task["id"] + "/files")
        assert_design_schema("HyperRestoreFilePage", leaves)
        assert [(f["path"], f["backup"]["digest"]) for f in leaves["items"]] == [
            ("release.md", grant["digest"])
        ]
        assert all(t["last_known"] is None for t in tasks)
        assert resource(client, sink)["run_id"] == last["run_id"]
        assert (
            resource(client, path + "/inputs")["items"][0]["file_handoffs"][0]["status"]
            == "review_required"
        )
        post(
            client,
            path + "/resume",
            {"database_epoch": first["database_epoch"]},
            headers={"If-Match": f'"{goal["version"]}"'},
            status=409,
        )


def archive(client, path):
    response = client.patch(
        API + path,
        headers={"If-Match": client.get(API + path).headers["etag"]},
        json={"archived": True},
    )
    assert response.status_code == 200, response.text


def test_archiving_a_consumer_hides_just_its_facts_and_the_final_notice(tmp_path):
    traces = []
    with native_client(tmp_path / "profile") as client:
        producer, recipient, rule = workspaces(client, tmp_path)
        text, handler = handoff_model((producer, recipient), traces)
        with local_model(route(handler)) as (endpoint, calls):
            path, _, initial, sink = exchange_fixture(tmp_path, client, endpoint, rule, text)
            task = wait_for(client, sink, lambda v: v.get("run_id"))
            result = resource(client, "/runs/" + task["run_id"], FINAL)
            assert result["status"] == "succeeded", traces
            before = resource(client, path)
            assert before["closure"] == "completed"
            outcomes = path + "/deliveries/" + before["completion"]["id"] + "/outcomes"
            count = len(calls)
            archive(client, "/workspaces/" + task["workspace_id"])
            saved = resource(client, outcomes)
            assert_design_schema("HyperDeliveryOutcomePage", saved)
            assert {r["state"] for r in saved["items"]} == {"local_verified", "evidence_stale"}
            assert [r["reply"]["task_id"] for r in saved["items"] if r.get("reply")] == [
                resource(client, initial)["id"]
            ]
            assert {r["state"] for r in resource(client, path + "/requirements")["items"]} == {
                "local_verified",
                "evidence_stale",
            }
            after = resource(client, path)
            assert after["closure"] == "open" and not after.get("completion")
            assert len(calls) == count


def test_pausing_coordination_keeps_an_issued_reader_and_holds_publication(tmp_path):
    import threading

    ready, proceed = threading.Event(), threading.Event()
    traces = []
    with native_client(tmp_path / "profile") as client:
        producer, recipient, rule = workspaces(client, tmp_path)
        text, handler = handoff_model((producer, recipient), traces)

        def observe(data):
            results = _tool_messages(data)
            if results and results[-1].get("receipt_id") and results[-1].get("next_offset"):
                ready.set()
                assert proceed.wait(8)
            return handler(data)

        with local_model(route(observe)) as (endpoint, _):
            path, epoch, _, sink = exchange_fixture(tmp_path, client, endpoint, rule, text)

            def control(action):
                version = resource(client, path)["version"]
                post(
                    client,
                    path + "/" + action,
                    {"database_epoch": epoch},
                    headers={"If-Match": f'"{version}"'},
                    status=202,
                )

            try:
                assert ready.wait(8)
                task = resource(client, sink)
                control("pause")
            finally:
                proceed.set()
            result = resource(client, "/runs/" + task["run_id"], FINAL)
            assert result["status"] == "succeeded", result.get("reason")
            assert resource(client, sink + "/dependencies")["items"][0]["state"] == "read"
            assert resource(client, path)["closure"] == "open"
            control("resume")
            assert resource(client, path)["closure"] == "completed"


@pytest.mark.parametrize("partial", [True, False])
def test_transitive_handoff_requires_every_upstream_receipt_and_propagates_only_affected_revocation(
    tmp_path, partial
):
    with native_client(tmp_path / "profile") as client:
        folders = [tmp_path / id for id in ("Source", "Relay", "Sink", "Control")]
        for folder in folders:
            folder.mkdir()
        ids = [post(client, "/workspaces", {"root_path": str(p)})["id"] for p in folders]
        titles = [
            "Originate certificate",
            "Relay certificate",
            "Consume certificate",
            "Unrelated certificate",
        ]
        lines = [
            f'Write a signed release in "{folders[0]}" to release.md.',
            f'Read the granted release and write a signed release in "{folders[1]}" to release.md.',
            f'Read the granted relay and check release.md in "{folders[2]}".',
            f'Check the signed release.md in "{folders[3]}".',
        ]
        for folder in folders[2:]:
            (folder / "release.md").write_text(NOTE, encoding="utf-8")
        rules = [
            {
                "producer_workspace_id": ids[k],
                "recipient_workspace_id": ids[k + 1],
                "path": "release.md",
                "required_result": f"Certificate {k}",
            }
            for k in range(2)
        ]
        proposal = {
            "summary": "Check a relay and an independent control",
            "proposals": [
                {"outcome": title, "workspace_reference": str(folders[i])}
                for i, title in enumerate(titles)
            ],
            "dependencies": [
                {
                    "upstream_index": i,
                    "downstream_index": i + 1,
                    "required_result": rule["required_result"],
                }
                for i, rule in enumerate(rules)
            ],
            "source_assignments": [
                {"quote": line, "owner_index": i, "participant_indices": [i]}
                for i, line in enumerate(lines)
            ],
        }

        def handler(data):
            if "Propose the outcomes" in str(data["messages"][0]):
                return response(json.dumps(proposal))
            if scope := _scope_request(data):
                return scope
            (i,) = [n for n, title in enumerate(titles) if title in str(data["messages"])]
            if reviewer(data):
                return response(tool="report_missing_evidence", reason="Missing signed release.")
            results = _tool_messages(data)
            step = len(results)
            if i in (1, 2):
                if not step:
                    return response(tool="list_handoffs", name="find")
                if step == 1:
                    return response(
                        tool="read_handoff",
                        name="receive",
                        handoff_id=results[0]["items"][0]["id"],
                        length=8 if partial and i == 1 else 80,
                    )
                step -= 2
            if i < 2:
                if not step:
                    return response(
                        tool="write_file", name="write", path="release.md", content=NOTE
                    )
                step -= 1
            if not step:
                return response(tool="read_file", name="read", path="release.md")
            if step == 1:
                return assurance([lines[i]], "release.md", i < 2)
            return response("The signed release was checked.")

        with local_model(route(handler)) as (endpoint, _):
            epoch = install(client, endpoint, dispatch=True)
            path = objective(
                client,
                epoch,
                "\n".join(lines),
                file_handoffs=rules,
                execution_settings={
                    "model_ref": MODEL,
                    "harness_mode": "standard",
                    "verification_strategy": "standard",
                    "permission_level": "workspace_full",
                },
            )
            plan = wait_plan(client, path)
            assert plan["planning"]["status"] == "proposed", plan["planning"]
            queue = wait_for(
                client, ROOT + "/tasks?objective_id=" + plan["id"], lambda d: len(d["items"]) == 4
            )
            by_id = {item["workspace_id"]: ROOT + "/tasks/" + item["id"] for item in queue["items"]}
            for index in (0, 1, 3) if partial else (0, 1, 2, 3):
                task = wait_for(client, by_id[ids[index]], lambda d: d.get("run_id"))
                run = resource(client, "/runs/" + task["run_id"], FINAL)
                assert run["status"] == "succeeded", (index, run.get("reason"))
            final = resource(client, path)
            if partial:
                assert final["closure"] == "open"
                assert not resource(client, by_id[ids[2]] + "/dependencies")["items"][0].get(
                    "handoff"
                )
                assert not resource(client, by_id[ids[2]]).get("run_id")
                return
            assert final["closure"] == "completed"
            source_rule = resource(client, path + "/inputs")["items"][0]["file_handoffs"][0]
            withdraw(client, path, epoch, source_rule)
            assert resource(client, path)["closure"] == "open"
            result = resource(
                client, path + "/deliveries/" + final["completion"]["id"] + "/outcomes"
            )
            remaining = [
                v["requirement"] for v in result["items"] if v["state"] == "local_verified"
            ]
            assert set(remaining) == {lines[0], lines[3]}
            assert not resource(client, by_id[ids[2]] + "/dependencies")["items"][0].get("handoff")
