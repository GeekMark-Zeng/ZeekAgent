"""Specialists execute through native tool subgraphs with independently visible ownership."""

import json

import httpx2
from sqlalchemy import select

from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.runtime.agent.internal.application.agents import AgentService
from zeekagent.adapters.models.internal.integrations.models import ModelFactory
from zeekagent.adapters.storage.internal.persistence.execution_tables import invocations
from zeekagent.domain.agents import AgentCreate


async def invocation_records(runs, run_id):
    async with runs.database.engine.connect() as connection:
        return list(
            (
                await connection.scalars(
                    select(invocations.c.snapshot_json).where(invocations.c.run_id == run_id)
                )
            ).all()
        )


def transport(execution, respond):
    _, driver, _, requests, *_ = execution

    async def handle(request):
        payload = json.loads(request.content)
        requests.append(payload)
        return httpx2.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            content=(await respond(payload)).encode(),
        )

    driver.factory_builder = lambda authorize: ModelFactory(
        driver.credentials, authorize, transport=httpx2.MockTransport(handle)
    )


async def question_parent(execution):
    runs, driver, *_ = execution
    await AgentService(runs.database, driver.settings).create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "zeekagent",
                    "type": "main",
                    "description": "Question routing fixture",
                    "system_prompt": "Delegate the requested investigation.",
                    "permission": "full",
                    "tools": [
                        "start_agent_task",
                        "get_agent_tasks",
                        "wait_agent_tasks",
                        "reply_agent_task",
                        "cancel_agent_task",
                        "send_agent_task_message",
                        "ask_user",
                        "report_agent_blocked",
                    ],
                    "delegation": {"enabled": True},
                },
            }
        ),
        "question-parent",
    )
    return "user:zeekagent"
