"""Bounded process evidence keeps both provenance-bearing headers and concluding output."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from zeekagent.adapters.engines.langgraph.agent.internal.tools.process_tools import process_summary


@pytest.mark.parametrize("limit", [2048, None])
async def test_large_process_preview_preserves_the_actual_end_within_its_limit(limit):
    data = (
        b"runner: current snapshot\n" + b"test detail\n" * 1000 + b"RESULT: 30 passed, 0 failed\n"
    )
    content = AsyncMock(return_value=(None, data))
    process = SimpleNamespace(
        stdout_artifact_id="complete-output",
        stderr_artifact_id=None,
        model_dump=lambda **kwargs: {"stdout_artifact_id": "complete-output"},
    )
    result = await process_summary(
        SimpleNamespace(artifacts=SimpleNamespace(content=content)),
        process,
        **({"max_output_bytes": limit} if limit else {}),
    )
    assert result["stdout"].startswith("runner: current snapshot\n")
    assert result["stdout"].endswith("RESULT: 30 passed, 0 failed\n")
    assert len(result["stdout"].encode()) <= (limit or 8192)
    assert "omitted" in result["stdout"]
    assert result["stdout_truncated"] is True
    content.assert_awaited_once_with("complete-output")


async def test_small_process_output_is_retained_verbatim():
    data = b"no failure\n"
    process = SimpleNamespace(
        stdout_artifact_id=None, stderr_artifact_id="stderr", model_dump=lambda **kwargs: {}
    )
    result = await process_summary(
        SimpleNamespace(artifacts=SimpleNamespace(content=AsyncMock(return_value=(None, data)))),
        process,
    )
    assert result == {"stderr": "no failure\n", "stderr_truncated": False}


async def test_multibyte_output_keeps_complete_characters_at_both_preview_boundaries():
    text = "HEADER\n" + chr(0x2605) * 3000 + "\nEND\n"
    process = SimpleNamespace(
        stdout_artifact_id="stdout", stderr_artifact_id=None, model_dump=lambda **kwargs: {}
    )
    result = await process_summary(
        SimpleNamespace(
            artifacts=SimpleNamespace(content=AsyncMock(return_value=(None, text.encode())))
        ),
        process,
        max_output_bytes=2048,
    )
    assert result["stdout"].startswith("HEADER\n")
    assert result["stdout"].endswith("\nEND\n")
    assert len(result["stdout"].encode()) <= 2048
    assert chr(0xFFFD) not in result["stdout"]


async def test_invalid_preview_limit_is_rejected_before_reading_output():
    content = AsyncMock()
    with pytest.raises(ValueError, match="128 bytes"):
        await process_summary(
            SimpleNamespace(artifacts=SimpleNamespace(content=content)), None, max_output_bytes=1
        )
    content.assert_not_awaited()
