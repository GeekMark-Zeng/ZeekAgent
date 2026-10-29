"""Windows command status values must survive the signed Python exit boundary."""

import sys

import pytest

from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    NativeExecutor,
)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows unsigned process status contract")
@pytest.mark.parametrize("status", [-1, -2147483648, -1073741510])
async def test_native_executor_preserves_high_bit_windows_exit_status(tmp_path, status):
    output = bytearray()

    async def sink(stream, data):
        output.extend(data)

    result = await NativeExecutor().run(
        [sys.executable, "-I", "-c", f"import os; os._exit({status})"],
        tmp_path,
        sink,
        timeout_seconds=5,
        max_output_bytes=8192,
    )
    assert result.reason == "completed", result
    assert result.exit_code == status & 0xFFFFFFFF, result
    assert not output
