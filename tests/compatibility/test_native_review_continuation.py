"""A live receiver finishes its own instruction before a scoped acceptance turn."""

import json
import os
from collections import Counter
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, local_model, native_client, post, resource
from tests.compatibility.test_native_acceptance import assignment, reviewer
from tests.compatibility.test_native_coordination import wait_for
from tests.compatibility.test_native_decision_reviews import read_review
from tests.compatibility.test_native_dispatch_reports import begin, proposal
from tests.compatibility.test_native_files import _scope_request
from tests.compatibility.test_native_handoffs import assurance
from tests.compatibility.test_native_hyper_outputs import only_result
from tests.compatibility.test_native_questions import answer
from tests.compatibility.test_native_review_choices import JOINT
from tests.compatibility.test_native_runtime import FINAL, response, route
from tests.compatibility.test_native_task_controls import hold, settings

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Native service required"
)


class Live:
    def __init__(self, root, *, ask=False, defer=False, requester="Producer", return_duty=False):
        self.folders = {name: root / name for name in ("Producer", "Reader")}
        self.lines = {
            name: f'In "{path}", inspect release.md.' for name, path in self.folders.items()
        }
        self.text = "\n".join([*self.lines.values(), JOINT])
        self.plan = proposal(self.folders, self.lines)
        self.plan["source_assignments"].append(
            {"quote": JOINT, "owner_index": 0, "participant_indices": [0, 1]}
        )
        self.reading = Event()
        self.reviewing = Event()
        self.return_review = Event()
        self.finish = Event()
        self.counts = Counter()
        self.offered = None
        self.received = []
        self.ask = ask
        self.defer = defer
        self.verifying = Event()
        self.check = Event()
        self.extra = None
        self.requester = requester
        self.return_duty = return_duty
        self.second = Event()
        self.hand_back = Event()
        self.sent_back = Event()
        self.released = []

    def decide(self, data):
        self.offered = data
        self.reviewing.set()
        assert self.return_review.wait(25)
        prompt = json.loads(data["messages"][-1]["content"])
        values = {
            "summary": "Reader can verify.",
            "next_steps": [],
            "source_numbers": prompt["required_sources"],
        }
        if options := prompt.get("assignment_options"):
            (option,) = options["outcomes"]
            returning = (
                self.return_duty
                and option["current_owner_task_id"] == self.tasks["Reader"].split("/")[-1]
            )
            if returning:
                self.second.set()
                assert self.hand_back.wait(18)
            values["assignments"] = [
                {
                    "requirement_id": option["id"],
                    "owner_task_id": self.tasks["Producer" if returning else "Reader"].split("/")[
                        -1
                    ],
                    "participant_task_ids": option["previous_participants"],
                    "source_number": values["source_numbers"][0],
                }
            ]
        return response(tool=data["tools"][0]["function"]["name"], **values)

    def reply(self, data):
        role = str(data["messages"][0])
        if "Propose the outcomes" in role:
            return response(json.dumps(self.plan))
        if "Analyze the workspace reports" in role:
            return self.decide(data)
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            assigned = assignment(data)["assigned"]
            if self.extra and any(self.extra == item["requirement"] for item in assigned):
                return response(
                    tool="report_missing_evidence",
                    reason="New user input requires its own evidence.",
                )
            (check,) = assigned
            assert check["requirement"] == JOINT
            self.counts["Verifier"] += 1
            if data["messages"][-1]["role"] != "tool":
                return response(tool="read_file", name="proof", path="release.md")
            if self.defer:
                self.verifying.set()
                assert self.check.wait(20)
            return response(
                tool="submit_verification",
                name="accept",
                observations=[
                    {
                        "criterion_id": check["criterion_id"],
                        "finding": "Signed local release 03.",
                        "citations": [{"path": "release.md", "quote": "release, 03"}],
                    }
                ],
            )
        if "newly assigned acceptance" in str(data["messages"]).lower():
            name = "Acceptance"
            self.received.append(data)
        else:
            names = [n for n in self.folders if "Check release " + n in str(data["messages"])]
            assert names, (role[:240], [c["function"]["name"] for c in data.get("tools", [])])
            (name,) = names
        n = self.counts[name]
        self.counts[name] += 1
        if self.ask and name == "Reader":
            if n == 0:
                self.reading.set()
                return response(
                    tool="ask_user", name="confirm", prompt="Which release should be checked?"
                )
            n -= 1
        if n == 0:
            return response(tool="read_file", name="read-" + name, path="release.md")
        if self.return_duty and name == "Producer":
            if n == 4:
                assert self.sent_back.wait(18)
                return assurance([self.lines[name], JOINT], "release.md", False)
            if n in (1, 2, 3):
                n += 1
        if n == 1:
            if name == "Acceptance":
                return response("Local release 03 is signed.")
            items = [self.lines[name]]
            if name == "Producer":
                items.append(JOINT)
            elif self.ask:
                items.append("Release 03.")
            return assurance(items, "release.md", False)
        if name in self.folders and name != self.requester:
            self.reading.set()
        if name == self.requester and n == 2:
            assert self.reading.wait(20)
            return response(
                tool="report_to_coordinator",
                name="transfer",
                kind="needs_decision",
                summary="Reader should take the joint acceptance check.",
            )
        if name != "Acceptance":
            assert self.finish.wait(30)
        if self.return_duty and name == "Producer":
            if n == 3:
                return response(tool="read_file", name="last-local-observation", path="release.md")
            if n == 4:
                self.released.append(data)
                return response(
                    tool="report_to_coordinator",
                    name="return",
                    kind="needs_decision",
                    summary="The original producer should keep the joint check.",
                )
            assert self.sent_back.wait(18)
        return response(name + " verified release 03.")

    def start(self, client, url, before_review=None):
        self.epoch, self.path, _, self.tasks = begin(client, url, self.folders, self.text)
        assert self.reviewing.wait(18)
        self.prior = {name: resource(client, path) for name, path in self.tasks.items()}
        (self.report,) = [
            r
            for r in resource(client, self.tasks[self.requester] + "/reports")["items"]
            if r.get("review_id")
        ]
        if before_review:
            before_review()
        self.return_review.set()
        self.result = read_review(client, self.path, self.report)
        only_result(self.offered, "HyperDecisionReview")
        if before_review:
            return
        assert self.result["status"] == "answered", self.result
        (transfer,) = self.result["assignments"]
        assert transfer["owner_task_id"] == self.prior["Reader"]["id"]
        assert transfer["previous_owner"]["task_id"] == self.prior["Producer"]["id"]
        assert all(
            resource(client, self.tasks[n])["run_id"] == task["run_id"]
            for n, task in self.prior.items()
        )

    def release(self):
        self.return_review.set()
        self.finish.set()


@pytest.mark.parametrize("requester", ["Producer", "Reader"])
def test_a_running_receiver_gets_one_read_only_turn_for_the_new_check(tmp_path, requester):
    row = Live(tmp_path, requester=requester)
    profile = tmp_path / "profile"
    with local_model(route(row.reply)) as (url, _):
        with native_client(profile) as client:
            try:
                row.start(client, url)
            finally:
                row.release()
            for task in row.prior.values():
                assert resource(client, "/runs/" + task["run_id"], FINAL)["status"] == "succeeded"
            previous = row.prior["Reader"]
            reader = wait_for(
                client, row.tasks["Reader"], lambda t: t["run_id"] != previous["run_id"]
            )
            assert reader["session_id"] == previous["session_id"]
            assert reader["development_id"] == previous["development_id"]
            run = resource(client, "/runs/" + reader["run_id"], FINAL)
            assert run["status"] == "succeeded", run.get("reason")
            assert run["execution_limit"]["permission_level"] == "workspace_readonly"
            assert run["execution_limit"]["authorized_permission"] == "workspace_readonly"
            assert row.received and all(row.lines["Producer"] not in str(r) for r in row.received)
            instructions = row.tasks["Reader"] + "/instructions?include_replies=true"
            actual = resource(client, instructions)
            assert_design_schema("HyperInstructionPage", actual)
            latest, first = actual["items"]
            assert latest["text"] == JOINT and latest["reply"]["run_id"] == run["id"]
            assert (
                first["text"] == row.lines["Reader"]
                and first["reply"]["run_id"] == previous["run_id"]
            )
            assert (
                resource(client, row.tasks["Producer"])["run_id"] == row.prior["Producer"]["run_id"]
            )
            requirements = resource(client, row.path + "/requirements")["items"]
            for name in row.lines:
                (local,) = [q for q in requirements if q["text"] == row.lines[name]]
                assert (
                    local["state"] == "local_verified"
                    and local["evidence"]["run_id"] == row.prior[name]["run_id"]
                )
            (cross,) = [q for q in requirements if q["text"] == JOINT]
            assert cross["state"] == "joint_evidence_required"
            assert resource(client, row.path)["closure"] == "open"
        with native_client(profile) as client:
            assert resource(client, instructions) == actual
            assert resource(client, row.path + "/requirements")["items"] == requirements
            assert (
                row.counts[requester] == 4
                and row.counts["Acceptance"] == row.counts["Verifier"] == 2
            )
            assert row.counts["Producer"] + row.counts["Reader"] == 7
            assert read_review(client, row.path, row.report)["status"] == "answered"


@pytest.mark.parametrize("action", ["pause", "detach", "stop", "permission", "context", "source"])
def test_pending_acceptance_never_crosses_a_changed_grant(tmp_path, action):
    row = Live(tmp_path)
    with local_model(route(row.reply)) as (url, _), native_client(tmp_path / "profile") as client:
        try:
            row.start(client, url)
            target = row.tasks["Reader"]
            task = resource(client, target)
            run = "/runs/" + task["run_id"]
            if action == "permission":
                settings(client, row.epoch, task, {"permission_level": "workspace_readonly"})
            elif action == "context":
                context = client.get(API + row.path + "/context").raise_for_status()
                post(
                    client,
                    row.path + "/context/clear",
                    {"database_epoch": row.epoch},
                    headers={"If-Match": context.headers["etag"]},
                    status=200,
                )
            elif action == "source":
                hold(
                    client, row.epoch, resource(client, row.tasks["Producer"]), "detach", status=202
                )
            else:
                hold(client, row.epoch, task, action, status=202)
                if action == "pause":
                    hold(client, row.epoch, resource(client, target), "resume", status=202)
        finally:
            row.release()
        resource(client, run, FINAL)
        resource(client, "/runs/" + row.prior["Producer"]["run_id"], FINAL)
        if action == "source":
            wait_for(client, target, lambda t: t["state"] != "ready")
        assert resource(client, target)["run_id"] == task["run_id"]
        assert not row.received
        assert len(resource(client, target + "/instructions")["items"]) == 1
        assert resource(client, row.path)["closure"] == "open"


def test_an_intervening_local_instruction_is_not_replaced_with_a_check(tmp_path):
    row = Live(tmp_path)
    with local_model(route(row.reply)) as (url, _), native_client(tmp_path / "profile") as client:

        def steer():
            path = "/runs/" + row.prior["Reader"]["run_id"]
            run = resource(client, path)
            row.extra = "Also identify the expected release date."
            post(
                client,
                path + "/inputs",
                {
                    "kind": "steer",
                    "expected_generation": run["generation"],
                    "input": {"content_blocks": [{"type": "text", "text": row.extra}]},
                },
                status=202,
                headers={"If-Match": f'"{run["version"]}"'},
            )

        try:
            row.start(client, url, steer)
            assert (
                row.result["status"] == "blocked"
                and row.result["reason"] == "assignment_scope_changed"
            ), row.result
            assert not row.result.get("assignments")
        finally:
            row.release()
        current = resource(client, row.path + "/requirements")["items"]
        assert (
            next(q for q in current if q["text"] == JOINT)["owner_task_id"]
            == row.prior["Producer"]["id"]
        )
        assert not row.received


def test_a_waiting_question_survives_transfer_and_restart_without_synthesizing_an_answer(tmp_path):
    row = Live(tmp_path, ask=True)
    profile = tmp_path / "profile"
    with local_model(route(row.reply)) as (url, _):
        with native_client(profile) as client:
            try:
                row.start(client, url)
                target = row.tasks["Reader"]
                original = row.prior["Reader"]
                run = "/runs/" + original["run_id"]
                waiting = resource(client, run, FINAL)
                assert waiting["status"] == "waiting_input"
                (question,) = resource(client, run + "/questions")["items"]
            finally:
                row.release()
            assert (
                resource(client, "/runs/" + row.prior["Producer"]["run_id"], FINAL)["status"]
                == "succeeded"
            )
        with native_client(profile) as client:
            assert resource(client, run + "/questions")["items"] == [question]
            assert resource(client, target)["run_id"] == original["run_id"] and not row.received
            answer(
                client,
                run,
                resource(client, run),
                question,
                {"content_blocks": [{"type": "text", "text": "Release 03."}]},
            ).raise_for_status()
            settled = resource(
                client, run, ("succeeded", "failed", "cancelled", "recovery_required")
            )
            assert settled["status"] == "succeeded", settled.get("reason")
            reader = wait_for(client, target, lambda r: r["run_id"] != original["run_id"])
            assert resource(client, "/runs/" + reader["run_id"], FINAL)["status"] == "succeeded"
            assert len(resource(client, target + "/instructions")["items"]) == 2


def test_withdrawal_during_the_independent_check_cannot_publish_new_evidence(tmp_path):
    row = Live(tmp_path, defer=True)
    with local_model(route(row.reply)) as (url, _), native_client(tmp_path / "profile") as client:
        try:
            row.start(client, url)
            row.release()
            assert row.verifying.wait(16)
            target = resource(client, row.tasks["Reader"])
            hold(client, row.epoch, resource(client, row.tasks["Producer"]), "detach", status=202)
        finally:
            row.release()
            row.check.set()
        resource(client, "/runs/" + target["run_id"], FINAL)
        (joint,) = [
            q for q in resource(client, row.path + "/requirements")["items"] if q["text"] == JOINT
        ]
        assert not joint.get("evidence"), joint
        assert resource(client, row.path)["closure"] == "open"


def test_return_to_the_original_owner_cancels_the_waiting_assignment_without_restarting_work(
    tmp_path,
):
    row = Live(tmp_path, ask=True, return_duty=True)
    with local_model(route(row.reply)) as (url, _), native_client(tmp_path / "profile") as client:
        try:
            row.start(client, url)
            run = "/runs/" + row.prior["Reader"]["run_id"]
            waiting = resource(client, run, FINAL)
            assert waiting["status"] == "waiting_input"
            (question,) = resource(client, run + "/questions")["items"]
            row.release()
            assert row.second.wait(15)
            (notification,) = row.released
            assert "Another participant now owns" in str(notification["messages"])
            assert row.lines["Reader"] not in str(notification["messages"])
            (returned,) = [
                item
                for item in resource(client, row.tasks["Producer"] + "/reports")["items"]
                if item.get("review_id") and item["review_id"] != row.result["id"]
            ]
            row.hand_back.set()
            result = read_review(client, row.path, returned)
            assert result["status"] == "answered", result
            assert result["assignments"][0]["owner_task_id"] == row.prior["Producer"]["id"]
            assert resource(client, run + "/questions")["items"] == [question]
            answer(
                client,
                run,
                resource(client, run),
                question,
                {"content_blocks": [{"type": "text", "text": "Release 03."}]},
            ).raise_for_status()
        finally:
            row.release()
            row.hand_back.set()
            row.sent_back.set()
        for name, task in row.prior.items():
            original = "/runs/" + task["run_id"]
            final = resource(
                client,
                original,
                ("failed", "cancelled", "succeeded", "recovery_required", "paused"),
            )
            assert final["status"] == "succeeded", (name, final.get("reason"), row.counts)
            current = resource(client, row.tasks[name])
            assert current["run_id"] == task["run_id"] and current["state"] == "dispatched", current
            assert len(resource(client, row.tasks[name] + "/instructions")["items"]) == 1
        assert not row.received and resource(client, row.path)["closure"] == "open"
