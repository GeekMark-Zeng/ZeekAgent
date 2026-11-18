"""Measure the tool declarations exposed by the selected chat model's local binding."""

from typing import Any

from langchain.agents.middleware import ModelRequest


def estimate_parameters(request: ModelRequest[Any]) -> dict[str, Any]:
    tools = request.tools
    bind_tools = getattr(request.model, "bind_tools", None)
    if tools and callable(bind_tools):
        try:
            bound = bind_tools(tools)
        except (NotImplementedError, TypeError, ValueError):
            pass
        else:
            options = getattr(bound, "kwargs", None)
            formatted = options.get("tools") if isinstance(options, dict) else None
            if (
                isinstance(formatted, list)
                and len(formatted) == len(tools)
                and all(isinstance(item, dict) for item in formatted)
            ):
                tools = formatted
    value = request.response_format
    schema = value
    if value is not None and not isinstance(value, (dict, type)):
        schema = getattr(value, "schema", None)
        if schema is None:
            schema = getattr(getattr(value, "schema_spec", None), "json_schema", None)
    return {"tools": tools, "response_format": schema}
