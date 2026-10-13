"""Explicit structured developer completions for graph orchestration fixtures."""

import json

from tests.integrations.test_models import event


def developer_stream(*, summary="Hello", evidence="The assigned fixture behavior was checked."):
    report = {
        "status": "ready",
        "summary": summary,
        "criteria": [{"criterion_id": "criterion-1", "status": "passed", "evidence": [evidence]}],
        "process_ids": [],
        "findings": [],
        "risks": [],
    }
    base = {
        "id": "developer_fixture",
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
                        "delta": {"role": "assistant", "content": json.dumps(report)},
                        "finish_reason": None,
                    }
                ],
            }
        )
        + event({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]})
        + "data: [DONE]\n\n"
    )
