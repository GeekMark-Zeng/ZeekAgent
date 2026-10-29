"""Exercise the installed SpendGuard wrapper with deterministic sidecar method doubles."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(
    0, str(Path(__file__).parents[2] / "src/modules/capabilities/models/internal/integrations")
)

from langchain_core.messages import AIMessageChunk, HumanMessage, message_to_dict
from spendguard.client import SpendGuardClient
from spendguard.integrations.langchain import SpendGuardChatModel

from sdk_worker_spendguard import spendguard_model


async def main(mode):
    events = []

    class Sidecar(SpendGuardClient):
        async def connect(self):
            events.append({"event": "connect"})

        async def handshake(self, **kwargs):
            self._handshake = SimpleNamespace(session_id="01990000-0000-7000-8000-000000000001")
            events.append({"event": "handshake", **kwargs})

        async def request_decision(self, **kwargs):
            claim = kwargs["projected_claims"][0]
            events.append(
                {"event": "pre", "claim": claim.amount_atomic, "call_id": kwargs["llm_call_id"]}
            )
            return SimpleNamespace(
                decision="DEGRADE" if mode == "degrade" else "CONTINUE",
                decision_id="decision",
                effect_hash=b"hash",
                reservation_ids=("reservation",),
            )

        async def emit_llm_call_post(self, **kwargs):
            events.append(
                {
                    "event": "post",
                    "outcome": kwargs["outcome"],
                    "estimated": kwargs["estimated_amount_atomic"],
                }
            )

        async def safe_confirm_apply_failed(self, **kwargs):
            events.append({"event": "apply_failed"})

        async def close(self):
            events.append({"event": "close"})

    class Channel:
        queue = []

        async def write(self, frame):
            if frame["kind"] == "authorize_wrapper":
                self.queue.append({"kind": "wrapper_authorized"})
            elif frame["kind"] == "delegate":
                events.append(
                    {"event": "delegate", "target": frame["target"], "options": frame["options"]}
                )
                if mode == "error":
                    self.queue.append({"kind": "delegate_error"})
                else:
                    usage = (
                        None
                        if mode == "unknown"
                        else {"input_tokens": 4, "output_tokens": 1, "total_tokens": 5}
                    )
                    self.queue.extend(
                        [
                            {
                                "kind": "delegate_chunk",
                                "message": message_to_dict(
                                    AIMessageChunk(content="Hello", usage_metadata=usage)
                                ),
                            },
                            {"kind": "delegate_end"},
                        ]
                    )

        async def read(self):
            return self.queue.pop(0)

    parameters = {
        "call_id": "01990000-0000-7000-8000-000000000002",
        "spendguard": {
            "socket_path": "/run/spendguard.sock",
            "tenant_id": "tenant",
            "budget_id": "budget",
            "window_instance_id": "window",
            "unit": {"unit_id": "tokens", "kind": "TOKEN", "token_kind": "total_token"},
            "pricing": {"pricing_version": "v1"},
            "claim_amount_atomic": "37",
        },
    }
    result = None
    failure = None
    try:
        async with spendguard_model(
            SpendGuardChatModel, parameters, {}, Channel(), Sidecar
        ) as model:
            bound = model.bind_tools(
                [
                    {
                        "type": "function",
                        "function": {
                            "name": "test",
                            "parameters": {"type": "object", "properties": {}},
                        },
                    }
                ]
            )
            result = await bound.ainvoke([HumanMessage(content="Hello")])
    except Exception as error:
        failure = type(error).__name__
    print(
        json.dumps(
            {
                "events": events,
                "text": result.text if result else None,
                "usage": result.usage_metadata if result else None,
                "error": failure,
            }
        )
    )


asyncio.run(main(sys.argv[1]))
