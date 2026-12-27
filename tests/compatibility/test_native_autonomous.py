"""Black-box checks for self-directed workspace completion on the packaged service."""

import os

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import begin, local_model, native_client, provider, resource
from tests.compatibility.test_native_acceptance import reviewer
from tests.compatibility.test_native_coordination import ROOT, dispatch_case, launch
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, messages, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1" or os.name != "nt",
    reason="Requires the native Windows execution broker.",
)


def check_self_delivery(run):
    assert_design_schema("Run", run)
    assert run["harness_mode"] == "sim"
    assert run["status"] == "succeeded", run.get("reason")
    phases = {p["phase"]: p for p in run["phases"]}
    assert phases["intent"]["details"]["verification_required"] is False
    assert phases["verify"]["status"] == "skipped"
    assert "reports" not in phases["verify"]["details"]
    assert phases["response"]["details"]["verification"] == "not_required"
    return phases["response"]["details"]["delivery"]


def test_developer_can_fix_a_failing_check_and_finish_without_a_reviewer(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    stages = []
    observations = []

    def exchange(data):
        if scope := _scope_request(data):
            return scope
        if reviewer(data):
            stages.append("unexpected review")
            return response(tool="report_missing_evidence", reason="No review was requested.")
        seen = _tool_messages(data)
        observations[:] = seen
        stages.append("developer")
        if not seen:
            return response(tool="write", name="create", path="calc.py", content="assert 1 == 2\n")
        if len(seen) in (1, 3):
            return response(
                tool="run",
                name=f"test-{len(seen)}",
                program="python",
                argv=["-B", "calc.py"],
                input_paths=["calc.py"],
            )
        if len(seen) == 2:
            return response(
                tool="edit",
                name="repair",
                path="calc.py",
                expected_digest=seen[0]["digest"],
                edits=[{"old_text": "1 == 2", "new_text": "1 + 1 == 2"}],
            )
        return response("I corrected the calculation and the check now passes.")

    profile = tmp_path / "profile"
    with local_model(route(exchange)) as (url, _):
        with native_client(profile) as client:
            provider(client, url, tools=True)
            session = begin(
                client,
                "Implement a SQLite transaction calculation and run its tests.",
                root,
                permission_level="workspace_full",
                harness_mode="sim",
            )
            path = run_path(session)
            run = resource(client, path, FINAL, seconds=24)
            assert stages == ["developer"] * 5, (stages, run.get("reason"))
            assert observations[1]["exit_code"] != 0 and observations[3]["exit_code"] == 0
            delivery = check_self_delivery(run)
            assert [f["path"] for f in delivery["files"]] == ["calc.py"]
            assert delivery["final_message_id"] == messages(client, session)[-1]["id"]
            assert run["checkpoint_ref"]["checkpoint_id"]
            assert [i["kind"] for i in resource(client, path + "/invocations")["items"]] == [
                "main_agent"
            ]
            resource(client, f"/jobs/{session['title_job_id']}", FINAL)
        with native_client(profile) as client:
            assert resource(client, path) == run
            assert len(resource(client, path + "/processes")["items"]) == 2
            assert (root / "calc.py").read_bytes() == b"assert 1 + 1 == 2\n"
            assert stages == ["developer"] * 5


def test_a_managed_sim_task_returns_the_actual_reply_without_an_acceptance_receipt(tmp_path):
    folder = tmp_path / "Release"
    folder.mkdir()
    text, requests, exchange = dispatch_case(folder)
    profile = tmp_path / "profile"
    with local_model(route(exchange)) as (endpoint, _):
        with native_client(profile) as client:
            path, item_path, task = launch(
                client,
                endpoint,
                folder,
                text,
                verification_strategy="standard",
                permission_level="workspace_readonly",
                harness_mode="sim",
            )
            run = resource(client, "/runs/" + task["run_id"], FINAL)
            assert len(requests) == 3
            delivery = check_self_delivery(run)
            assert run["execution_limit"]["permission_level"] == "workspace_readonly"
            assert [
                i["kind"]
                for i in resource(client, "/runs/" + task["run_id"] + "/invocations")["items"]
            ] == ["main_agent"]
        with native_client(profile) as client:
            detail = resource(client, item_path)
            assert_design_schema("HyperTaskDetail", detail)
            saved = detail["execution"]["delivery"]
            assert saved["message_id"] == delivery["final_message_id"]
            assert saved["verification_status"] == "not_applicable"
            assert not detail["execution"].get("checks")
            goal = resource(client, path)
            assert goal["closure"] == "completed" and not goal.get("completion")
            assert not resource(client, path + "/progress").get("verified_count")
            url = (
                ROOT + "/notifications?include_stage_previews=true&include_execution_summaries=true"
            )
            notices = resource(client, url)
            assert_design_schema("HyperNotificationPage", notices)
            (summary,) = [n for n in notices["items"] if n["purpose"] == "execution_summary"]
            assert (
                summary["read_revision"] < summary["semantic_revision"]
                and summary["execution_summary"][0]["verification_status"] == "not_applicable"
            )
            (preview,) = summary["stage_previews"]
            assert (
                preview["id"] == saved["message_id"]
                and preview["label"] == "The manifest must be signed."
            )
            requirements = resource(client, path + "/requirements")["items"]
            assert requirements and all(not item.get("evidence") for item in requirements)
            turns = resource(
                client, ROOT + "/tasks/" + task["id"] + "/instructions?include_replies=true"
            )
            assert turns["items"][0]["reply"]["run_id"] == task["run_id"]
            assert len(requests) == 3
            from tests.compatibility.test_native_handoffs import archive

            archive(client, "/workspaces/" + task["workspace_id"])
            (hidden,) = [
                n for n in resource(client, url)["items"] if n["purpose"] == "execution_summary"
            ]
            assert not hidden.get("stage_previews")
            assert hidden["execution_summary"][0]["session_id"] is None


def test_verification_and_delegation_tools_are_not_discoverable_in_sim(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    queries = ["submit_verification", "start_agent_task", "manage_context"]
    offers = []

    def exchange(data):
        if reviewer(data):
            return response(tool="report_missing_evidence", reason="No review requested.")
        offers.append({t["function"]["name"] for t in data["tools"]})
        n = len(offers) - 1
        if n < len(queries):
            return response(tool="search_tools", name=f"discover-{n}", query=queries[n], load=True)
        return response("The working view is available.")

    with local_model(route(exchange)) as (url, _), native_client(tmp_path / "profile") as client:
        provider(client, url, tools=True)
        session = begin(client, "Which tools are available?", root, harness_mode="sim")
        run = resource(client, run_path(session), FINAL)
        assert len(offers) == 4, (run["status"], offers)
        assert "manage_context" in offers[-1]
        assert not set(queries[:2]).intersection(set.union(*offers))
        check_self_delivery(run)
