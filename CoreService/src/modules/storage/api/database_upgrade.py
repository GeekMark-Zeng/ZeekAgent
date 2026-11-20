"""Offline format changes supported by the maintenance service."""

from zeekagent.modules.storage.internal.persistence.database_schema import (
    SCHEMA_REVISION as SCHEMA_REVISION,
)
from zeekagent.modules.storage.internal.persistence.database_schema import (
    require_current_database as require_current_database,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.upgrade import (
    revision_of as revision_of,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.upgrade import (
    upgrade_copy as upgrade_copy,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.upgrade import (
    upgrade_staged as upgrade_staged,
)
