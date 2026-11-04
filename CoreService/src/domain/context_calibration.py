"""Scope learned counting errors to compatible native input serialization."""

from statistics import median
from typing import TYPE_CHECKING, Annotated

from pydantic import Field, FiniteFloat, ValidationError

from zeekagent.domain.models import StrictModel
from zeekagent.domain.serialization import content_digest

if TYPE_CHECKING:
    from zeekagent.domain.providers import ModelBinding


def input_calibration_revision(binding: "ModelBinding") -> str:
    return content_digest(
        {
            "estimator": "route-images/1",
            "model": binding.model_ref,
            "provider": binding.provider_resource_id,
            "scope": binding.workspace_id if binding.provider_scope == "workspace" else "user",
            "endpoint": binding.provider.base_url,
            "protocol": binding.provider.protocol,
            "adapter": binding.provider.integration_id,
            "runtime": binding.provider.sdk_runtime_ref,
        }
    )


ImageInputs = dict[str, tuple[int, int]]
Samples = Annotated[list[Annotated[FiniteFloat, Field(ge=0)]], Field(max_length=5)]
BOOTSTRAP_IMAGE_TOKENS = 85


class ImageCalibration(StrictModel):
    """Empirical input projection for one frozen route, separate from capacity and billing."""

    text_ratios: Samples = Field(default_factory=list)
    rates: dict[str, Samples] = Field(default_factory=dict)

    def observe(self, base: int, images: ImageInputs, measured: int) -> None:
        if base <= 0 or measured <= 0:
            return
        if not images:
            self.text_ratios = [*self.text_ratios, measured / base][-5:]
        elif len(images) == 1:
            # A single provider total cannot distinguish mixed carriers or detail settings.
            key, (count, chars) = next(iter(images.items()))
            text = max(0, base - BOOTSTRAP_IMAGE_TOKENS * count)
            residual = measured - text * (median(self.text_ratios) if self.text_ratios else 1.0)
            if chars and residual > 0:
                self.rates[key] = [*self.rates.get(key, []), residual / chars][-5:]

    def adjustment(self, images: ImageInputs) -> int:
        return sum(
            max(0, round(median(self.rates[key]) * chars) - BOOTSTRAP_IMAGE_TOKENS * count)
            for key, (count, chars) in images.items()
            if self.rates.get(key)
        )

    @classmethod
    def restore(cls, value: object) -> "ImageCalibration":
        try:
            return cls.model_validate(value)
        except ValidationError:
            return cls()
