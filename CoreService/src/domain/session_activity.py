"""Small execution projections for session-wide stop and deletion review."""

from zeekagent.domain.models import PositiveInt, StrictModel


class SessionStop(StrictModel):
    expected_version: PositiveInt


class SessionActivityItem(StrictModel):
    kind: str
    id: str
    status: str


class SessionActivity(StrictModel):
    session_id: str
    can_delete: bool
    resources: list[SessionActivityItem]
