"""A fresh, explicitly issued read-only audit goes to the normal planner without a chat detour."""

import json

import httpx2
import pytest

from tests.api.test_hyperagent_conversation_turns import (
    send,
    settled,
    submitted_conversation_schema,
)
from tests.api.test_hyperagent_objectives import ROOT, enable_coordination, open_local
from tests.api.test_hyperagent_planning import document, wait_plan, write
from tests.api.test_hyperagent_workspace_profiles import profile
from tests.runtime.test_intent_pipeline import json_stream
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app

FRAME = "\u8bf7\u7ec4\u7ec7\u4e00\u6b21\u8de8\u5de5\u4f5c\u533a\u7248\u672c\u8bc4\u5ba1\u3002"
ORDER = (
    "\u73b0\u5728\u6d3e\u5de5\uff0c\u4fdd\u6301\u53ea\u8bfb\uff0c"
    "\u7ed9\u51fa\u4e0a\u7ebf\u6216\u6682\u7f13\u5efa\u8bae\u3002"
)


async def talk(tmp_path, transform, disabled=False):
    write(tmp_path, document())
    roots = [tmp_path / name / "project" for name in ("pricing", "receipts")]
    paths = [root.as_posix() for root in roots]
    clauses = [
        f"\u5728\u201c{paths[0]}\u201d\u6838\u5bf9 ledger.csv\u3002",
        f'In "{paths[1]}" check restored rows.',
    ]
    calls = []

    async def respond(request):
        body = json.loads(request.content)
        fields = submitted_conversation_schema(body)["properties"]
        if "proposals" in fields:
            calls.append("plan")
            output = {
                "summary": "Review release gates",
                "proposals": [
                    {"outcome": clause, "workspace_reference": path}
                    for clause, path in zip(clauses, paths, strict=True)
                ],
                "dependencies": [],
            }
        else:
            calls.append("conversation")
            answer = {"kind": "clarify", "text": "Could you paste the files?"}
            output = {"decision": answer} if "decision" in fields else answer
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=json_stream(output).encode()
        )

    flags = ("simplified_execution",) if disabled else ()
    app = create_app(
        AppSettings(data_dir=tmp_path, harness_disabled=flags),
        model_transport=httpx2.MockTransport(respond),
    )
    async with app.router.lifespan_context(app), open_local(app) as client:
        await enable_coordination(client)
        for root in roots:
            await profile(client, root)
        epoch = (await client.get(ROOT)).json()["database_epoch"]
        message = transform("\n".join([FRAME + ORDER, *clauses]))
        turn = await settled(client, await send(client, epoch, message, "review-job"))
        if turn["status"] == "delegated":
            detail = await wait_plan(client, turn["objective_id"], ("proposed", "blocked"))
            assert detail["planning"]["status"] == "proposed", detail["planning"]
            assert detail["synthesis"]["requirements"] == [ORDER]
            sources = detail["planning"]["plan"]["source_assignments"]
            assert {s["quote"]: s["owner_index"] for s in sources} == dict(
                zip(clauses, (0, 1), strict=True)
            )
        else:
            assert not (await client.get(ROOT + "/objectives")).json()["items"]
        return turn["status"], calls


async def test_immediate_addressed_readonly_audit_reaches_planning_without_requesting_file_contents(
    tmp_path,
):
    assert await talk(tmp_path, lambda s: s) == ("delegated", ["plan"])


@pytest.mark.parametrize(
    "case", ["question", "fenced", "withheld", "conditional", "ambiguous", "disabled"]
)
async def test_audit_router_does_not_infer_authority_for_other_messages(tmp_path, case):
    def transform(s):
        if case == "question":
            return s.replace(ORDER[-1], "\uff1f", 2)
        if case == "fenced":
            return "~~~\n" + s + "\n~~~"
        if case == "withheld":
            return s + "\nDo not dispatch."
        if case == "conditional":
            return s.replace(ORDER[-1] + "\n", " only after I approve.\n")
        if case == "ambiguous":
            return s + "\nAnother work item may be needed."
        return s

    assert await talk(tmp_path, transform, case == "disabled") == ("clarify", ["conversation"])
