"""Startup tickets protect worker admission while local controls are available."""

from zeekagent.adapters.storage.internal.persistence.startup_recovery import (
    StartupReviewQueue as StartupReviewQueue,
)
from zeekagent.adapters.storage.internal.persistence.startup_recovery import (
    startup_claim_permission as startup_claim_permission,
)
