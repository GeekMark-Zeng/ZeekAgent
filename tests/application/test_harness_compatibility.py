"""Unknown execution policies must not be reinterpreted during checkpoint recovery."""

import pytest
from pydantic import ValidationError

from zeekagent.domain.harness import HarnessPolicy
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import content_digest


def legacy():
    return RunConfiguration(
        model_ref=None,
        execution_mode="isolated",
        workspace_id="workspace",
        context_epoch=1,
        limits={},
    ).model_dump(mode="json")


def test_pre_policy_configuration_retains_its_original_serialized_shape():
    snapshot = legacy()
    assert "harness" not in snapshot
    recovered = RunConfiguration.model_validate(snapshot)
    assert content_digest(recovered.model_dump(mode="json")) == content_digest(snapshot)


def test_only_fresh_sim_developments_use_the_single_agent_policy():
    stored = {"mode": "sim", "source": "user", "version": 1}
    recovered = HarnessPolicy.model_validate(stored)
    assert recovered.model_dump(mode="json") == stored
    assert not recovered.single_agent
    assert HarnessPolicy.select(None, {}, {"harness_mode": "sim"}, ()).single_agent
    assert not HarnessPolicy.select("standard", {}, {}, ()).single_agent


def test_autonomous_policy_round_trips_without_enabling_delegation():
    stored = {"mode": "sim", "source": "workspace", "version": 3}
    policy = HarnessPolicy.model_validate(stored)
    assert policy.model_dump(mode="json") == stored
    assert policy.single_agent


@pytest.mark.parametrize("version", [0, 4, True, "1", 2.0])
def test_unknown_execution_policy_is_not_guessed(version):
    with pytest.raises(ValidationError, match="version"):
        RunConfiguration.model_validate(
            dict(legacy(), harness={"mode": "sim", "source": "draft", "version": version})
        )


def test_explicit_draft_unavailable_does_not_silently_become_standard():
    from zeekagent.domain.errors import ServiceError

    frozen = HarnessPolicy.select("sim", {}, {}, ())
    after = HarnessPolicy.select(None, {"harness_mode": "sim"}, {}, ("sim_harness",))
    assert after.mode == "standard"
    with pytest.raises(ServiceError, match="Sim is unavailable"):
        HarnessPolicy.select("sim", {}, {}, ("sim_harness",)).require_available()
    frozen.require_available()
    assert frozen.mode == "sim"
