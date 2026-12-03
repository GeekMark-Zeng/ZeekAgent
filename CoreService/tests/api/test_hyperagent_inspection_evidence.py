"""A managed inspection must have observed the source it cites at the verified snapshot."""

import asyncio

import pytest

from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, wait_status
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted, document
from tests.api.test_hyperagent_receiver_instructions import dispatched
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.integrations.test_models import chat_stream
from tests.runtime.test_adaptive_verification import submission
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_verification_pipeline import schema_name


@pytest.mark.parametrize("example_size", [0, 540], ids=["one-evidence-row", "split-evidence-rows"])
async def test_readonly_review_binds_original_and_locates_quotes_on_observed_pages(
    tmp_path, example_size
):
    original = "Inspect release.txt in Harbor. Cite the source and complete acceptance."
    proposal = {"outcome": "Check release metadata", "workspace_reference": "Harbor"}
    claim = {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    submissions = []
    responses = []
    forms = []
    quote = "Stable integer amounts."
    other_quotes = [f"Quantity example {n}." + str(n) * example_size for n in range(1, 9)]
    submitted = asyncio.Event()

    async def respond(body):
        last = next((m["content"] for m in reversed(body["messages"]) if m["role"] == "tool"), "")
        if not last:
            return tool_stream(
                [("read_file", {"path": "release.txt", "start_line": 4, "max_lines": 10})]
            )
        if len(submissions) < 2:
            forms.extend(
                t["function"]["parameters"]["properties"]
                for t in body.get("tools", [])
                if t["function"]["name"] == "submit_verification"
            )
            if submissions:
                responses.append(last)
            excerpt = quote if submissions else "Unseen header"
            submissions.append(excerpt)
            args = {
                "finding": "Amounts use integers.",
                "citations": [
                    {"path": "release.txt", "quote": value} for value in [excerpt, *other_quotes]
                ],
            }
            return tool_stream([("submit_verification", args)])
        responses.append(last)
        submitted.set()
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [proposal],
        source_assignments=[claim],
        main_reply=respond,
        intent_reply=lambda _: decision("question"),
    ) as (app, client, *_):
        project = tmp_path / "project"
        await profile(client, project, aliases=["Harbor"])
        (project / "release.txt").write_bytes(
            ("Unseen header\r\n\r\n\r\n\r\n" + "\r\n".join([quote, *other_quotes])).encode(
                "utf-8-sig"
            )
        )
        goal = await accepted(client, await allow_dispatch(client), original, "cited-source")
        (task,) = await dispatched(client, goal, 1)
        await asyncio.wait_for(submitted.wait(), 10)
        assert "observed" in responses[0].lower() and "recorded" not in responses[0], responses
        assert '"recorded"' in responses[1], responses
        run = await wait_status(
            client, task["run_id"], "succeeded", database=app.state.connections.business
        )
        entry = next(p for p in reversed(run["phases"]) if p["phase"] == "verify")["details"][
            "reports"
        ]["acceptance"]
        items = entry["report"]["acceptance_items"]
        assert len(items) == (2 if example_size else 1)
        assert all(
            i["requirement"] == original and i["evidence_kind"] == "inspection" for i in items
        )
        assert len({i["criterion_id"] for i in items}) == 1 and items[0]["criterion_id"].startswith(
            "criterion:"
        )
        assert forms and all(set(properties) == {"finding", "citations"} for properties in forms)
        expected = [
            f"release.txt:{n}  {value}" for n, value in enumerate([quote, *other_quotes], 5)
        ]
        assert [line for i in items for line in i["evidence"].splitlines()[1:]] == expected
        assert entry["source_citations_verified"] is True
        path = f"{ROOT}/objectives/{goal}"
        details = (await client.get(path)).json()
        assert details["closure"] == "completed"
        delivery = details["completion"]["id"]
        (published,) = (await client.get(f"{path}/deliveries/{delivery}/outcomes")).json()["items"]
        assert published["source_citations_verified"] is True
        assert published["verification_summary"].splitlines() == [
            "Amounts use integers.",
            *expected,
        ]


@pytest.mark.parametrize(
    ("classification", "source_path"),
    [("question", "release.txt"), ("research", "release.txt"), ("research", "release.sql")],
    ids=["question", "research", "readonly-sql-reported-as-affected"],
)
async def test_unread_file_cannot_close_an_inspection_until_the_receiver_reads_it(
    tmp_path, classification, source_path
):
    original = f"Inspect {source_path} in Harbor."
    proposal = {"outcome": "Check the release note", "workspace_reference": "Harbor"}
    claim = {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    actions, feedback = [], []
    first_feedback = asyncio.Event()

    async def respond(body):
        if not actions:
            actions.append("read other")
            return tool_stream([("read_file", {"path": "other.txt"})])
        last = next((m["content"] for m in reversed(body["messages"]) if m["role"] == "tool"), "")
        if actions[-1].startswith("read "):
            if not any(
                t["function"]["name"] == "submit_verification" for t in body.get("tools", [])
            ):
                return chat_stream()
            actions.append("submit")
            proof = submission(paths=[source_path])
            if source_path.endswith(".sql"):
                proof["report"]["affected_paths"] = [source_path]
            proof["report"]["acceptance_items"][0].update(
                requirement=original,
                evidence_kind="inspection",
                evidence="Checked the release record.",
            )
            return tool_stream([("submit_verification", proof)])
        if len(actions) == 2:
            feedback.append(last)
            first_feedback.set()
            if source_path in last and "recorded" not in last:
                actions.append("read release")
                return tool_stream([("read_file", {"path": source_path})])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [proposal],
        source_assignments=[claim],
        main_reply=respond,
        intent_reply=lambda _: decision(classification),
    ) as (app, client, *_):
        project = tmp_path / "project"
        await profile(client, project, aliases=["Harbor"])
        content = "SELECT 3;\n" if source_path.endswith(".sql") else "Release 3."
        (project / source_path).write_text(content, encoding="utf-8")
        (project / "other.txt").write_text("An unrelated record.", encoding="utf-8")
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, original, "inspect-source")
        (task,) = await dispatched(client, goal, 1)
        await asyncio.wait_for(first_feedback.wait(), 10)
        assert source_path in feedback[0] and "recorded" not in feedback[0], feedback[0]
        run = await wait_status(
            client, task["run_id"], "succeeded", database=app.state.connections.business
        )
        assert run["execution_limit"]["permission_level"] == "workspace_readonly"
        verify = next(p for p in reversed(run["phases"]) if p["phase"] == "verify")
        assert verify["status"] == "completed", verify
        assert verify["details"]["verification_executor"] == "main"
        path = f"{ROOT}/objectives/{goal}"
        assert actions == ["read other", "submit", "read release", "submit"], feedback
        (outcome,) = (await client.get(path + "/requirements")).json()["items"]
        assert outcome["state"] == "local_verified" and not outcome["evidence"]["process_ids"]
        assert (await client.get(path)).json()["closure"] == "completed"


@pytest.mark.parametrize("inspected", ["release.txt", "other.txt"])
async def test_readonly_source_requirement_schedules_review_without_a_primary_report(
    tmp_path, inspected
):
    original = "Inspect release.txt in Harbor."
    proposal = {"outcome": "Check the release note", "workspace_reference": "Harbor"}
    claim = {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    owner_reads = False
    reviewer_reads = []

    async def respond(body):
        nonlocal owner_reads
        if schema_name(body) == "VerificationReport":
            if not any(m["role"] == "tool" for m in body["messages"]):
                reviewer_reads.append(inspected)
                return tool_stream([("read_file", {"path": inspected})])
            report = submission(paths=["release.txt"])["report"]
            report["acceptance_items"][0].update(
                requirement=original, evidence_kind="inspection", evidence="Release 3 at line 1."
            )
            return json_stream(report)
        if not owner_reads and any(
            t["function"]["name"] == "read_file" for t in body.get("tools", [])
        ):
            owner_reads = True
            return tool_stream(
                [("read_file", {"path": name}) for name in ("release.txt", "other.txt")]
            )
        return chat_stream()

    async with dispatch_service(
        tmp_path, [proposal], source_assignments=[claim], main_reply=respond
    ) as (app, client, *_):
        project = tmp_path / "project"
        await profile(client, project, aliases=["Harbor"])
        (project / "release.txt").write_text("Release 3.", encoding="utf-8")
        (project / "other.txt").write_text("An unrelated record.", encoding="utf-8")
        goal = await accepted(client, await allow_dispatch(client), original, "inspect-review")
        (task,) = await dispatched(client, goal, 1)
        run = await wait_status(
            client, task["run_id"], "succeeded", database=app.state.connections.business
        )
        verify = next(p for p in reversed(run["phases"]) if p["phase"] == "verify")
        assert verify["status"] != "skipped", verify
        assert reviewer_reads == [inspected]
        entry = verify["details"]["reports"]["acceptance"]
        path = f"{ROOT}/objectives/{goal}"
        (outcome,) = (await client.get(path + "/requirements")).json()["items"]
        if inspected == "release.txt":
            assert verify["status"] == "completed"
            assert entry["report"]["status"] == "passed" and not entry["receipts"]
            assert list(entry["inspections"].values()) == [["release.txt"]]
            assert outcome["state"] == "local_verified"
            assert (await client.get(path)).json()["closure"] == "completed"
        else:
            assert entry["report"]["status"] == "blocked"
            assert any(
                "release.txt" in row["evidence"] for row in entry["report"]["acceptance_items"]
            )
            assert outcome["state"] != "local_verified"
            assert (await client.get(path)).json()["closure"] != "completed"


@pytest.mark.parametrize("inspected", ["other.txt", "release.txt"])
async def test_goal_requires_its_own_inspection_even_when_the_owner_read_both_files(
    tmp_path, inspected
):
    original = "Inspect release.txt in Harbor."
    proposal = {"outcome": "Check the release note", "workspace_reference": "Harbor"}
    claim = {"input_revision": 1, "quote": original, "owner_index": 0, "participant_indices": [0]}
    config = document()
    config["settings"]["pipeline"] = {
        "verification": {
            "checks": [
                {
                    "name": "acceptance",
                    "stage": "review",
                    "requires_process": False,
                    "instructions": "Inspect the requested release note.",
                }
            ]
        }
    }
    owner_reads, reviewer_reads = [], []

    async def respond(body):
        if schema_name(body) == "VerificationReport":
            if not any(m["role"] == "tool" for m in body["messages"]):
                reviewer_reads.append(inspected)
                calls = [("list_directory", {"path": "."})] if inspected == "release.txt" else []
                return tool_stream([*calls, ("read_file", {"path": inspected})])
            report = submission(paths=["release.txt"])["report"]
            report["acceptance_items"][0].update(requirement=original, evidence_kind="inspection")
            return json_stream(report)
        if not owner_reads and any(
            t["function"]["name"] == "read_file" for t in body.get("tools", [])
        ):
            owner_reads.extend(["other.txt", "release.txt"])
            return tool_stream([("read_file", {"path": path}) for path in owner_reads])
        return chat_stream()

    async with dispatch_service(
        tmp_path,
        [proposal],
        config=config,
        source_assignments=[claim],
        main_reply=respond,
        verification_requested=True,
    ) as (app, client, *_):
        project = tmp_path / "project"
        await profile(client, project, aliases=["Harbor"])
        for name in ("other.txt", "release.txt"):
            (project / name).write_text(name, encoding="utf-8")
        epoch = await allow_dispatch(client)
        result = await client.post(
            ROOT + "/objectives",
            headers=key("inspect-goal"),
            json={
                "database_epoch": epoch,
                "text": original,
                "execution_settings": {
                    "verification_strategy": "goal",
                    "permission_level": "workspace_full",
                },
            },
        )
        assert result.status_code == 202, result.text
        goal = result.json()["objective_id"]
        (task,) = await dispatched(client, goal, 1)
        run = await wait_status(
            client, task["run_id"], "succeeded", database=app.state.connections.business
        )
        entry = next(p for p in reversed(run["phases"]) if p["phase"] == "verify")["details"][
            "reports"
        ]["acceptance"]
        path = f"{ROOT}/objectives/{goal}"
        (outcome,) = (await client.get(path + "/requirements")).json()["items"]
        assert owner_reads == ["other.txt", "release.txt"] and reviewer_reads
        if inspected == "release.txt":
            assert entry["report"]["status"] == "passed", entry["report"]
            assert outcome["state"] == "local_verified"
            assert (await client.get(path)).json()["closure"] == "completed"
        else:
            assert entry["report"]["status"] == "blocked", entry["report"]
            assert any(
                "release.txt" in row["evidence"] for row in entry["report"]["acceptance_items"]
            )
            assert outcome["state"] != "local_verified"
            assert (await client.get(path)).json()["closure"] != "completed"
