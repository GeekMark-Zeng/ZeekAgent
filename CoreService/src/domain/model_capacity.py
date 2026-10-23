"""Physical model capacity, independent of task quotas and compression policy."""

from typing import Literal

WindowKind = Literal["shared", "input"]


def input_capacity(window: int, output: int, kind: WindowKind = "shared") -> int:
    if window < 1 or output < 1 or kind not in {"shared", "input"}:
        raise ValueError("Model capacity requires positive declared limits and a window kind.")
    capacity = window - output if kind == "shared" else window
    if capacity < 1:
        raise ValueError("The shared context window must leave room for input.")
    return capacity
