"""Scope learned counting errors to compatible native input serialization."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from zeekagent.domain.providers import ModelBinding


def input_calibration_revision(binding: "ModelBinding") -> str:
    # Tool images were formerly serialized as base64 text by this SDK adapter.
    # Those observations remain in history but cannot calibrate native image input.
    return "deepseek-tool-images/2" if binding.provider.integration_id == "chatdeepseek" else "1"
