"""Cohere V2 wire fixtures shared by native SDK and HTTP lifecycle tests."""

import httpx2

from tests.integrations.test_models import event


def cohere_response(text="Hello", *, tool=False, reasoning=None, usage=True):
    frames = [{"type": "message-start", "id": "cohere-response"}]
    if reasoning is not None:
        frames.append(
            {
                "type": "content-delta",
                "index": 0,
                "delta": {"message": {"content": {"thinking": reasoning}}},
            }
        )
    if tool:
        frames.extend(
            [
                {
                    "type": "tool-call-start",
                    "index": 0,
                    "delta": {
                        "message": {
                            "tool_calls": {
                                "id": "call_native",
                                "type": "function",
                                "function": {"name": "double", "arguments": ""},
                            }
                        }
                    },
                },
                {
                    "type": "tool-call-delta",
                    "index": 0,
                    "delta": {
                        "message": {"tool_calls": {"function": {"arguments": '{"value":6}'}}}
                    },
                },
                {"type": "tool-call-end", "index": 0},
            ]
        )
    else:
        frames.append(
            {
                "type": "content-delta",
                "index": 1 if reasoning is not None else 0,
                "delta": {"message": {"content": {"text": text}}},
            }
        )
    frames.append(
        {
            "type": "message-end",
            "delta": {
                "finish_reason": "TOOL_CALL" if tool else "COMPLETE",
                "usage": {
                    "tokens": {"input_tokens": 4, "output_tokens": 1},
                    "billed_units": {"input_tokens": 40, "output_tokens": 10},
                }
                if usage
                else None,
            },
        }
    )
    return httpx2.Response(
        200, headers={"content-type": "text/event-stream"}, text="".join(map(event, frames))
    )
