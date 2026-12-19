"""Schema diagnostics identify valid field names without echoing supplied values."""

from zeekagent.domain.schema_validation import schema_validation_message


def test_unexpected_fields_explain_the_nested_objects_declared_fields_without_values():
    message = schema_validation_message(
        {
            "type": "object",
            "properties": {"target": {"type": "string"}, "text": {"type": "string"}},
            "additionalProperties": False,
        },
        {"target": "private-target", "text": "private-content", "arguments": "private-value"},
        path="calls[3].arguments",
    )
    assert message is not None
    assert "calls[3].arguments" in message
    assert 'Declared fields: "target", "text"' in message
    assert all(
        value not in message for value in ["private-target", "private-content", "private-value"]
    )


def test_pattern_properties_remain_valid_and_are_explained_without_a_field_value():
    schema = {
        "type": "object",
        "patternProperties": {"^meta_": {"type": "string"}},
        "additionalProperties": False,
    }
    assert schema_validation_message(schema, {"meta_name": "private-value"}) is None
    message = schema_validation_message(schema, {"other": "private-value"})
    assert message is not None
    assert "patternProperties" in message
    assert "private-value" not in message
