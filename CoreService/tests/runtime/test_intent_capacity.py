"""Intent requests use declared model capacity and preserve frozen model selection."""

import json

import pytest

from tests.integrations.test_models import chat_stream, event
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.domain.runs import TurnCreate


def reasoning_only_stream(tokens: int) -> str:
    base = {
        "id": "reasoning-only",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": "test-model",
    }
    return (
        event(
            {
                **base,
                "choices": [
                    {
                        "index": 0,
                        "delta": {
                            "role": "assistant",
                            "reasoning_content": "Analyzing the current request.",
                        },
                        "finish_reason": None,
                    }
                ],
            }
        )
        + event(
            {
                **base,
                "choices": [
                    {
                        "index": 0,
                        "delta": {},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 40,
                    "completion_tokens": tokens,
                    "total_tokens": tokens + 40,
                },
            }
        )
        + "data: [DONE]\n\n"
    )


async def test_intent_request_preserves_full_output_for_the_structured_decision(
    execution, tmp_path
):
    runs, driver, _, requests, path, document = execution
    session = await workspace_session(execution, tmp_path / "project")
    document["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"] = 8192
    document["providers"]["test"]["definition"]["model_profiles"][0]["context_window_tokens"] = (
        32768 + 8192
    )
    document["settings"]["pipeline"] = {"intent": "always"}
    path.write_text(json.dumps(document), encoding="utf-8")

    async def respond(payload):
        if len(requests) == 1:
            limit = payload.get("max_completion_tokens", payload.get("max_tokens", 0))
            value = decision()
            if "task_constraint" not in json.dumps(payload.get("response_format", {})):
                value.pop("task_constraint")
            return reasoning_only_stream(limit) if limit <= 512 else json_stream(value)
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Continue."}]}),
        "intent-capacity-default",
    )
    await driver.execute(await runs.claim("intent-capacity"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "succeeded"
    assert next(p for p in run.phases if p.phase == "intent").intent.intent == "code_change"
    assert len(requests) == 2
    assert requests[0].get("max_completion_tokens", requests[0].get("max_tokens")) == 8192


@pytest.mark.parametrize("model_limit,expected", [(8192, 8192), (128, 128), (32000, 32000)])
async def test_intent_model_capacity_stays_frozen_after_settings_change(
    execution, tmp_path, model_limit, expected
):
    runs, driver, _, requests, path, document = execution
    session = await workspace_session(execution, tmp_path / "project")
    document["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"] = (
        model_limit
    )
    document["providers"]["test"]["definition"]["model_profiles"][0]["context_window_tokens"] = (
        16384 + model_limit
    )
    document["settings"]["pipeline"] = {
        "intent": "always",
    }
    path.write_text(json.dumps(document), encoding="utf-8")

    async def respond(payload):
        return reasoning_only_stream(expected)

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Continue."}]}),
        "intent-capacity-explicit",
    )
    document["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"] = 8192
    path.write_text(json.dumps(document), encoding="utf-8")
    await driver.execute(await runs.claim("intent-capacity"))
    run = await runs.get(accepted.body["run_id"])
    assert run.status == "failed"
    phase = next(item for item in run.phases if item.phase == "intent")
    assert "declared output capacity" in phase.reason
    assert phase.details["error"]["details"]["reason"] == "response_truncated"
    assert len(requests) == 2
    assert requests[0].get("max_completion_tokens", requests[0].get("max_tokens")) == expected
    assert (await runs.configuration(run.id)).model_binding.profile.max_output_tokens == model_limit
