"""Immutable workflow payloads remain valid when serialized and restored from storage."""

import pytest
from pydantic import ValidationError

from tests.api.contracts import assert_design_schema
from tests.api.test_workflow_conversion import document as document
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.workflow_resources import (
    WorkflowPatch,
    WorkflowVersion,
    WorkflowVersionCreate,
)
from zeekagent.domain.workflows import WorkflowDocument


def test_immutable_version_roundtrips_without_turning_omitted_fields_into_explicit_null(document):
    document["nodes"]["draft"]["model_ref"] = None
    now = utc_now()
    version = WorkflowVersion(
        id="version",
        workflow_id="workflow",
        created_at=now,
        updated_at=now,
        document=WorkflowDocument.model_validate(document),
        document_digest="sha256:" + "a" * 64,
        compiled_graph_digest="sha256:" + "b" * 64,
        compiler_version="zeek.workflow.compiler/1",
        resource_digests={},
    )
    payload = version.model_dump(mode="json", by_alias=True)
    restored = WorkflowVersion.model_validate(payload)
    assert restored == version
    assert payload["document"]["nodes"]["draft"]["model_ref"] is None
    assert "join" not in payload["document"]["nodes"]["draft"]
    assert_design_schema("WorkflowVersion", payload)


@pytest.mark.parametrize("value", [{}, {"name": None}, {"enabled": None}, {"unknown": True}])
def test_workflow_patch_preserves_explicit_omission_rules(value):
    with pytest.raises(ValidationError):
        WorkflowPatch.model_validate(value)


@pytest.mark.parametrize(
    "source", [{"format": "yaml", "yaml": ""}, {"format": "xml", "yaml": "x"}, {"format": "json"}]
)
def test_workflow_version_requires_a_complete_supported_source(source):
    with pytest.raises(ValidationError):
        WorkflowVersionCreate.model_validate({"source": source})
