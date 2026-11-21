"""Database compatibility failures exposed to trusted service hosts."""

from zeekagent.modules.storage.internal.persistence.database_schema import (
    UPGRADE_SOURCES as UPGRADE_SOURCES,
)
from zeekagent.modules.storage.internal.persistence.database_schema import (
    DatabaseFormatError as DatabaseFormatError,
)
