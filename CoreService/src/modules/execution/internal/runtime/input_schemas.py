"""Reuse only the serialized structure of built-in inputs across model turns."""

import json
import sys
from functools import lru_cache
from typing import Any

from langchain_core.tools import StructuredTool
from langchain_core.tools.base import ArgsSchema
from pydantic import BaseModel


def _packaged(model: type[BaseModel]) -> bool:
    # A generated model or a class supplied by an extension can carry a caller's data.
    module = sys.modules.get(model.__module__)
    return (
        model.__module__.startswith("zeekagent.") and getattr(module, model.__name__, None) is model
    )


@lru_cache(maxsize=128)
def _model_template(model: type[BaseModel]) -> str:
    return json.dumps(model.model_json_schema(), allow_nan=False)


def model_schema(model: type[BaseModel]) -> dict[str, Any]:
    if not _packaged(model):
        return model.model_json_schema()
    value: dict[str, Any] = json.loads(_model_template(model))
    return value


@lru_cache(maxsize=128)
def _tool_template(model: type[BaseModel]) -> str:
    # Use the native projection so injected arguments stay hidden. A template never
    # sees the bound coroutine, credentials, tool name, examples or user description.
    descriptor = StructuredTool(name="Input", description="Tool input", args_schema=model)
    public = descriptor.tool_call_schema
    if not isinstance(public, type) or not issubclass(public, BaseModel):
        raise TypeError("Expected a projected input model for a typed tool.")
    return json.dumps(public.model_json_schema(), allow_nan=False)


class RuntimeTool(StructuredTool):
    """Expose a fresh public schema while retaining the original execution validator."""

    @property
    def tool_call_schema(self) -> ArgsSchema:
        model = self.args_schema
        if not isinstance(model, type) or not issubclass(model, BaseModel) or not _packaged(model):
            return super().tool_call_schema
        schema: dict[str, Any] = json.loads(_tool_template(model))
        schema["title"] = self.name
        schema["description"] = self.description
        return schema
