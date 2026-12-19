"""A follow-up keeps unresolved changes in view, even with very large prior observations."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_verification_delta import trees
from tests.runtime.test_verification_items import outcome
from zeekagent.adapters.engines.langgraph.verification import verification_delta
from zeekagent.adapters.engines.langgraph.verification.verification_handoff import repair_reports
from zeekagent.domain.harness import HarnessPolicy


@pytest.mark.parametrize("length", [3000, 3900])
async def test_previous_passes_cannot_displace_outstanding_findings_or_overflow_review(
    tmp_path, monkeypatch, length
):
    store, left, right = trees(
        tmp_path, {"core.js": b"rules", "view.js": b"old"}, {"core.js": b"rules", "view.js": b"new"}
    )
    monkeypatch.setattr(
        verification_delta.PipelineSnapshots, "manifest", AsyncMock(side_effect=[left, right])
    )
    publish = AsyncMock(return_value=SimpleNamespace(id="details", digest="details-digest"))
    monkeypatch.setattr(verification_delta, "publish_context_artifact", publish)
    monkeypatch.setattr(verification_delta, "ArtifactService", lambda db, settings: None)
    parent = SimpleNamespace(
        mutations=SimpleNamespace(writes=SimpleNamespace(store=store)),
        journal=SimpleNamespace(database=None),
        settings=None,
        run=SimpleNamespace(),
        observer=SimpleNamespace(invocation_id="reviewer"),
        configuration=SimpleNamespace(harness=HarnessPolicy(mode="sim", version=2, source="draft")),
    )
    initial = outcome()
    first, second = initial["acceptance_items"]
    initial.update(status="failed", findings=["The layout is clipped."])
    initial["acceptance_items"] = [
        {**first, "requirement": f"Rule {i}", "evidence": "A" * length} for i in range(6)
    ] + [{**second, "status": "failed", "evidence": "The narrow view clipped the title."}]
    before = {"digest": "before", "snapshot_id": "one", "capture_config_digest": "same"}
    after = {**before, "digest": "after", "snapshot_id": "two"}
    encoded = await verification_delta.review_context(
        parent, before, after, previous_report=initial
    )
    assert len(encoded) <= verification_delta.INLINE_CONTEXT_CHARS
    preview = json.loads(encoded)
    assert preview["previous_review_gaps"]["findings"] == initial["findings"]
    assert preview["previous_review_gaps"]["acceptance_items"] == initial["acceptance_items"][-1:]
    assert preview["delta"]["files"][0]["patch"].endswith("-old+new")
    assert preview["previous_report_is_current_pass"] is False
    full = json.loads(publish.call_args.args[4].decode())
    assert full["previous_report"] == initial
    assert len(full["unchanged_acceptance_items"]) == 6


@pytest.mark.parametrize("case", ["rejected", "real_defect", "denied", "stale"])
async def test_repair_keeps_the_blocker_and_never_indexes_away_a_real_defect(monkeypatch, case):
    from zeekagent.adapters.engines.langgraph.context.api import context_artifacts

    publish = AsyncMock(return_value=SimpleNamespace(id="history"))
    monkeypatch.setattr(context_artifacts, "publish_context_artifact", publish)
    parent = SimpleNamespace(
        run=SimpleNamespace(generation=2),
        observer=SimpleNamespace(invocation_id="owner"),
        web=SimpleNamespace(artifacts=None),
        feedback=SimpleNamespace(permitted=AsyncMock(return_value=case != "denied")),
        configuration=SimpleNamespace(
            harness=HarnessPolicy(mode="sim", version=2, source="draft"),
            execution_scope_id=None,
            task_binding=None,
            workflow=None,
            model_binding=SimpleNamespace(profile=SimpleNamespace(tool_calling=True)),
        ),
    )
    proposed = outcome()
    proposed["acceptance_items"][0]["evidence"] = "Prior supporting checks. " * 110
    if case == "real_defect":
        proposed.update(status="failed", findings=["Incorrect price."])
    actual = outcome()
    actual.update(status="blocked", summary="Missing a supported browser check.")
    actual["acceptance_items"][1].update(status="blocked", evidence="Missing a native click.")
    reports = {
        "acceptance": {
            "report": actual,
            "stale": case == "stale",
            "failure": {
                "error": {"code": "verification_evidence_invalid", "message": "Receipt mismatch."},
                "structured_result": proposed,
            },
        }
    }
    text = await repair_reports(parent, reports)
    if case != "rejected":
        assert json.loads(text) == reports
        publish.assert_not_awaited()
        return
    assert "Missing a native click." in text and "Receipt mismatch." in text
    assert "Prior supporting checks." not in text
    assert json.loads(publish.call_args.args[4]) == reports
