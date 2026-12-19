"""A workspace can submit a report only from its current managed invocation."""

from zeekagent.adapters.storage.internal.persistence.hyperagent.workspace_reports import (
    publish_workspace_report as publish_workspace_report,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.workspace_reports import (
    result_publication_receipt as result_publication_receipt,
)
