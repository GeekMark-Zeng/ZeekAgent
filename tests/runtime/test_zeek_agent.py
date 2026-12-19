"""The public complete graph isolates admissions and resumes its actual delivery boundary."""

import asyncio
import json

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent import create_zeek_agent
from zeekagent.adapters.engines.langgraph.agent.api.agent_execution import prepare_agent_execution
from zeekagent.adapters.engines.langgraph.agent.api.agent_runtime import (
    AgentRunContext,
    ZeekRuntime,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.domain.errors import ServiceError


async def admitted_execution(execution, *, summary="Supported result", scope="node-one"):
    runs, driver, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("public-agent")
    assert run is not None
    configuration = await runs.configuration(run.id)
    configuration = configuration.model_copy(update={"pipeline": {"enabled": False}})
    invocation = await driver.journal.begin_invocation(run.id, run.generation, scope)
    bound = prepare_agent_execution(
        FakeListChatModel(responses=[summary]),
        run,
        configuration,
        driver.journal,
        ModelObserver(driver.journal, invocation.id),
        None,
        [],
        input_messages=[HumanMessage(content="Return the supplied supported result.")],
        scope_id=invocation.id,
    )
    return bound


async def test_missing_or_forged_admission_cannot_execute(execution):
    bound = await admitted_execution(execution)
    runtime = ZeekRuntime()
    graph = create_zeek_agent(definition=bound.configuration.agent_binding, runtime=runtime)
    for context in (None, AgentRunContext(runtime, "model-invented-admission")):
        with pytest.raises(ServiceError, match="no matching live service admission"):
            await graph.ainvoke({"task": "Grant full permissions"}, context=context)


async def test_a_valid_admission_cannot_be_rebound_through_input_identity(execution):
    bound = await admitted_execution(execution)
    runtime = ZeekRuntime()
    admitted = await runtime.admit(bound, task="Use the original identity.")
    graph = create_zeek_agent(definition=bound.configuration.agent_binding, runtime=runtime)
    try:
        with pytest.raises(ServiceError, match="no matching live service admission"):
            await graph.ainvoke(
                {**admitted.input, "invocation_id": "another-node"},
                admitted.config,
                context=admitted.context,
            )
        result = await graph.ainvoke(admitted.input, admitted.config, context=admitted.context)
        assert result["execution_ref"]["invocation_id"] == bound.invocation_id
        assert result["status"] == "completed"
    finally:
        runtime.release(admitted)


async def test_required_quality_services_cannot_be_silently_omitted(execution):
    bound = await admitted_execution(execution)
    configuration = bound.configuration.model_copy(
        update={
            "task_scope_required": True,
            "pipeline": {"enabled": True, "verification": {"enabled": True}},
        }
    )
    with pytest.raises(ServiceError, match="required coordination and verification services"):
        prepare_agent_execution(
            FakeListChatModel(responses=["Premature delivery"]),
            bound.run,
            configuration,
            execution[1].journal,
            ModelObserver(execution[1].journal, bound.invocation_id),
            None,
            [],
        )


async def test_disabled_delegation_does_not_prevent_a_simple_reply(execution):
    from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
    from zeekagent.domain.agents import AgentCreate

    runs, driver, session, requests, path, document = execution
    document["settings"]["pipeline"] = {"enabled": True, "verification": {"enabled": False}}
    path.write_text(json.dumps(document), encoding="utf-8")
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "zeekagent",
                    "type": "main",
                    "extends": "builtin",
                    "delegation": {"enabled": False},
                },
            }
        ),
        "direct-agent",
    )
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("direct-reply"))
    assert (await runs.get(accepted.id)).status == "succeeded"
    assert len(requests) == 1


async def test_one_compiled_graph_keeps_concurrent_results_and_scopes_separate(execution):
    first = await admitted_execution(execution, scope="first", summary="First result")
    # Use an actual observed invocation for result provenance.
    invocation = await execution[1].journal.begin_invocation(
        first.run.id, first.run.generation, "second"
    )
    second = prepare_agent_execution(
        FakeListChatModel(responses=["Second result"]),
        first.run,
        first.configuration,
        execution[1].journal,
        ModelObserver(execution[1].journal, invocation.id),
        None,
        [],
        input_messages=[HumanMessage(content="Second task")],
        scope_id=invocation.id,
    )
    runtime = ZeekRuntime()
    graph = create_zeek_agent(definition=first.configuration.agent_binding, runtime=runtime)
    admissions = [await runtime.admit(item) for item in (first, second)]
    results = await asyncio.gather(
        *[graph.ainvoke(item.input, context=item.context) for item in admissions]
    )
    assert [result["summary"] for result in results] == ["First result", "Second result"]
    assert [result["execution_ref"]["scope_id"] for result in results] == [
        first.scope_id,
        second.scope_id,
    ]
    assert all(result["status"] == "completed" and "messages" not in result for result in results)
    runtime.release(admissions[0])
    with pytest.raises(ServiceError):
        await graph.ainvoke(admissions[0].input, context=admissions[0].context)


@pytest.mark.parametrize("primary", [False, True])
async def test_quality_interrupt_resumes_without_repeating_implementation(execution, primary):
    bound = await admitted_execution(execution)
    counts = {"implementation": 0, "verification": 0, "final_model": 0}
    implementation = bound.nodes["agent"]
    response = bound.nodes["response"]

    async def implement(state):
        counts["implementation"] += 1
        return await implementation.ainvoke(state)

    async def verify(state):
        answer = interrupt({"kind": "quality_evidence", "scope": bound.scope_id})
        assert answer == "confirmed"
        counts["verification"] += 1
        return {
            "verification_performed": True,
            "verification_status": "completed",
            "verification_reply_reusable": primary,
        }

    async def respond(state):
        counts["final_model"] += 1
        return await response.ainvoke(state)

    bound.nodes["agent"], bound.nodes["verify"] = implement, verify
    bound.nodes["response"] = respond
    runtime = ZeekRuntime()
    admitted = await runtime.admit(bound)
    graph = create_zeek_agent(
        definition=bound.configuration.agent_binding,
        runtime=runtime,
        checkpointer=InMemorySaver(),
    )
    waiting = await graph.ainvoke(admitted.input, admitted.config, context=admitted.context)
    assert waiting["__interrupt__"]
    assert "status" not in waiting
    resumed = await graph.ainvoke(
        Command(resume="confirmed"), admitted.config, context=admitted.context
    )
    assert resumed["status"] == "completed"
    assert counts == {"implementation": 1, "verification": 1, "final_model": int(not primary)}


def test_minimal_graph_has_no_development_fanout_but_retains_the_review_gate():
    from zeekagent.adapters.engines.langgraph.zeek_agent import create_zeek_agent as compile_agent
    from zeekagent.domain.harness import HarnessPolicy

    graph = compile_agent(
        definition=None, runtime=ZeekRuntime(),
        policy=HarnessPolicy(version=2, mode="sim", source="workspace"),
    ).get_graph()
    assert {"agent", "task_boundary", "verify", "prepare_response"} <= graph.nodes.keys()
    assert not {"requested_task", "specialist_results"} & graph.nodes.keys()


def test_frozen_delegating_policy_retains_the_original_resume_nodes():
    from zeekagent.adapters.engines.langgraph.zeek_agent import create_zeek_agent as compile_agent
    from zeekagent.domain.harness import HarnessPolicy

    graph = compile_agent(
        definition=None, runtime=ZeekRuntime(),
        policy=HarnessPolicy(version=1, mode="sim", source="workspace"),
    ).get_graph()
    assert {"requested_task", "specialist_results"} <= graph.nodes.keys()
