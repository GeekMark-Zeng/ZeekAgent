"""Validate explicit skill IDs against the receiving Agent's frozen scope."""

from zeekagent.domain.agents import AgentBinding
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.skills import Skill


def validate_skill_selection(
    identifiers: list[str], skills: list[Skill], agent: AgentBinding | None
) -> None:
    available = {skill.id: skill for skill in skills}
    allowed = set(agent.definition.skills) if agent is not None else set()
    for identifier in identifiers:
        skill = available.get(identifier)
        if skill is None:
            raise ServiceError(
                ErrorCode.RESOURCE_NOT_FOUND,
                "A selected skill is unavailable in this task.",
                404,
                details={"skill_id": identifier},
            )
        if not skill.enabled or not allowed.intersection(
            {"*", skill.id, skill.definition.name, skill.source.qualified_name}
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The current Agent cannot use a selected skill.",
                403,
                details={"skill_id": identifier},
            )
