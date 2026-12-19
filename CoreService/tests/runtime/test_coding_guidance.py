"""Operating guidance is visible in real model requests and frozen with accepted runs."""

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_skills import system_text
from zeekagent.builtin import coding_prompts
from zeekagent.builtin.coding_prompts import PROMPT_REVISION
from zeekagent.modules.storage.internal.application.contexts import ContextService


def test_verification_guidance_focuses_on_evidence_without_implementation_workflow():
    prompt = coding_prompts.task_prompt(verification=True)
    assert "read-only verification assignment" in prompt
    assert "Required missing evidence stays blocked" in prompt
    assert "Never replay completed effects" in prompt
    assert "Implementation tasks own their" not in prompt
    assert len(prompt) < len(coding_prompts.task_prompt())


def test_engineering_guidance_preserves_data_boundaries_and_the_required_stack():
    for prompt in (
        coding_prompts.main_prompt(),
        coding_prompts.task_prompt(),
        coding_prompts.task_prompt(verification=True),
    ):
        assert "equal sort keys" in prompt
        assert "shared controllable clock" in prompt
        assert "existing-data migration assertion" in prompt
        assert "do not add unrelated edge cases or another testing layer" in prompt
        assert "home-grown compatible subset" in prompt


def test_main_guidance_prepares_delegation_without_duplicating_the_assigned_investigation():
    prompt = coding_prompts.main_prompt()
    assert "inventory and essential interfaces" in prompt
    assert "Do not complete the same investigation before delegating it" in prompt
    assert "independent review required by the acceptance criteria remains necessary" in prompt


async def test_builtin_guidance_and_input_breakdown_reach_the_observed_model_call(execution):
    runs, driver, session, requests, _, _ = execution
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert PROMPT_REVISION in system_text(requests[-1])
    context = await ContextService(runs.database).get(session_id=session)
    estimate = next(d.details for d in context.diagnostics if d.code == "context_token_estimate")
    assert estimate["system_tokens"] > estimate["conversation_tokens"] > 0
    assert estimate["tool_names"]
    assert estimate["tools_parameter_present"] is True
    assert context.agent_sources


def test_product_quality_is_shared_by_implementation_and_acceptance_without_extra_stages():
    from zeekagent.domain.verification import VerificationSettings
    from zeekagent.modules.agent.internal.verification.verification_evidence import select_checks

    for prompt in (
        coding_prompts.main_prompt(),
        coding_prompts.task_prompt(),
        coding_prompts.task_prompt(verification=True),
    ):
        assert "Visible product quality is part of a UI delivery" in prompt
        assert "rendered" in prompt and "keyboard" in prompt
        assert "subjective restyling" in prompt
        assert (
            "Explicitly requested coverage takes precedence over representative sampling" in prompt
        )
        assert "missing required journeys stay blocked" in prompt
    checks = select_checks(VerificationSettings(), ["index.html", "styles.css"], requested=False)
    assert len(checks) == 1
    assert checks[0].required and checks[0].requires_process
    assert "visual" in checks[0].instructions
    assert "test counts" in checks[0].instructions


async def test_new_builtin_guidance_does_not_rewrite_an_already_accepted_run(
    execution, monkeypatch
):
    runs, driver, session, requests, _, _ = execution
    old = await accept(runs, session)
    monkeypatch.setattr(coding_prompts, "MAIN", "LATER_RELEASE_GUIDANCE")
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(old.id)).status == "succeeded"
    assert "LATER_RELEASE_GUIDANCE" not in system_text(requests[-1])
    assert f"{PROMPT_REVISION}, compact." in system_text(requests[-1])
    new = await accept(runs, session, "new-guidance")
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(new.id)).status == "succeeded"
    assert "LATER_RELEASE_GUIDANCE" in system_text(requests[-1])
