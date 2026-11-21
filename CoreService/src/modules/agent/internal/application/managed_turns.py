"""Apply work-item preferences to one admission without changing shared session defaults."""

from collections.abc import Awaitable, Callable

from zeekagent.domain.hyper_objectives import HyperExecutionPreferences
from zeekagent.domain.resources import Session
from zeekagent.domain.runs import RunConfiguration, TurnCreate
from zeekagent.modules.contracts.api.run_model_routes import require_configuration_routes


async def prepare_receiver(
    prepare: Callable[[Session, TurnCreate], Awaitable[RunConfiguration]],
    session: Session,
    turn: TurnCreate,
    preferences: HyperExecutionPreferences,
    allowed: dict[str, str],
) -> RunConfiguration:
    if preferences.model_ref:
        turn = turn.model_copy(update={"model_ref": preferences.model_ref})
    if preferences.reasoning_effort is not None or preferences.model_ref:
        session = session.model_copy(update={"reasoning_effort": preferences.reasoning_effort})
    configuration = await prepare(session, turn)
    require_configuration_routes(configuration, allowed)
    return configuration
