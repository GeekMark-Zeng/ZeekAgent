"""JSON browser evidence stays readable without relaxing artifact ownership."""

import pytest

from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.execution.api.artifact_tools import read_artifact
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.domain.artifacts import ArtifactUploadMetadata
from zeekagent.domain.errors import ServiceError


@pytest.mark.parametrize("media", ["application/json", "Application/JSON; charset=utf-8"])
async def test_json_download_evidence_retains_type_bytes_and_paged_readback(execution, media):
    runs, driver, session, *_ = execution
    service = ArtifactService(runs.database, driver.settings)
    original = b'{"products":[{"name":"Tea","stock":4}],"orders":[]}'
    result = await service.upload(
        original,
        media,
        ArtifactUploadMetadata(
            purpose="evidence", session_id=session, filename="download-1-owned.bin"
        ),
        "json-browser-evidence",
    )
    identifier = result.body["id"]
    assert result.body["media_type"] == "application/json"
    assert (await service.content(identifier))[1] == original
    first = await read_artifact(service, session, {"artifact_id": identifier, "max_chars": 13})
    second = await read_artifact(
        service, session, {"artifact_id": identifier, "offset": first["next_offset"]}
    )
    assert first["text"] + second["text"] == original.decode()
    assert first["digest"] == second["digest"] == result.body["digest"]
    assert second["next_offset"] is None


@pytest.mark.parametrize("boundary", ["other_session", "import_only", "invalid_utf8", "binary"])
async def test_json_declaration_cannot_bypass_text_or_scope_checks(execution, boundary):
    runs, driver, session, *_ = execution
    service = ArtifactService(runs.database, driver.settings)
    data = b'\xff{"fake":true}' if boundary == "invalid_utf8" else (
        b'{"fake":true}\x00' if boundary == "binary" else b'{"products":[]}'
    )
    result = await service.upload(
        data,
        "application/json",
        ArtifactUploadMetadata(
            purpose="import" if boundary == "import_only" else "evidence", session_id=session
        ),
        "bounded-json-evidence",
    )
    with pytest.raises(ServiceError) as caught:
        await read_artifact(
            service,
            "other-session" if boundary == "other_session" else session,
            {"artifact_id": result.body["id"]},
        )
    assert caught.value.status_code == (415 if boundary in {"invalid_utf8", "binary"} else 403)
    if boundary in {"invalid_utf8", "binary"}:
        assert result.body["media_type"] == "application/octet-stream"
