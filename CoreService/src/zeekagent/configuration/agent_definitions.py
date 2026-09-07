"""Read standalone agent YAML and resolve explicit inheritance from same-name built-ins."""

import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from zeekagent.builtin.agents import definitions
from zeekagent.configuration.atomic_file import read_bytes
from zeekagent.configuration.files import UniqueSafeLoader
from zeekagent.domain.agents import AgentDefinition
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic


def parse_agent(data: bytes) -> tuple[AgentDefinition, list[Diagnostic]]:
    diagnostics = []
    try:
        value = yaml.load(data.decode("utf-8"), Loader=UniqueSafeLoader)
        if not isinstance(value, dict):
            raise ValueError("An agent definition must be an object.")
        json.dumps(value, allow_nan=False)
        if "model" in value:
            if "model_ref" in value and value["model_ref"] != value["model"]:
                raise ValueError("The model and model_ref fields disagree.")
            value["model_ref"] = value.pop("model")
            diagnostics.append(
                Diagnostic(
                    code="legacy_agent_model",
                    message="The legacy model field was read as model_ref.",
                    severity="info",
                )
            )
        return AgentDefinition.model_validate(value), diagnostics
    except (ValueError, TypeError, UnicodeError, RecursionError, yaml.YAMLError, ValidationError):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "The agent definition is invalid.", 422
        ) from None


def resolve_definition(definition: AgentDefinition) -> AgentDefinition:
    builtin = definitions().get(definition.name)
    if builtin is not None and definition.type != builtin.type:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "An override cannot change the built-in agent role.", 422
        )
    if definition.extends is None:
        return definition
    if builtin is None:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "extends: builtin requires a same-name built-in agent.", 422
        )
    values: dict[str, Any] = builtin.model_dump(mode="json")
    values.update(definition.model_dump(mode="json", exclude_unset=True))
    values.pop("extends", None)
    return AgentDefinition.model_validate(values)


def read_agent(path: Path) -> tuple[AgentDefinition, list[Diagnostic]]:
    if path.is_symlink() or path.is_junction() or path.stat().st_nlink != 1:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Agent files cannot be links or shared inodes.", 403
        )
    data = read_bytes(path)
    if data is None:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Agent definition not found.", 404)
    return parse_agent(data)
