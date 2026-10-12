"""New collaboration modes freeze policy without rewriting legacy or earlier turns."""

from tests.persistence.test_run_configuration import environment as environment
from tests.persistence.test_run_configuration import turn
from zeekagent.domain.resources import SessionPatch
from zeekagent.domain.serialization import content_digest


async def test_new_session_defaults_to_deepbuild_and_freezes_collaboration_identity(environment):
    _, resources, session_id, runs, _, _, _ = environment
    accepted = await runs.create_turn(session_id, turn(), "ultra")
    value = await runs.configuration(accepted.body["run_id"])
    assert value.collaboration_mode == "deepbuild"
    assert value.agent_binding.definition.name == "deepbuild"
    assert value.development_id is not None
    assert "file_tool_version" not in value.model_dump()
    assert (await runs.get(accepted.body["run_id"])).config_digest == content_digest(
        value.model_dump(mode="json")
    )


async def test_mode_switch_only_changes_later_runs_and_retains_development_ownership(environment):
    _, resources, session_id, runs, _, _, _ = environment
    first = await runs.create_turn(session_id, turn(mode="ultrabuild"), "first")
    frozen = await runs.configuration(first.body["run_id"])
    session = await resources.get_session(session_id)
    await resources.update_session(session_id, SessionPatch(mode="deepbuild"), session.version)
    second = await runs.create_turn(session_id, turn(), "second")
    deep = await runs.configuration(second.body["run_id"])
    assert deep.collaboration_mode == "deepbuild"
    assert deep.development_id == frozen.development_id
    assert "developer" not in {item.agent.definition.name for item in deep.subagent_bindings}
    assert (await runs.configuration(first.body["run_id"])).collaboration_mode == "ultrabuild"
