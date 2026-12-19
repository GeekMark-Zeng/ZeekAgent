"""Runtime JSON binding projection; missing values never silently become null."""

from copy import deepcopy
from typing import Any

from zeekagent.modules.execution.api.workflow_schemas import invalid, pointer_parts


def bind(tree: dict[str, Any], roots: dict[str, Any], path: str) -> dict[str, Any]:
    result = {}
    for key, value in tree.items():
        child = path + "/" + key.replace("~", "~0").replace("/", "~1")
        if set(value) == {"value"}:
            result[key] = deepcopy(value["value"])
        elif set(value) == {"from"}:
            current: Any = roots
            try:
                for part in pointer_parts(value["from"]):
                    if isinstance(current, list):
                        if not part.isascii() or not part.isdecimal() or str(int(part)) != part:
                            raise ValueError("Invalid array index")
                        current = current[int(part)]
                    elif isinstance(current, dict):
                        current = current[part]
                    else:
                        raise TypeError("Scalar traversal")
            except (KeyError, IndexError, ValueError, TypeError):
                raise invalid("The workflow binding value is unavailable.", child) from None
            result[key] = deepcopy(current)
        else:
            result[key] = bind(value, roots, child)
    return result


class WorkflowTerminated(Exception):
    def __init__(self, node_id: str, reason: str) -> None:
        super().__init__(reason)
        self.node_id = node_id
        self.reason = reason


class WorkflowNodeFailure(Exception):
    """A known node failure; unknown external effects must propagate as ServiceError."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
