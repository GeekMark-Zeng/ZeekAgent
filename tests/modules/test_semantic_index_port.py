"""Semantic policy reads live configuration without extracting a provider's database."""

import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from zeekagent.adapters.engines.langgraph.memory.api.semantic_memory import SemanticMemoryIndex
from zeekagent.adapters.engines.runtime.execution.api.providers import ProviderService
from zeekagent.adapters.filesystem.api.files import ConfigurationDocument
from zeekagent.adapters.models.api.embeddings import EmbeddingFactory
from zeekagent.adapters.storage.api.semantic_index import SemanticIndexBackend
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError


async def test_semantic_selection_reloads_configuration_through_its_injected_read_port(tmp_path):
    documents = AsyncMock(
        side_effect=[
            (ConfigurationDocument(), ConfigurationDocument()),
            ServiceError(ErrorCode.INVALID_REQUEST, "Configuration changed to an invalid value."),
        ]
    )
    index = SemanticMemoryIndex(
        Mock(spec=ProviderService),
        AppSettings(data_dir=tmp_path),
        Mock(spec=EmbeddingFactory),
        asyncio.Semaphore(1),
        storage=Mock(spec=SemanticIndexBackend),
        read_model_documents=documents,
    )

    assert await index.selected() is None
    with pytest.raises(ServiceError, match="Configuration changed"):
        await index.selected()
    assert documents.await_count == 2
