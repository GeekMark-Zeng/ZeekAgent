"""Acceptance of a named source review stays within the user's actual request."""

import json

import pytest

from tests.api.test_hyperagent_dependencies import link
from tests.api.test_hyperagent_dispatch import (
    allow_dispatch,
    dispatch_service,
    task_rows,
    wait_status,
)
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import accepted, document, wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_pipeline import schema_name


@pytest.mark.parametrize("claims_present", [True, False], ids=["null-owners", "no-manifest"])
async def test_addressed_audits_deliver_the_original_requirements_to_the_named_workspaces(
    tmp_path, claims_present
):
    roots = [tmp_path / name / "project" for name in ("ledger", "restore")]
    clauses = [
        f'In "{roots[0].as_posix()}" audit the ledger totals.',
        f"\u5728\u201c{roots[1].as_posix()}\u201d\u6838\u5bf9\u5907\u4efd\u884c\u6570\u3002",
    ]
    original = "\n".join(["Give an overall release recommendation.", *clauses])
    proposals = [
        {"outcome": "Audit " + root.parent.name, "workspace_reference": str(root)}
        for root in reversed(roots)
    ]
    claims = (
        [
            {"input_revision": 1, "quote": clause, "owner_index": None, "participant_indices": []}
            for clause in clauses
        ]
        if claims_present
        else None
    )
    async with dispatch_service(tmp_path, proposals, source_assignments=claims) as (_, client, *_):
        for root in roots:
            await profile(client, root)
        goal = await accepted(client, await allow_dispatch(client), original, "address-audits")
        detail = await wait_plan(client, goal, "proposed")
        assignments = detail["planning"]["plan"].get("source_assignments") or []
        assert {a["quote"]: (a["owner_index"], a["participant_indices"]) for a in assignments} == {
            clauses[0]: (1, [1]),
            clauses[1]: (0, [0]),
        }


@pytest.mark.parametrize("split", [False, True], ids=["missing-owner", "split-source"])
async def test_one_named_document_review_assigns_the_whole_request_before_dispatch(tmp_path, split):
    original = "Review the release, based on Harbor's release.md, check signing and restart."
    subjects = ["signing", "restart"]
    proposals = [
        {"outcome": "Read " + subject, "workspace_reference": "Harbor"} for subject in subjects
    ]
    claims = [
        {"input_revision": 1, "quote": subject, "owner_index": i, "participant_indices": [i]}
        for i, subject in enumerate(subjects)
    ]
    dependencies = [link(0, 1)] if split else []
    if not split:
        proposals = [{"outcome": "Check the release details", "workspace_reference": "Harbor"}]
        claims = [
            {
                "input_revision": 1,
                "quote": original,
                "owner_index": None,
                "participant_indices": [0],
            }
        ]
    async with dispatch_service(
        tmp_path, proposals, dependencies=dependencies, source_assignments=claims
    ) as (_, client, *_):
        await profile(client, tmp_path / "project", aliases=["Harbor"])
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        goal = await accepted(client, epoch, original, "document-ownership")
        detail = await wait_plan(client, goal, "proposed")
        plan = detail["planning"]["plan"]
        (proposal,) = plan["proposals"]
        (claim,) = plan["source_assignments"]
        assert proposal["workspace_reference"] == "Harbor"
        assert (claim["quote"], claim["owner_index"], claim["participant_indices"]) == (
            original,
            0,
            [0],
        )
        assert not plan["dependencies"]
        (requirement,) = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()[
            "items"
        ]
        assert requirement["text"] == original
        assert requirement["owner_task_id"] == (await task_rows(client, goal))[0]["id"]


async def test_single_receiver_with_a_material_unassigned_passage_does_not_dispatch(tmp_path):
    assigned = "Check the completed entries in Harbor."
    original = assigned + "\nConfirm the signed release date as well."
    proposals = [{"outcome": "Check entries", "workspace_reference": "Harbor"}]
    claims = [
        {"input_revision": 1, "quote": assigned, "owner_index": 0, "participant_indices": [0]}
    ]
    async with dispatch_service(tmp_path, proposals, source_assignments=claims) as (_, client, *_):
        await profile(client, tmp_path / "project", aliases=["Harbor"])
        goal = await accepted(client, await allow_dispatch(client), original, "unassigned-source")
        detail = await wait_plan(client, goal, ("blocked", "proposed"))
        assert detail["planning"]["reason"] == "source_acceptance_owner_missing"
        assert detail["work_item_count"] == 0 and await task_rows(client, goal) == []


@pytest.mark.parametrize(
    ("subjects", "inspected", "expected"),
    [
        ("schema version and upgrade command", "upgrade.md", "passed"),
        ("schema version and rollback command", "upgrade.md", "failed"),
        ("schema version and upgrade command", "other.md", "blocked"),
    ],
    ids=["explicit-scope", "explicit-missing-command", "unrelated-source"],
)
async def test_document_review_checks_requested_subjects_against_the_named_source(
    tmp_path, subjects, inspected, expected
):
    scope = f"check the {subjects}, and cite the source."
    original = f"Review upgrade and recovery, based on Harbor's upgrade.md, {scope}"
    proposals = [
        {"outcome": "Write an upgrade and recovery procedure", "workspace_reference": "Harbor"}
    ]
    claim = {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    config = document()
    config["settings"]["pipeline"] = {"verification": {"max_repairs": 0}}
    read_prior = False
    reply = "Schema version 8 and command upgrade-db are documented in upgrade.md."

    async def respond(body):
        nonlocal read_prior
        if schema_name(body) == "VerificationReport":
            if not any(m["role"] == "tool" for m in body["messages"]):
                return tool_stream([("read_file", {"path": inspected})])
            content = json.dumps(body["messages"])
            report = submission(paths=[inspected])["report"]
            missing_command = "rollback command" in subjects
            report["acceptance_items"][0].update(
                requirement=scope,
                status="failed" if missing_command else "passed",
                evidence_kind="inspection",
                evidence="No rollback command is present." if missing_command else reply,
            )
            if missing_command:
                report.update(
                    status="failed", findings=["The requested rollback command is absent."]
                )
            else:
                report["user_answer"] = reply
            if expected == "passed":
                assert "check the schema version and upgrade command" in content
            return json_stream(report)
        if not read_prior and any(
            t["function"]["name"] == "read_file" for t in body.get("tools", [])
        ):
            read_prior = True
            return tool_stream(
                [("read_file", {"path": name}) for name in ("upgrade.md", "other.md")]
            )
        return json_stream(reply)

    async with dispatch_service(
        tmp_path,
        proposals,
        config=config,
        source_assignments=[claim],
        main_reply=respond,
        intent_reply=lambda _: decision("code_change"),
    ) as (app, client, *_):
        project = tmp_path / "project"
        await profile(client, project, aliases=["Harbor"])
        (project / "upgrade.md").write_text("Version 8. Upgrade with upgrade-db.", encoding="utf-8")
        (project / "other.md").write_text("Version 8. Upgrade with upgrade-db.", encoding="utf-8")
        goal = await accepted(client, await allow_dispatch(client), original, "document-proof")
        (task,) = await dispatched(client, goal, 1)
        run = await wait_status(
            client, task["run_id"], "succeeded", database=app.state.connections.business
        )
        verify = next(phase for phase in reversed(run["phases"]) if phase["phase"] == "verify")
        record = verify["details"]["reports"]["acceptance"]
        assert record["report"]["status"] == expected, record["report"]
        path = f"{ROOT}/objectives/{goal}"
        detail = (await client.get(path)).json()
        (requirement,) = (await client.get(path + "/requirements")).json()["items"]
        if expected == "passed":
            assert requirement["text"] == original and requirement["state"] == "local_verified"
            assert not record["receipts"] and list(record["inspections"].values()) == [
                ["upgrade.md"]
            ]
            assert detail["completion"]["outcome_count"] == 1
        else:
            assert not detail.get("completion")
            assert requirement["state"] == "awaiting_evidence"


async def test_document_reviewer_can_correct_a_workspace_prefixed_read(tmp_path):
    source = "upgrade.md"
    prefixed = f"Harbor/{source}"
    scope = "check the upgrade command and cite the source."
    original = f"Based on Harbor's {source}, {scope}"
    proposals = [{"outcome": original, "workspace_reference": "Harbor"}]
    claim = {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    observed = {}
    read_prior = False

    async def respond(body):
        nonlocal read_prior
        tools = {entry["function"]["name"]: entry["function"] for entry in body.get("tools", [])}
        if schema_name(body) == "VerificationReport":
            replies = [entry["content"] for entry in body["messages"] if entry["role"] == "tool"]
            if not replies:
                observed["tool_description"] = tools["read_file"]["description"]
                return tool_stream([("read_file", {"path": prefixed})])
            if len(replies) == 1:
                observed["denial"] = replies[0]
                return tool_stream([("read_file", {"path": source})])
            observed["replies"] = replies
            report = submission(paths=[source])["report"]
            report["acceptance_items"][0].update(
                requirement=scope,
                evidence_kind="inspection",
                evidence="The source says to run upgrade-db.",
            )
            report["user_answer"] = "Run `upgrade-db`, as documented in `upgrade.md`."
            return json_stream(report)
        if not read_prior and "read_file" in tools:
            read_prior = True
            return tool_stream([("read_file", {"path": source})])
        return json_stream("The documented command is upgrade-db.")

    async with dispatch_service(
        tmp_path, proposals, source_assignments=[claim], main_reply=respond
    ) as (app, client, *_):
        project = tmp_path / "project"
        await profile(client, project, aliases=["Harbor"])
        (project / source).write_text("Run upgrade-db.\n", encoding="utf-8")
        (project / "Harbor").mkdir()
        (project / prefixed).write_text("UNAUTHORIZED_DECOY\n", encoding="utf-8")
        goal = await accepted(client, await allow_dispatch(client), original, "workspace-prefixed")
        (task,) = await dispatched(client, goal, 1)
        run = await wait_status(
            client, task["run_id"], "succeeded", database=app.state.connections.business
        )
        verify = next(phase for phase in reversed(run["phases"]) if phase["phase"] == "verify")
        record = verify["details"]["reports"]["acceptance"]
        assert verify["details"]["verification_executor"] == "independent"
        assert record["report"]["status"] == "passed"
        assert list(record["inspections"].values()) == [[source]]
        assert "UNAUTHORIZED_DECOY" not in json.dumps(observed["replies"])
        assert "Run upgrade-db." in json.dumps(observed["replies"])
        assert "admitted_read_path" in observed["denial"], observed["denial"]
        denial = json.loads(observed["denial"])
        assert denial["error"] == "permission_denied"
        assert denial["details"]["reason"] == "task_read_scope"
        assert denial["details"]["admitted_read_path"] == source
        assert '"path":"upgrade.md"' in observed["tool_description"]
        assert "relative to this task's snapshot root" in observed["tool_description"]
        assert "absolute local paths" not in observed["tool_description"]
