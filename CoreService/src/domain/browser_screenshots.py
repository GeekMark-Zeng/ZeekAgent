"""Retained screenshots from one native browser process report."""

from typing import Literal

from pydantic import Field

from zeekagent.domain.file_snapshots import Digest
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString


class BrowserReportReference(StrictModel):
    run_id: NonemptyString
    generation: PositiveInt
    process_id: NonemptyString
    report_artifact_id: NonemptyString


class BrowserScreenshot(StrictModel):
    step: int = Field(ge=0)
    artifact_id: NonemptyString
    digest: Digest
    filename: NonemptyString
    media_type: Literal["image/png", "image/jpeg"]


class BrowserScreenshots(StrictModel):
    items: list[BrowserScreenshot]
