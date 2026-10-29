"""A context reader sees fresh scoped facts without a memory mutation interface."""

import pytest

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.memory.api.read import MemoryReadView


async def test_memory_read_view_preserves_scope_and_reads_again_on_each_request():
    calls = []

    async def retrieve(query, workspace_id, limit):
        calls.append((query, workspace_id, limit))
        return []

    reader = MemoryReadView(retrieve)
    assert await reader.relevant("first", "workspace-a", 3) == []
    assert await reader.relevant("second", "workspace-b", 1) == []
    assert calls == [("first", "workspace-a", 3), ("second", "workspace-b", 1)]
    for name in ("remember", "create", "change", "database", "store"):
        assert not hasattr(reader, name)


async def test_memory_read_view_preserves_authorization_failure():
    failure = ServiceError(ErrorCode.PERMISSION_DENIED, "The scope is no longer available.", 403)

    async def retrieve(query, workspace_id, limit):
        raise failure

    with pytest.raises(ServiceError) as caught:
        await MemoryReadView(retrieve).relevant("query", "workspace-a", 3)
    assert caught.value is failure
