"""Fragmented tool calls in the three supported provider wire formats."""

import asyncio

import httpx2

from tests.integrations.test_models import event

ARGUMENTS = '{"path":"file.txt"}'
PARTS = ('{"path":', '"file.txt"}')


class GatedToolStream(httpx2.AsyncByteStream):
    """Keep the provider open until the consumer captures the first argument prefix."""

    def __init__(self, protocol):
        self.protocol = protocol
        self.release = asyncio.Event()

    async def __aiter__(self):
        frames = tool_frames(self.protocol)
        boundary = 1 if self.protocol == "openai_chat" else 3
        yield "".join(frames[:boundary]).encode()
        async with asyncio.timeout(10):
            await self.release.wait()
        yield "".join(frames[boundary:]).encode()


def tool_frames(protocol, *, name="read_file", parts=PARTS):
    if protocol == "openai_chat":
        base = {
            "id": "chat_tools",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "test-model",
        }
        frames = []
        for index, part in enumerate(parts):
            call = {"index": 0, "function": {"arguments": part}}
            if index == 0:
                call.update(id="call_one", type="function")
                call["function"]["name"] = name
            frames.append(
                event(
                    {
                        **base,
                        "choices": [
                            {"index": 0, "delta": {"tool_calls": [call]}, "finish_reason": None}
                        ],
                    }
                )
            )
        frames.append(
            event({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]})
        )
        return [*frames, "data: [DONE]\n\n"]
    if protocol == "anthropic_messages":
        frames = [
            {
                "type": "message_start",
                "message": {
                    "id": "msg_tools",
                    "type": "message",
                    "role": "assistant",
                    "model": "test-model",
                    "content": [],
                    "stop_reason": None,
                    "stop_sequence": None,
                    "usage": {"input_tokens": 4, "output_tokens": 0},
                },
            },
            {
                "type": "content_block_start",
                "index": 0,
                "content_block": {
                    "type": "tool_use",
                    "id": "call_one",
                    "name": name,
                    "input": {},
                },
            },
            *[
                {
                    "type": "content_block_delta",
                    "index": 0,
                    "delta": {"type": "input_json_delta", "partial_json": part},
                }
                for part in parts
            ],
            {"type": "content_block_stop", "index": 0},
            {
                "type": "message_delta",
                "delta": {"stop_reason": "tool_use", "stop_sequence": None},
                "usage": {"output_tokens": 5},
            },
            {"type": "message_stop"},
        ]
        return [event(frame, frame["type"]) for frame in frames]
    item = {
        "id": "fc_one",
        "call_id": "call_one",
        "type": "function_call",
        "name": name,
        "arguments": "".join(parts),
        "status": "completed",
    }
    response = {
        "id": "resp_tools",
        "object": "response",
        "created_at": 1,
        "model": "test-model",
        "status": "completed",
        "output": [item],
        "error": None,
        "incomplete_details": None,
        "parallel_tool_calls": True,
        "metadata": {},
        "tools": [],
        "tool_choice": "auto",
        "usage": {
            "input_tokens": 4,
            "output_tokens": 5,
            "total_tokens": 9,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 0},
        },
    }
    frames = [
        {
            "type": "response.created",
            "response": {**response, "status": "in_progress", "output": [], "usage": None},
        },
        {
            "type": "response.output_item.added",
            "output_index": 0,
            "item": {**item, "arguments": "", "status": "in_progress"},
        },
        *[
            {
                "type": "response.function_call_arguments.delta",
                "output_index": 0,
                "item_id": "fc_one",
                "delta": part,
            }
            for part in parts
        ],
        {
            "type": "response.function_call_arguments.done",
            "output_index": 0,
            "item_id": "fc_one",
            "arguments": "".join(parts),
            "name": name,
        },
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": response},
    ]
    return [
        event({**frame, "sequence_number": index}, frame["type"])
        for index, frame in enumerate(frames)
    ]
