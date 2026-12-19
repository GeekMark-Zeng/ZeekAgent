"""Workflow source discovery preserves declarative YAML and rejects unsafe source layers."""

import pytest
import yaml

from tests.api.test_workflow_conversion import document as document
from zeekagent.adapters.engines.runtime.execution.internal.configuration.workflow_files import (
    execution_digest,
    read_workflows,
    render_workflow,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.workflows import WorkflowDocument


def read(root, workspace_id=None):
    return read_workflows(
        root, workspace_id, max_bytes=1024 * 1024, max_depth=64, max_items=100_000
    )


def write(root, document, name="workflow.yaml", project=False):
    folder = root / ".zeek" / "workflows" if project else root / "workflows"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    return path


def test_plain_document_remains_importable_without_a_catalog_envelope(tmp_path, document):
    write(tmp_path, document)
    files, diagnostics = read(tmp_path)
    assert diagnostics == []
    assert len(files) == 1
    assert files[0].document.id == document["id"]
    assert files[0].name == document["id"]
    assert files[0].source_digest.startswith("sha256:")


def test_display_metadata_roundtrips_without_changing_execution_semantics(tmp_path, document):
    parsed = WorkflowDocument.model_validate(document)
    path = write(tmp_path, document)
    path.write_bytes(render_workflow(parsed, "Display title", "Description"))
    files, diagnostics = read(tmp_path)
    assert diagnostics == []
    assert files[0].name == "Display title"
    assert files[0].description == "Description"
    assert execution_digest(files[0].document) == execution_digest(parsed)


def test_workspace_sources_are_scoped_to_project_zeek_directory(tmp_path, document):
    write(tmp_path, document, project=True)
    assert read(tmp_path)[0] == []
    files, diagnostics = read(tmp_path, "workspace")
    assert diagnostics == []
    assert files[0].workspace_id == "workspace"
    assert files[0].relative_path == ".zeek/workflows/workflow.yaml"


def test_duplicate_ids_do_not_pick_a_file_by_sort_order(tmp_path, document):
    write(tmp_path, document, "first.yaml")
    write(tmp_path, document, "second.yaml")
    with pytest.raises(ServiceError) as error:
        read(tmp_path)
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT


@pytest.mark.parametrize(
    "content",
    [
        "a: &anchor [1]\nb: *anchor",
        "!python/object:os.system {}",
        "id: first\nid: second",
        "bad: [",
    ],
)
def test_invalid_source_has_a_visible_diagnostic_without_activation(tmp_path, document, content):
    path = write(tmp_path, document)
    path.write_text(content, encoding="utf-8")
    files, diagnostics = read(tmp_path)
    assert files == []
    assert len(diagnostics) == 1
    assert diagnostics[0].code == "invalid_workflow_source"
    assert diagnostics[0].path == str(path)


def test_invalid_display_metadata_is_not_silently_stringified(tmp_path, document):
    document["display"] = {"name": ["invalid"]}
    write(tmp_path, document)
    files, diagnostics = read(tmp_path)
    assert files == []
    assert "display.name" in diagnostics[0].message
