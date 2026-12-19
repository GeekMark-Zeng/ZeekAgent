"""New collaboration modes freeze policy without rewriting legacy or earlier turns."""

from tests.persistence.test_run_configuration import environment as environment
from tests.persistence.test_run_configuration import turn
from zeekagent.domain.serialization import content_digest


async def test_new_session_defaults_to_zeekagent_and_freezes_collaboration_identity(environment):
    _, resources, session_id, runs, _, _, _ = environment
    accepted = await runs.create_turn(session_id, turn(), "ultra")
    value = await runs.configuration(accepted.body["run_id"])
    assert value.task_scope_required
    assert value.agent_binding.definition.name == "zeekagent"
    assert value.development_id is not None
    assert "file_tool_version" not in value.model_dump()
    assert (await runs.get(accepted.body["run_id"])).config_digest == content_digest(
        value.model_dump(mode="json")
    )
