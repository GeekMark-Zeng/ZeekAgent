"""Exercise the actual old startup and repair guards against a disposable handoff."""

import asyncio
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.adapters.storage.internal.persistence.restore_files import read_journal
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ServiceError


async def inspect(profile: Path, blocked: bool) -> None:
    guard = profile / "restore.pending.json"
    if blocked:
        before = guard.read_bytes()
        try:
            read_journal(profile)
        except ValueError:
            pass
        else:
            raise AssertionError("The old service recognized an executable restore journal")
    else:
        assert not guard.exists()
    old = Connections(AppSettings(data_dir=profile))
    try:
        try:
            await old.open()
        except ServiceError as exc:
            if not blocked or "interrupted" not in str(exc).lower():
                raise
        else:
            assert not blocked
            assert old.engine is not None
            async with old.engine.connect() as db:
                assert (await db.exec_driver_sql("SELECT count(*) FROM zeek_runs")).scalar() > 0
    finally:
        await old.close()
    if blocked:
        assert guard.read_bytes() == before


if __name__ == "__main__":
    source = Path(sys.argv[1]).resolve(strict=True)
    assert source.name == "profile" and (source.parent / "cold.db").is_file()
    asyncio.run(inspect(source, sys.argv[2] == "blocked"))
