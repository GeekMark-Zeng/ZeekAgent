"""Workflow catalog refresh tracks source changes without silently enabling execution."""

import pytest
import yaml

from tests.api.test_events import app as app
from tests.api.test_workflow_conversion import document as document
from tests.application.test_workflow_files import write
from zeekagent.adapters.engines.runtime.execution.internal.configuration.workflow_catalog import (
    WorkflowCatalog,
)
from zeekagent.domain.errors import ErrorCode, ServiceError


@pytest.fixture
def catalog(app):
    return WorkflowCatalog(
        app.state.connections.business, app.state.agents.catalog.settings, 1024 * 1024, 64, 100_000
    )


async def test_discovery_has_stable_identity_and_never_auto_enables_a_source(catalog, document):
    write(catalog.settings.data_dir, document)
    (first,) = await catalog.available(None)
    (second,) = await catalog.available(None)
    assert second == first
    assert first.version == 1
    assert first.enabled is False
    assert first.current_version_id is None


async def test_source_edit_advances_resource_version_and_preserves_resource_identity(
    catalog, document
):
    path = write(catalog.settings.data_dir, document)
    (first,) = await catalog.available(None)
    document["nodes"]["draft"]["prompt"] = "Revised instructions."
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    (second,) = await catalog.available(None)
    assert second.id == first.id
    assert second.version == first.version + 1
    assert second.source.digest != first.source.digest
    assert second.current_version_id is None


async def test_deleted_source_disappears_from_catalog(catalog, document):
    path = write(catalog.settings.data_dir, document)
    (first,) = await catalog.available(None)
    path.unlink()
    assert await catalog.available(None) == []
    with pytest.raises(ServiceError) as error:
        await catalog.row(first.id)
    assert error.value.code == ErrorCode.RESOURCE_NOT_FOUND


async def test_known_invalid_source_stays_visible_with_a_disabled_version(catalog, document):
    path = write(catalog.settings.data_dir, document)
    (first,) = await catalog.available(None)
    path.write_text("invalid: [", encoding="utf-8")
    (second,) = await catalog.available(None)
    assert second.id == first.id
    assert second.version == first.version + 1
    assert second.enabled is False
    assert second.current_version_id is None
    assert catalog.diagnostics[0].code == "invalid_workflow_source"


async def test_new_invalid_source_blocks_scope_resolution_with_a_located_error(catalog, document):
    path = write(catalog.settings.data_dir, document)
    path.write_text("invalid: [", encoding="utf-8")
    with pytest.raises(ServiceError) as error:
        await catalog.available(None)
    assert error.value.code == ErrorCode.INVALID_WORKFLOW
    assert error.value.details["path"] == str(path)
