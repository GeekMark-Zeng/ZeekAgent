"""A decision can only select pending duties and file rules the host actually offered."""

import json
import os
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, local_model, native_client, post, resource
from tests.compatibility.test_native_coordination import (
    MODEL,
    ROOT,
    install,
    objective,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_decision_reviews import read_review
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_handoffs import (
    NOTE,
    PURPOSE,
    assurance,
    handoff_model,
    withdraw,
    workspaces,
)
from tests.compatibility.test_native_hyper_outputs import only_result
from tests.compatibility.test_native_runtime import FINAL, response, route

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Native service required"
)

JOINT = "Compare the signed release across both workspaces."


class Review:
    def __init__(self, client, root, case):
        self.case = case
        self.move = case in {
            "reroute",
            "withdrawn",
            "invented",
            "duplicate",
            "mixed",
            "retained",
            "revoke",
            "cycle",
            "added",
            "protected",
        }
        self.joint = not self.move or case == "mixed"
        self.entered = Event()
        self.publish = Event()
        self.finish = Event()
        self.requests = []
        self.producer, self.recipient, self.rule = workspaces(client, root)
        self.author = self.rule["producer_workspace_id"]
        self.rules = [self.rule]
        (self.recipient / "local.md").write_text(NOTE, encoding="utf-8")
        text, self.worker = handoff_model((self.producer, self.recipient), [])
        self.write, self.consume = text.splitlines()
        self.text = text
        if self.joint:
            self.text += "\n" + JOINT
        if self.move:
            self.archive = root / "Archive"
            self.archive.mkdir()
            self.other = post(client, "/workspaces", {"root_path": str(self.archive)})
            if case in {"cycle", "protected"}:
                other = {**self.rule, "producer_workspace_id": self.other["id"]}
                self.rules = [other, self.rule] if case == "protected" else [other]
            self.waiting = f'Inspect the shipment log in "{self.archive}".'
            self.text += "\n" + self.waiting

    def begin(self, client, endpoint):
        epoch = install(client, endpoint, dispatch=True)
        if self.move:
            url = API + "/workspaces/" + self.other["id"] + "/hyperagent-policy"
            client.patch(
                url,
                headers={"If-Match": client.get(url).headers["etag"], "Idempotency-Key": "hold"},
                json={"database_epoch": epoch, "intake": "paused"},
            ).raise_for_status()
        path = objective(
            client,
            epoch,
            self.text,
            file_handoffs=self.rules,
            execution_settings={
                "model_ref": MODEL,
                "harness_mode": "standard",
                "verification_strategy": "standard",
                "permission_level": "workspace_full",
            },
        )
        result = wait_plan(client, path)
        assert result["planning"]["status"] == "proposed", result["planning"]
        rows = resource(client, ROOT + "/tasks?objective_id=" + result["id"])["items"]
        self.tasks = {r["workspace_id"]: ROOT + "/tasks/" + r["id"] for r in rows}
        self.writer = self.tasks[self.author]
        self.reader = self.tasks[self.rule["recipient_workspace_id"]]
        self.path, self.epoch = path, epoch

    def plan(self, data):
        plan = json.loads(self.worker(data)["choices"][0]["message"]["content"])
        if self.joint:
            plan["source_assignments"].append(
                {"quote": JOINT, "owner_index": 0, "participant_indices": [0, 1]}
            )
        if self.move:
            plan["proposals"].append(
                {"outcome": "Inspect log", "workspace_reference": str(self.archive)}
            )
            plan["source_assignments"].append(
                {"quote": self.waiting, "owner_index": 2, "participant_indices": [2]}
            )
            if self.case == "cycle":
                plan["dependencies"].append(
                    {
                        "upstream_index": 1,
                        "downstream_index": 2,
                        "required_result": "Reading report",
                    }
                )
            elif self.case == "added":
                plan["dependencies"] = [
                    {"upstream_index": 2, "downstream_index": 1, "required_result": "Other audit"}
                ]
            elif self.case != "protected":
                if self.case != "retained":
                    plan["dependencies"].clear()
                plan["dependencies"].append(
                    {"upstream_index": 2, "downstream_index": 1, "required_result": PURPOSE}
                )
        return response(json.dumps(plan))

    def decision(self, data):
        payload = json.loads(data["messages"][-1]["content"])
        self.requests.append(data)
        self.entered.set()
        assert self.publish.wait(16)
        (number,) = payload["required_sources"]
        selected = {
            "summary": "Verify in the receiving workspace.",
            "next_steps": [],
            "source_numbers": [number],
        }
        if self.move and payload.get("dependency_options"):
            option = next(
                v
                for v in payload["dependency_options"]
                if self.case == "added" or v.get("previous_supplier")
            )
            change = {
                "option_id": "invented" if self.case == "invented" else option["id"],
                "source_number": number,
            }
            selected["dependency_changes"] = [change] * (2 if self.case == "duplicate" else 1)
        if self.joint and payload.get("assignment_options"):
            options = payload["assignment_options"]
            (item,) = options["outcomes"]
            owner = self.reader.split("/")[-1]
            members = list(item["previous_participants"])
            if self.case == "same":
                owner = item["current_owner_task_id"]
            if self.case in {"outsider", "mixed"}:
                owner = "unknown"
                members.append(owner)
            if self.case == "drop":
                members = [owner]
            selected["assignments"] = [
                {
                    "requirement_id": item["id"],
                    "owner_task_id": owner,
                    "participant_task_ids": members,
                    "source_number": number,
                }
            ]
        return response(tool=data["tools"][0]["function"]["name"], **selected)

    def reply(self, data):
        prompt = str(data["messages"][0])
        if "Analyze the workspace reports" in prompt:
            return self.decision(data)
        if "Propose the outcomes" in prompt:
            return self.plan(data)
        if scope := _scope_request(data):
            return scope
        seen = _tool_messages(data)
        if "Create signed release" in str(data["messages"]):
            if len(seen) == 2 and self.joint:
                return assurance([self.write, JOINT], "release.md", True)
            if len(seen) == 3:
                return response(
                    tool="report_to_coordinator",
                    name="report",
                    kind="needs_decision",
                    summary="Use Producer's designated file. Give Recipient the joint check.",
                )
            if len(seen) == 4:
                assert self.finish.wait(20)
        elif self.joint and len(seen) == 4 and self.case == "transfer":
            return assurance([self.consume, JOINT], "local.md", False)
        return self.worker(data)

    def examine(self, client):
        assert self.entered.wait(12)
        (self.report,) = [
            v for v in resource(client, self.writer + "/reports")["items"] if v.get("review_id")
        ]
        self.prior = resource(client, self.reader + "/dependencies")["items"]
        if self.case == "withdrawn":
            (rule,) = resource(client, self.path + "/inputs")["items"][0]["file_handoffs"]
            withdraw(client, self.path, self.epoch, rule)
        self.publish.set()
        result = read_review(client, self.path, self.report)
        (request,) = self.requests
        channel = "HyperReviewAdvice" if self.case == "protected" else "HyperDecisionReview"
        parameters = only_result(request, channel)["properties"]
        assert ("assignments" in parameters) == self.joint
        assert ("dependency_changes" in parameters) == (self.move and self.case != "protected")
        return result, json.loads(request["messages"][-1]["content"])

    def release(self):
        self.publish.set()
        self.finish.set()


@pytest.mark.parametrize("case", ["transfer", "same", "drop", "outsider"])
def test_only_an_existing_participant_can_take_an_unverified_joint_duty(tmp_path, case):
    with native_client(tmp_path / "profile") as client:
        check = Review(client, tmp_path, case)
        with local_model(route(check.reply)) as (url, _):
            try:
                check.begin(client, url)
                result, prompt = check.examine(client)
                (option,) = prompt["assignment_options"]["outcomes"]
                assert option["text"] == JOINT
                previous = check.writer.split("/")[-1]
                recipient = check.reader.split("/")[-1]
                assert option["current_owner_task_id"] == previous
                assert set(option["previous_participants"]) == {previous, recipient}
                current = resource(client, check.path + "/requirements")["items"]
                (joint,) = [item for item in current if item["text"] == JOINT]
                if case != "transfer":
                    assert result["reason"] == "invalid_acceptance_assignment"
                    assert not result.get("assignments") and joint["owner_task_id"] == previous
                    return
                assert result["status"] == "answered", result
                (transfer,) = result["assignments"]
                assert transfer["previous_owner"]["task_id"] == previous
                assert transfer["source_report_id"] == check.report["id"]
                assert transfer["owner_task_id"] == joint["owner_task_id"] == recipient
                assert joint["state"] == "joint_evidence_required"
            finally:
                check.release()
            writer = resource(client, check.writer)
            assert resource(client, "/runs/" + writer["run_id"], FINAL)["status"] == "succeeded"
            reader = wait_for(client, check.reader, lambda t: t.get("run_id"))
            assert resource(client, "/runs/" + reader["run_id"], FINAL)["status"] == "succeeded"
            (received,) = resource(client, check.reader + "/instructions")["items"]
            assert JOINT in received["text"] and check.write not in received["text"]
            assert resource(client, check.path)["closure"] == "open"


@pytest.mark.parametrize(
    "case", ["reroute", "withdrawn", "invented", "duplicate", "mixed", "retained", "cycle", "added"]
)
def test_a_pending_prerequisite_can_only_use_the_original_designated_file(tmp_path, case):
    with native_client(tmp_path / "profile") as client:
        check = Review(client, tmp_path, case)
        with local_model(route(check.reply)) as (url, _):
            try:
                check.begin(client, url)
                result, prompt = check.examine(client)
                options = prompt["dependency_options"]
                assert all(item["file"]["path"] == check.rule["path"] for item in options)
                assert all(item["required_result"] == PURPOSE for item in options)
                current = resource(client, check.reader + "/dependencies")["items"]
                if case == "added":
                    assert result["status"] == "answered", result
                    (change,) = result["dependency_changes"]
                    assert not change.get("previous_supplier")
                    assert len(current) == 2 and check.prior[0] in current
                    assert any(e["id"] == change["edge_id"] for e in current)
                    return
                if case not in {"reroute", "retained"}:
                    assert result["status"] in {"blocked", "superseded"}, result
                    if case == "cycle":
                        assert result["reason"] == "dependency_cycle"
                    assert not result.get("dependency_changes") and not result.get("assignments")
                    assert current == check.prior
                    return
                assert result["status"] == "answered", result
                (change,) = result["dependency_changes"]
                assert change["source_report_id"] == check.report["id"]
                assert change["previous_supplier"]["workspace_id"] == check.other["id"]
                assert change["supplier"]["workspace_id"] == check.rule["producer_workspace_id"]
                (edge,) = current
                assert edge["id"] == change["edge_id"] and edge["state"] == "awaiting_delivery"
                if case == "retained":
                    assert edge in check.prior
            finally:
                check.release()
            reader = wait_for(client, check.reader, lambda t: t.get("run_id"))
            assert resource(client, "/runs/" + reader["run_id"], FINAL)["status"] == "succeeded"
            state = resource(client, check.reader + "/dependencies")
            assert_design_schema("HyperPrerequisitePage", state)
            assert state["items"][0]["state"] == "read"


def test_an_existing_designation_protects_the_previous_supplier(tmp_path):
    with native_client(tmp_path / "profile") as client:
        check = Review(client, tmp_path, "protected")
        with local_model(route(check.reply)) as (url, _):
            try:
                check.begin(client, url)
                result, prompt = check.examine(client)
                assert result["status"] == "answered" and "dependency_options" not in prompt
                assert resource(client, check.reader + "/dependencies")["items"] == check.prior
            finally:
                check.release()


def test_withdrawing_a_used_file_rule_hides_the_prior_review_and_its_origin(tmp_path):
    with native_client(tmp_path / "profile") as client:
        check = Review(client, tmp_path, "revoke")
        with local_model(route(check.reply)) as (url, _):
            try:
                check.begin(client, url)
                result, _ = check.examine(client)
                assert result["status"] == "answered"
                (rule,) = resource(client, check.path + "/inputs")["items"][0]["file_handoffs"]
                (record,) = resource(client, check.path + "/context?decision_id=" + result["id"])[
                    "items"
                ]
                path = check.path + "/context/" + record["id"] + "/sources"

                def origin():
                    page = resource(client, path)
                    assert_design_schema("HyperContextSources", page)
                    (source,) = [s for s in page["items"] if s["kind"] == "file_handoff"]
                    assert source["resource_id"] == rule["id"]
                    return source["available"]

                before = origin()
                withdraw(client, check.path, check.epoch, rule)
                saved = read_review(client, check.path, check.report)
                assert saved["status"] == "superseded" and not saved.get("dependency_changes")
                assert before and not origin()
            finally:
                check.release()
