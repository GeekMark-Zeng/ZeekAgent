"""A real stopped store with repeated transcript prefixes must not become a raw archive."""

import asyncio
import hashlib
import io
import json

from langgraph.checkpoint.base import empty_checkpoint

from tests.compatibility.rust_history.current26 import stopped_copy
from tooling.migration.checkpoint_archive import export_checkpoints
from tooling.migration.profile_export import export_profile
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings


async def seed(path):
    conn = Connections(AppSettings(data_dir=path))
    await conn.open()
    try:
        config = {"configurable": {"thread_id": "shared-history", "checkpoint_ns": ""}}
        messages = []
        for number in range(12):
            text = hashlib.shake_256(str(number).encode()).hexdigest(12 * 1024)
            messages.append({"content": text, "id": number})
            item = empty_checkpoint()
            item["channel_values"] = {"messages": messages}
            config = await conn.saver.aput(config, item, {"source": "loop", "step": number}, {})
            await conn.saver.aput_writes(config, [("messages", messages)], f"writer_{number}")
    finally:
        await conn.close()


def repeated(tmp_path):
    profile = tmp_path / "profile"
    asyncio.run(seed(profile))
    source = stopped_copy(profile / "zeek.db")
    assets = tmp_path / "assets"
    assets.mkdir()
    return source, assets


def test_repeated_checkpoints_do_not_expand_into_full_transcripts(tmp_path):
    source, assets = repeated(tmp_path)
    original = io.BytesIO()
    expected = export_checkpoints(source, original)
    package = tmp_path / "package"
    digest = export_profile(source, assets, package)
    manifest = (package / "manifest.json").read_bytes()
    assert hashlib.sha256(manifest).hexdigest() == digest
    assert json.loads(manifest)["graph"] == expected
    size = sum(path.stat().st_size for path in package.glob("checkpoints.*"))
    assert size < original.tell() // 5
