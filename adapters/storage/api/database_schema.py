"""Database compatibility failures exposed to trusted service hosts."""

from zeekagent.adapters.storage.internal.persistence.database_schema import (
    UPGRADE_SOURCES as UPGRADE_SOURCES,
)
from zeekagent.adapters.storage.internal.persistence.database_schema import (
    DatabaseFormatError as DatabaseFormatError,
)
