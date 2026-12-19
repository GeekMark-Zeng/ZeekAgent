"""Pure analysis receipts are bound to the actual user message source identity."""

from types import SimpleNamespace

from zeekagent.adapters.engines.langgraph.agent.internal.planning.intent_preparation import (
    fingerprint,
)
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.task_constraints import TaskConstraintState


def test_receipt_identity_changes_with_user_message_version_or_digest():
    stage = SimpleNamespace(
        run=SimpleNamespace(
            id="run-one", turn_id="turn-one", config_digest=content_digest("config")
        )
    )
    scope = TaskConstraintState(scope_id="scope-one", sequence=1)
    source = ContextSource(id="message-one", version=1, digest=content_digest("one image"))
    original = fingerprint(stage, scope, ["Describe the attached image."], [source])

    assert original != fingerprint(
        stage, scope, ["Describe the attached image."], [source.model_copy(update={"version": 2})]
    )
    assert original != fingerprint(
        stage,
        scope,
        ["Describe the attached image."],
        [source.model_copy(update={"digest": content_digest("two images")})],
    )
