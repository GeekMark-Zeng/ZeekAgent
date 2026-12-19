"""Remove only rebuildable native index entries while preserving authoritative facts."""

from collections.abc import Awaitable, Callable, Sequence

from langgraph.store.base import BaseStore

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.memories import Memory
from zeekagent.domain.serialization import content_digest


async def prune_projections(
    store: BaseStore,
    signature: str | None,
    read: Callable[[str], Awaitable[Memory]],
    coordination: Callable[[str, Sequence[str]], Awaitable[dict[str, tuple[int, str]]]]
    | None = None,
) -> int:
    removed = 0
    namespace_offset = 0
    while namespaces := await store.alist_namespaces(
        prefix=("zeek_memory_index",), limit=100, offset=namespace_offset
    ):
        for namespace in namespaces:
            offset = 0
            retained_namespace = False
            while page := await store.asearch(namespace, limit=100, offset=offset):
                coordinated = len(namespace) == 4 and namespace[2] == "coordination"
                allowed = {}
                if coordinated and namespace[1] == signature and coordination is not None:
                    allowed = await coordination(
                        namespace[3], [item.key for item in page if item.namespace == namespace]
                    )
                for item in page:
                    if item.namespace != namespace:
                        offset += 1
                        continue
                    valid = len(namespace) == 4 and namespace[1] == signature
                    if valid and coordinated:
                        expected = allowed.get(item.key)
                        valid = (
                            expected is not None
                            and item.value.get("source_id") == item.key
                            and item.value.get("source_version") == expected[0]
                            and item.value.get("source_digest") == expected[1]
                            and item.value.get("content") == expected[1]
                        )
                    elif valid:
                        try:
                            memory = await read(item.key)
                        except ServiceError as error:
                            if error.code != ErrorCode.RESOURCE_NOT_FOUND:
                                raise
                            valid = False
                        else:
                            valid = (
                                memory.status == "active"
                                and (memory.scope, memory.scope_id) == namespace[2:]
                                and item.value.get("source_id") == memory.id
                                and item.value.get("source_version") == memory.version
                                and item.value.get("source_digest")
                                == content_digest(memory.content)
                            )
                    if valid:
                        offset += 1
                        retained_namespace = True
                    else:
                        await store.adelete(item.namespace, item.key)
                        removed += 1
            # Deleting a namespace shifts the next page; retained namespaces alone advance it.
            if retained_namespace:
                namespace_offset += 1
    return removed
