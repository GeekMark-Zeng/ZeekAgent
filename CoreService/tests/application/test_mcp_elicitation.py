"""Validate durable MCP answers without schema retrieval or lossy JSON parsing."""

import json

import pytest

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.resources import UserInput
from zeekagent.modules.execution.internal.application.mcp_elicitation import answer, input_schema


def schema(form=None, mode="form"):
    return input_schema(
        {
            "requests": [
                {
                    "key": "label",
                    "mode": mode,
                    "requested_schema": form
                    or {
                        "type": "object",
                        "properties": {"value": {"type": "string"}},
                        "required": ["value"],
                    },
                }
            ]
        }
    )


@pytest.mark.parametrize(
    "text",
    [
        '{"responses":{"label":{"action":"accept","content":{"value":1}}}}',
        '{"responses":{"other":{"action":"decline"}}}',
        '{"responses":{"label":{"action":"accept","content":{"value":"ok","value":"changed"}}}}',
        '{"responses":{"label":{"action":"accept","content":{"value":"ok","extra":NaN}}}}',
        '{"responses":{"label":{"action":"cancel","content":{}}}}',
    ],
)
def test_invalid_or_ambiguous_answer_is_rejected(text):
    with pytest.raises(ServiceError) as error:
        answer(schema(), UserInput(content_blocks=[{"type": "text", "text": text}]))
    assert error.value.status_code == 422


def test_form_local_references_resolve_against_the_requested_schema():
    requested = {
        "type": "object",
        "$defs": {"label": {"type": "string", "minLength": 1}},
        "properties": {"value": {"$ref": "#/$defs/label"}},
        "required": ["value"],
    }
    response = {"responses": {"label": {"action": "accept", "content": {"value": "amber"}}}}
    assert (
        answer(
            schema(requested),
            UserInput(content_blocks=[{"type": "text", "text": json.dumps(response)}]),
        )
        == response
    )


def test_url_acceptance_does_not_require_invented_form_fields():
    response = {"responses": {"label": {"action": "accept"}}}
    assert (
        answer(
            schema(mode="url"),
            UserInput(content_blocks=[{"type": "text", "text": json.dumps(response)}]),
        )
        == response
    )


def test_external_schema_reference_is_rejected_without_fetching():
    response = {"responses": {"label": {"action": "accept", "content": {"value": "amber"}}}}
    with pytest.raises(ServiceError):
        answer(
            schema({"$ref": "https://example.invalid/schema"}),
            UserInput(content_blocks=[{"type": "text", "text": json.dumps(response)}]),
        )
