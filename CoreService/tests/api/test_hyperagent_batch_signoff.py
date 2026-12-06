"""Each workspace proves only its own part of a batch; the coordinator still needs every part."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_dispatch import accepted, allow_dispatch, control, dispatch_service
from tests.api.test_hyperagent_objectives import ROOT
from tests.api.test_hyperagent_planning import wait_plan
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name
from zeekagent.domain.hyper_plan_graph import invalid_plan
from zeekagent.modules.service.internal.application import hyper_planning


async def test_unstarted_direct_batch_recovers_exact_sources_without_another_message(
    tmp_path, monkeypatch
):
    header = "Assign two independent projects, one work order per workspace."
    sections = ["North: Inspect release.txt.", "South: Review handoff.txt."]
    tail = "Finally, report the workspace results and remaining limitations."
    original = "\n\n".join([header, *sections, tail])
    proposals = [
        dict(outcome=section, workspace_reference=section.split(":")[0]) for section in sections
    ]
    claims = [
        dict(
            input_revision=1,
            quote="North: Check the release.",
            owner_index=0,
            participant_indices=[0],
        )
    ]

    def earlier_binding(*_):
        raise invalid_plan("source_quote_missing")

    async with dispatch_service(tmp_path, proposals, source_assignments=claims) as (_, client, *_):
        for name in ("North", "South"):
            await profile(client, tmp_path / name / "project", name=name, aliases=[name])
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        with monkeypatch.context() as older:
            older.setattr(hyper_planning, "bind_batch_sources", earlier_binding)
            goal = await accepted(client, epoch, original, "blocked-direct-batch")
            blocked = await wait_plan(client, goal, "blocked")
            assert blocked["planning"]["reason"] == "source_quote_missing"
        await control(client, goal, epoch, "pause")
        await control(client, goal, epoch, "resume")
        detail = await wait_plan(client, goal, "proposed")
        assert detail["input_revision"] == 1 and detail["synthesis"]["requirements"] == [tail]
        requirements = (await client.get(f"{ROOT}/objectives/{goal}/requirements")).json()["items"]
        assert {item["text"] for item in requirements} == {header, *sections}


async def test_five_local_contributions_and_the_joint_rollup_close_seven_original_requirements(
    tmp_path,
):
    names = ["North", "South", "East", "West", "Central"]
    header = (
        "Assign five independent projects in the following five registered workspaces, "
        "one work order per workspace. Each project must inspect release.txt "
        "and report its recorded value. Include a README.md."
    )
    local = (
        "Assign one independent project in this registered workspace, "
        "one work order for this workspace. Each project must inspect release.txt "
        "and report its recorded value. Include a README.md."
    )
    duties = [
        f"{name}: Inspect release.txt and verify the recorded value for {name}." for name in names
    ]
    summary = "Finally, report the tested deliveries and remaining limitations."
    original = "\n\n".join([header, *duties, summary])
    published = set()
    visited = set()
    inspected = set()
    inspected_readmes = set()
    confirmed_handoffs = set()
    held = asyncio.Event()
    reports = [f"{name} records value {i + 1}." for i, name in enumerate(names)]

    async def respond(body):
        schema = schema_name(body)
        if schema in {"HyperSynthesisAdvice", "SynthesisReview"}:
            pytest.fail(f"A factual delivery rollup requested model generation: {schema}")
        prompt = str(body["messages"])
        (i,) = [index for index, duty in enumerate(duties) if duty in prompt]
        assert header not in prompt and local in prompt
        visited.add(i)
        if schema == "VerificationReport":
            verifier_context = "\n".join(str(m["content"]) for m in body["messages"])
            if all(
                fact in verifier_context
                for fact in ("registered_workspace", names[i], "published_result", reports[i])
            ):
                confirmed_handoffs.add(i)
            assert not any(value in verifier_context for j, value in enumerate(reports) if j != i)
            if i == 4:
                await held.wait()
            if not any(m["role"] == "tool" for m in body["messages"]):
                return tool_stream(
                    [
                        ("read_file", {"path": "release.txt"}),
                        ("read_file", {"path": "README.md"}),
                        ("read_file", {"path": "private.txt"}),
                    ]
                )
            if f"Run {names[i]} release check" in verifier_context:
                inspected_readmes.add(i)
            assert "PRIVATE_NEIGHBOR_TEXT" not in verifier_context
            report = submission(paths=["release.txt"])["report"]
            row = report["acceptance_items"][0]
            report["acceptance_items"] = [
                dict(row, requirement=text, evidence_kind="inspection", evidence=reports[i])
                for text in [local, duties[i]]
            ]
            report["summary"] = reports[i]
            return json_stream(report)
        available = {t["function"]["name"] for t in body.get("tools", [])}
        if i not in inspected and "read_file" in available:
            inspected.add(i)
            return tool_stream([("read_file", {"path": "release.txt"})])
        if i not in published and "report_to_coordinator" in available:
            published.add(i)
            return tool_stream(
                [("report_to_coordinator", {"kind": "result", "summary": reports[i]})]
            )
        return chat_stream()

    proposals = [
        dict(outcome=duty, workspace_reference=name)
        for name, duty in zip(names, duties, strict=True)
    ]
    claims = [
        dict(input_revision=1, quote=d, owner_index=i, participant_indices=[i])
        for i, d in enumerate(duties)
    ]
    # The planner paraphrased an exact source even though the local owner is explicit.
    claims[0]["quote"] = "North: Check release.txt and confirm the recorded value for North."
    # A planner can mistake the final reporting request for another work order.
    proposals.append(dict(outcome=summary, workspace_reference=None))
    dependencies = [
        dict(upstream_index=i, downstream_index=5, required_result="Verified local result")
        for i in range(len(names))
    ]
    claims.append(
        dict(
            input_revision=1,
            quote="and report its recorded value.",
            owner_index=5,
            participant_indices=list(range(6)),
        )
    )
    async with dispatch_service(
        tmp_path,
        proposals,
        dependencies=dependencies,
        source_assignments=claims,
        main_reply=respond,
    ) as (app, client, _release, _invoked, model_messages):
        for i, name in enumerate(names):
            directory = tmp_path / name / "project"
            await profile(client, directory, name=name, aliases=[name])
            (directory / "release.txt").write_text(reports[i] + "\n", encoding="utf8")
            (directory / "README.md").write_text(f"Run {name} release check.\n", encoding="utf8")
            (directory / "private.txt").write_text("PRIVATE_NEIGHBOR_TEXT\n", encoding="utf8")
        goal = await accepted(client, await allow_dispatch(client), original, "five-receivers")
        path = f"{ROOT}/objectives/{goal}"
        try:
            plan = await wait_plan(client, goal, ("proposed", "blocked"))
            assert plan["planning"]["status"] == "proposed", plan["planning"]
            assert len(plan["planning"]["plan"]["proposals"]) == 5
            assert {t["workspace_name"] for t in await dispatched(client, goal, 5)} == set(names)
            db = app.state.connections.business
            async with asyncio.timeout(30):
                while True:
                    changed = db.events_committed
                    partial = (await client.get(path + "/requirements")).json()["items"]
                    if sum(row["state"] == "local_verified" for row in partial) == 4:
                        break
                    await changed.wait()
            pending = (await client.get(path)).json()
            assert pending["closure"] == "open" and not pending.get("completion")
            shared = next(row for row in partial if row["text"] == header)
            assert shared["state"] == "awaiting_evidence" and shared["separate_acceptance"]
        finally:
            held.set()
        async with asyncio.timeout(30):
            while True:
                changed = db.events_committed
                detail = (await client.get(path)).json()
                if detail["closure"] == "completed" or detail["synthesis"]["status"] in (
                    "blocked",
                    "reviewing",
                ):
                    break
                await changed.wait()
        assert detail["closure"] == "completed", detail["synthesis"]
        notice = detail["completion"]
        assert notice["outcome_count"] == 7 and notice["synthesis"]["status"] == "verified"
        rows = (await client.get(path + "/deliveries/" + notice["id"] + "/outcomes")).json()[
            "items"
        ]
        assert (
            sorted(row["state"] for row in rows)
            == ["coordinator_verified"] + ["local_verified"] * 6
        )
        shared = next(row for row in rows if row["requirement"] == header)
        assert len({p["run_id"] for p in [shared["reply"], *shared["peer_evidence"]]}) == 5
        assert visited == inspected == published == set(range(5))
        assert inspected_readmes == set(range(5))
        assert confirmed_handoffs == set(range(5))
        classified = [
            "\n".join(str(m["content"]) for m in json.loads(serialized) if m["role"] == "user")
            for serialized in model_messages
            if "Classify the user's current goal" in serialized
        ]
        assert len(classified) >= len(names)
        assert all(local in str(content) and header not in str(content) for content in classified)
