"""A signed coordinator decision requires current evidence from participating workspaces."""

import asyncio
import json

import pytest

from tests.api.test_hyperagent_dispatch import (
    ROOT,
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
)
from tests.api.test_hyperagent_scoped_audits import audit_report, inferred_implementation
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_verification_pipeline import schema_name


@pytest.mark.parametrize(
    "fault",
    [
        "",
        "invalid_synthesis_citation",
        "unsupported_synthesis_decision",
        "corrected",
        "unsupported_revision",
        "unsupported_passage",
        "invalid_revision_citation",
        "dispatch_scope",
        "delivery_rollup",
        "unbound_step",
        "corrected_step_binding",
        "misplaced_source",
    ],
)
async def test_release_decision_requires_all_verified_results_and_exact_citations(tmp_path, fault):
    areas = [tmp_path / side / "project" for side in ("ledger", "restore")]
    clauses = [
        f'In "{p.as_posix()}" audit the {p.parent.name} evidence in before.csv against after.csv.'
        for p in areas
    ]
    request = "Give the release manager a go/no-go recommendation based on the findings."
    if fault == "delivery_rollup":
        request = "Finally summarize the delivery results."
    if fault == "dispatch_scope":
        request = "Give the release manager a go/no-go recommendation based on the read-only audit."
    observations = ["Ledger is short by 750 cents.", "The recovery set is missing one row."]
    published = set()
    hold = "Hold release because both controls failed."
    decision = (
        hold
        if fault
        in {
            "",
            "invalid_synthesis_citation",
            "dispatch_scope",
            "delivery_rollup",
            "unbound_step",
            "corrected_step_binding",
            "misplaced_source",
        }
        else "Ship now."
    )
    assessment = "Shipping is unsupported: both controls failed. The review needs a hold decision."
    review_prompts = []
    revision_prompts = []
    reviewed = []
    execution_receipts = []

    async def answer(body):
        prompt = str(body["messages"])
        if schema_name(body) == "SynthesisReview":
            payload = json.loads("{" + body["messages"][-1]["content"].rsplit("\n{", 1)[1])
            draft = payload["decision"]
            assert all(text in prompt for text in observations)
            reviewed.append(draft)
            claims = payload.get("claims", [])
            if not claims:
                return json_stream(
                    dict(supported=False, assessment="Citations lack a statement identity.")
                )
            assert [c["text"] for c in claims] == [
                draft,
                "Resolve both discrepancies before release.",
            ]
            assert draft in {decision, hold, "Proceed despite the missing row."}
            retry_binding = fault == "corrected_step_binding" and len(reviewed) == 2
            if retry_binding:
                assert payload["claim_binding"]["missing_claim_numbers"] == [2]
                assert [
                    entry["claim_number"] for entry in payload["claim_binding"]["existing_support"]
                ] == [1]
            if fault in {"dispatch_scope", "delivery_rollup"}:
                execution_receipts.extend(r.get("execution", {}) for r in payload["reports"])
                if not all(
                    r.get("permission_level") == "workspace_readonly" for r in execution_receipts
                ):
                    return json_stream(
                        dict(supported=False, assessment="The permission is not evidenced.")
                    )
            return json_stream(
                dict(
                    supported=draft == hold,
                    assessment=assessment,
                    support=[
                        dict(
                            claim_number=c["number"],
                            citations=[
                                dict(
                                    source_number=i,
                                    passage_number=99 if fault == "misplaced_source" else 1,
                                )
                                for i in [1, 2]
                            ],
                        )
                        for c in claims
                        if fault not in {"unbound_step", "corrected_step_binding"}
                        or c["number"] == (2 if retry_binding else 1)
                    ]
                    if draft == hold
                    else [],
                    **({"issue": "unsupported_action"} if fault == "unsupported_revision" else {}),
                    **({"issue": "citation_mismatch"} if fault == "unsupported_passage" else {}),
                )
            )
        if schema_name(body) == "HyperSynthesisAdvice":
            payload = json.loads("{" + body["messages"][-1]["content"].rsplit("\n{", 1)[1])
            revision = payload.get("revision")
            draft = decision
            if revision:
                revision_prompts.append(prompt)
                assert revision["assessment"] == assessment
                assert revision["rejected"]["summary"] == decision
                if fault in {"unsupported_revision", "unsupported_passage"}:
                    draft = "Proceed despite the missing row."
                elif fault != "unsupported_synthesis_decision":
                    draft = hold
            else:
                review_prompts.append(prompt)
            facts = [r["passages"]["1"] for r in payload["reports"]]
            assert set(facts) == set(observations)
            bad_citation = fault == "invalid_synthesis_citation" or (
                revision and fault == "invalid_revision_citation"
            )
            return json_stream(
                dict(
                    summary=draft,
                    next_steps=["Resolve both discrepancies before release."],
                    source_numbers=[1, 2],
                    citations=[
                        dict(
                            source_number=i,
                            passage_number=99 if bad_citation and i == 1 else 1,
                        )
                        for i in range(1, len(facts) + 1)
                    ],
                    status="answered",
                )
            )
        index = 1 if "restore evidence" in prompt or "Audit restore data" in prompt else 0
        files = ["before.csv", "after.csv"]
        if schema_name(body) == "VerificationReport":
            if not any(m["role"] == "tool" for m in body["messages"]):
                return tool_stream([("read_file", {"path": name}) for name in files])
            report = audit_report(clauses[index], files, observations[index])
            if "Recorded result publication" not in prompt or "hreport_" not in prompt:
                report.update(status="blocked", summary="No receipt for the claimed handoff.")
            return json_stream(report)
        if index not in published and any(
            t["function"]["name"] == "report_to_coordinator" for t in body.get("tools", [])
        ):
            published.add(index)
            return tool_stream(
                [("report_to_coordinator", {"kind": "result", "summary": observations[index]})]
            )
        return chat_stream()

    proposals = [
        dict(outcome=f"Audit {p.parent.name} data", workspace_reference=str(p)) for p in areas
    ]
    claims = [
        dict(input_revision=1, quote=c, owner_index=i, participant_indices=[i])
        for i, c in enumerate(clauses)
    ]
    if fault == "delivery_rollup":
        proposals.append(dict(outcome="Summarize the delivery results.", workspace_reference=None))
        claims.append(dict(input_revision=1, quote=request, owner_index=2, participant_indices=[2]))
    async with dispatch_service(
        tmp_path,
        proposals,
        main_reply=answer,
        source_assignments=claims,
        intent_reply=inferred_implementation,
    ) as (_app, client, *_):
        for area in areas:
            await register(client, area)
            for name in ("before.csv", "after.csv"):
                (area / name).write_text("value\n1\n", encoding="utf-8")
        instruction = [request, *clauses]
        if fault == "delivery_rollup":
            instruction.append("Both workspaces may read and write within their own directories.")
        goal = await accepted(
            client, await allow_dispatch(client), "\n".join(instruction), "release"
        )
        url = f"{ROOT}/objectives/{goal}"
        first = (await client.get(url)).json()
        assert first.get("synthesis", {}).get("requirements") == [request]
        assert first["title"].startswith(request)
        async with asyncio.timeout(40):
            while True:
                obj = (await client.get(url)).json()
                if obj["closure"] == "completed" or obj["synthesis"]["status"] == "blocked":
                    break
                await asyncio.sleep(0.12)
        assert len(review_prompts) == 1
        assert len(revision_prompts) == int(decision != hold)
        expected_reviews = [] if fault == "invalid_synthesis_citation" else [decision]
        if fault in {"corrected", "unsupported_revision", "unsupported_passage"}:
            expected_reviews.append(
                hold if fault == "corrected" else "Proceed despite the missing row."
            )
        if fault in {"corrected_step_binding", "unbound_step"}:
            expected_reviews.append(hold)
        assert reviewed == expected_reviews
        if fault and fault not in {
            "corrected",
            "dispatch_scope",
            "delivery_rollup",
            "corrected_step_binding",
        }:
            assert obj["closure"] == "open" and not obj.get("completion")
            assert obj["synthesis"]["reason"] == {
                "invalid_revision_citation": "invalid_synthesis_citation",
                "unsupported_revision": "synthesis_unsupported_action",
                "unbound_step": "synthesis_claim_bindings_incomplete",
                "unsupported_passage": "synthesis_unsupported_citation",
                "misplaced_source": "invalid_synthesis_citation",
            }.get(fault, fault)
            return
        receipt = obj["completion"]
        assert receipt["outcome_count"] == len(areas) + 1
        history = url + "/deliveries/" + receipt["id"] + "/outcomes"
        outcomes = (await client.get(history)).json()["items"]
        assert [row["state"] for row in outcomes] == [
            "local_verified",
            "local_verified",
            "coordinator_verified",
        ]
        assert outcomes[-1]["synthesis"]["summary"] == hold
        assert receipt["synthesis"]["summary"] == hold
        assert sorted(c["quote"] for c in receipt["synthesis"]["citations"]) == sorted(observations)
        assert all(c["claim_numbers"] == [1, 2] for c in receipt["synthesis"]["citations"])
        refs = [c["source"] for c in receipt["synthesis"]["citations"]]
        if fault in {"dispatch_scope", "delivery_rollup"}:
            assert {(r["run_id"], r["generation"]) for r in execution_receipts} == {
                (r["run_id"], r["generation"]) for r in refs
            }
            assert {r["status"] for r in execution_receipts} == {"succeeded"}
        assert len({r["run_id"] for r in refs}) == 2
        assert all(r["digest"] and r["version"] == 1 and r["kind"] == "result" for r in refs)
        context = await client.get(url + "/context")
        cleared = await client.post(
            url + "/context/clear",
            headers={"If-Match": context.headers["etag"], "Idempotency-Key": "clear-after-signoff"},
            json={"database_epoch": (await client.get(ROOT)).json()["database_epoch"]},
        )
        assert cleared.status_code == 200
        assert (await client.get(url)).json()["completion"]["id"] == receipt["id"]
        workspace = "/api/v1/workspaces/" + refs[0]["workspace_id"]
        version = (await client.get(workspace)).headers["etag"]
        archived = await client.patch(
            workspace, json={"archived": True}, headers={"If-Match": version}
        )
        assert archived.status_code == 200
        reopened = (await client.get(url)).json()
        assert reopened["closure"] == "open" and not reopened.get("completion")
        assert not reopened["synthesis"].get("summary")
        previous = (await client.get(history)).json()["items"][-1]
        assert previous["state"] == "evidence_stale" and not previous.get("synthesis")
