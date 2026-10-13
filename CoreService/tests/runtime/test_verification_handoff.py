"""Strategy handoffs preserve repair limits and revalidate saved check inputs."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from tests.runtime.test_verification_graph import report
from zeekagent.domain.pipeline import IntentDecision
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import VerificationCheck, VerificationSettings
from zeekagent.runtime.verification_stage import VerificationStage


def stage(handoff):
    parent = SimpleNamespace(
        configuration=SimpleNamespace(
            collaboration_mode="deepbuild",
            handoff_context=handoff,
        )
    )
    settings = VerificationSettings(
        checks=[
            VerificationCheck(
                name="review",
                agent="code-reviewer",
                stage="review",
                instructions="Check correctness.",
                requires_process=False,
            )
        ]
    )
    value = VerificationStage(SimpleNamespace(parent=parent, tasks=None), settings, AsyncMock())
    value.capture = AsyncMock(
        return_value={
            "snapshot_id": "current",
            "digest": "current",
            "capture_config_digest": "settings",
        }
    )
    value.changed = AsyncMock(
        side_effect=lambda before, after: (
            [] if before["snapshot_id"] == after["snapshot_id"] else ["app.py"]
        )
    )
    value.phase = AsyncMock()
    value.pause = AsyncMock(return_value=[])
    value.summary = AsyncMock(return_value=[])
    return value


def input_state():
    return {
        "verification_baseline": {"snapshot_id": "original"},
        "intent": IntentDecision(
            intent="code_change",
            complexity="simple",
            estimated_files=1,
            needs_plan=False,
            needs_verification=True,
            suggested_sub_agents=[],
            reason="Complete the accepted goal.",
        ).model_dump(mode="json"),
        "messages": [],
    }


async def test_switch_does_not_reset_consumed_repair_attempts():
    value = stage({"used_repairs": 2})
    value.check = AsyncMock(
        side_effect=lambda check, state: {
            "name": check.name,
            "report": report("failed"),
            "snapshot": state["snapshot"],
        }
    )
    await value.execute(input_state())
    assert value.repair_callback.await_count == 1
    assert value.pause.await_count == 1


async def test_handoff_does_not_repeat_an_already_coordinated_environment_request():
    value = stage({"execution_round": 1, "coordinated_requests": ["command-identity"]})
    value.coordinate_callback = AsyncMock(return_value=[])
    value.check = AsyncMock(
        side_effect=lambda check, state: {
            "name": check.name,
            "report": report("blocked"),
            "snapshot": state["snapshot"],
            "execution_requests": [{"id": "command-identity"}],
        }
    )
    await value.execute(input_state())
    value.coordinate_callback.assert_not_awaited()
    value.repair_callback.assert_not_awaited()
    value.pause.assert_awaited_once()


@pytest.mark.parametrize("changed", [False, True])
async def test_saved_report_is_reused_only_while_its_inputs_are_unchanged(changed):
    previous = {
        "name": "review",
        "report": report(),
        "snapshot": {
            "snapshot_id": "old" if changed else "current",
            "digest": "old" if changed else "current",
            "capture_config_digest": "settings",
        },
    }
    value = stage({"verification_reports": {"review": previous}})
    previous["check_digest"] = content_digest(value.settings.checks[0].model_dump(mode="json"))
    value.check = AsyncMock(
        side_effect=lambda check, state: {
            "name": check.name,
            "report": report(),
            "snapshot": state["snapshot"],
        }
    )
    await value.execute(input_state())
    assert value.check.await_count == int(changed)
    value.repair_callback.assert_not_awaited()


async def test_changed_check_contract_requires_fresh_verification_after_handoff():
    value = stage({})
    check = value.settings.checks[0]
    value.parent.configuration.handoff_context["verification_reports"] = {
        "review": {
            "name": "review",
            "report": report(),
            "snapshot": await value.capture(),
            "check_digest": content_digest(
                check.model_copy(update={"instructions": "A different requirement."}).model_dump(
                    mode="json"
                )
            ),
        }
    }
    value.check = AsyncMock(
        side_effect=lambda check, state: {
            "name": check.name,
            "report": report(),
            "snapshot": state["snapshot"],
        }
    )
    await value.execute(input_state())
    value.check.assert_awaited_once()
    value.repair_callback.assert_not_awaited()
