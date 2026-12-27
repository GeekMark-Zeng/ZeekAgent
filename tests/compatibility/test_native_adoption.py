"""The user chooses an existing development. A proposed title is never authority."""

import json
import os
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    resource,
)
from tests.compatibility.test_native_acceptance import assignment, reviewer
from tests.compatibility.test_native_coordination import (
    ROOT,
    install,
    objective,
    plan,
    wait_for,
    wait_plan,
)
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1", reason="Requires native binaries."
)


class Case:
    def __init__(self, folder, live=False, mode="sim"):
        self.mode = mode
        self.folder = folder
        self.folder.mkdir()
        (folder / "guide.txt").write_text("Inventory is public.", encoding="utf-8")
        self.original = "Inspect the inventory guide."
        self.text = f'Continue the previous task in "{folder}" and verify the inventory rules.'
        self.entered, self.release = Event(), Event()
        self.live = live
        self.replies = []

    def reply(self, body):
        messages = body["messages"]
        if "Propose the outcomes" in str(messages[0]):
            return response(json.dumps(plan(self.text, self.folder)))
        if reviewer(body):
            if messages[-1]["role"] != "tool":
                return response(tool="read_file", name="check", path="guide.txt")
            return response(
                tool="submit_verification",
                name="verify",
                observations=[
                    {
                        "criterion_id": part["criterion_id"],
                        "finding": "Inventory is public.",
                        "citations": [{"path": "guide.txt", "quote": "Inventory is public."}],
                    }
                    for part in assignment(body)["assigned"]
                ],
            )
        self.replies.append(
            [message["content"] for message in messages if message["role"] == "user"]
        )
        if self.live and not self.entered.is_set():
            self.entered.set()
            self.release.wait(12)
        if messages[-1]["role"] != "tool":
            return response(
                tool="read" if self.mode == "sim" else "read_file",
                name="confirm" + str(len(self.replies)),
                path="guide.txt",
            )
        return response("Inventory is public.")

    def send(self, client, epoch):
        self.path = objective(
            client,
            epoch,
            self.text,
            execution_settings={"permission_level": "full", "verification_strategy": "goal"},
        )
        goal = wait_plan(client, self.path)
        assert goal["planning"]["status"] == "proposed", goal
        places = resource(client, self.path + "/target-resolutions")
        (self.target,) = places["items"]
        assert self.target.get("existing_task_required"), self.target
        assert self.target["work_item_id"] is None
        self.choices = ROOT + "/adoption-candidates?resolution_id=" + self.target["id"]
        return self.target

    def select(self, client, epoch, *, mismatch=False):
        choices = resource(client, self.choices)
        assert_design_schema("HyperAdoptionPage", choices)
        (source,) = choices["items"]
        assert source["run_id"] == self.private["run"]["run_id"]
        reply = post(
            client,
            self.path + "/adoptions",
            {
                "database_epoch": epoch,
                "run_id": source["run_id"],
                "resolution_id": self.target["id"],
                "source_version": "changed" if mismatch else source["source_version"],
            },
            headers={"If-Match": f'"{self.target["version"]}"'},
            status=409 if mismatch else 200,
        )
        if not mismatch:
            assert_design_schema("HyperTargetResolution", reply)
            return ROOT + "/tasks/" + reply["work_item_id"]

    def start(self, client, endpoint):
        epoch = install(client, endpoint, dispatch=True)
        self.private = begin(client, self.original, self.folder, harness_mode=self.mode)
        if self.live:
            assert self.entered.wait(8)
        else:
            assert resource(client, run_path(self.private), FINAL)["status"] == "succeeded"
        return epoch


def test_settled_selection_keeps_original_session_policy_and_permission_ceiling(tmp_path):
    case = Case(tmp_path / "inventory")
    with local_model(route(case.reply)) as (url, _), native_client(tmp_path / "profile") as client:
        epoch = case.start(client, url)
        original = resource(client, run_path(case.private))
        case.send(client, epoch)
        path = case.select(client, epoch)
        task = wait_for(client, path, lambda r: r.get("closure") == "completed")
        assert task["session_id"] == original["session_id"]
        assert task["development_id"] == original["development_id"]
        assert task["run_id"] != original["id"]
        assert task["execution"]["verification_strategy"] == "standard"
        assert task["run_permission"] == "workspace_readonly"
        assert task["permission_ceiling"] == "workspace_readonly"
        assert resource(client, run_path(case.private)) == original
        assert not resource(client, case.choices)["items"]
        assert len(resource(client, "/sessions")["items"]) == 1


def test_adoption_refuses_a_stale_run_identity_without_fallback(tmp_path):
    case = Case(tmp_path / "inventory")
    with local_model(route(case.reply)) as (url, _), native_client(tmp_path / "profile") as client:
        epoch = case.start(client, url)
        case.send(client, epoch)
        case.select(client, epoch, mismatch=True)
        assert not resource(client, ROOT + "/tasks")["items"]
        assert len(resource(client, "/sessions")["items"]) == 1


@pytest.mark.parametrize("mode", ["standard", "sim"])
def test_external_model_receipt_finishes_before_live_adoption_on_the_selected_run(tmp_path, mode):
    case = Case(tmp_path / "inventory", live=True, mode=mode)
    with local_model(route(case.reply)) as (url, _), native_client(tmp_path / "profile") as client:
        try:
            epoch = case.start(client, url)
            original = resource(client, run_path(case.private))
            case.send(client, epoch)
            path = case.select(client, epoch)
            assert not resource(client, run_path(case.private)).get("execution_limit")
        finally:
            case.release.set()
        result = resource(client, run_path(case.private), FINAL)
        assert result["status"] == "succeeded", result
        task = resource(client, path)
        assert result["generation"] > original["generation"]
        assert task["run_id"] == original["id"]
        assert task["session_id"] == original["session_id"]
        assert task["development_id"] == original["development_id"]
        assert result["config_digest"] == original["config_digest"]
        assert result["execution_limit"]["work_item_id"] == task["id"]
        assert task["run_permission"] == "workspace_readonly"
        assert len(resource(client, path + "/instructions")["items"]) == 1
        assert any(
            any(case.text in part for part in body) and any(case.original in part for part in body)
            for body in case.replies
        )
        notices = resource(client, ROOT + "/notifications?include_execution_summaries=true")[
            "items"
        ]
        assert not any(item["purpose"] == "blocked" for item in notices)
        detail = resource(client, case.path)
        assert detail["closure"] == "completed"
        if mode == "sim":
            assert not detail.get("completion")
            assert not any(item["purpose"] == "final" for item in notices)
            (summary,) = [item for item in notices if item["purpose"] == "execution_summary"]
            assert summary["execution_summary"][0]["verification_status"] == "not_applicable"
        else:
            assert detail["completion"]["id"]
            assert sum(item["purpose"] == "final" for item in notices) == 1
