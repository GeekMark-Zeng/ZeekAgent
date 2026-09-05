"""Own separate SQLAlchemy, checkpointer, and Store connections to one database."""

from contextlib import AsyncExitStack
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.store.sqlite import AsyncSqliteStore
from sqlalchemy import URL, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from zeekagent.config import AppSettings


class Connections:
    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self.database: Path = settings.data_dir / "zeek.db"
        self.engine: AsyncEngine | None = None
        self.saver: AsyncSqliteSaver | None = None
        self.store: AsyncSqliteStore | None = None
        self._stack = AsyncExitStack()

    async def open(self) -> None:
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.engine = create_async_engine(
            URL.create("sqlite+aiosqlite", database=str(self.database)),
            connect_args={"timeout": self.settings.sqlite_busy_timeout_ms / 1000},
        )
        self._stack.push_async_callback(self.engine.dispose)
        try:
            async with self.engine.connect() as connection:
                await connection.execute(text("PRAGMA journal_mode=WAL"))
                await connection.execute(text("PRAGMA foreign_keys=ON"))
                await connection.commit()
            self.saver = await self._stack.enter_async_context(
                AsyncSqliteSaver.from_conn_string(str(self.database))
            )
            self.store = await self._stack.enter_async_context(
                AsyncSqliteStore.from_conn_string(str(self.database))
            )
            await self.saver.setup()
            await self.store.setup()
        except BaseException:
            await self.close()
            raise

    async def ready(self) -> bool:
        if self.engine is None or self.saver is None or self.store is None:
            return False
        try:
            async with self.engine.connect() as connection:
                value = await connection.scalar(text("SELECT 1"))
                return isinstance(value, int) and value == 1
        except Exception:
            return False

    async def close(self) -> None:
        await self._stack.aclose()
        self.engine = None
        self.saver = None
        self.store = None
