"""Own separate SQLAlchemy, checkpointer, and Store connections to one database."""

import asyncio
import secrets
from contextlib import AsyncExitStack
from contextvars import ContextVar
from pathlib import Path
from typing import Any

import aiosqlite
from filelock import FileLock, Timeout
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.store.sqlite import AsyncSqliteStore
from sqlalchemy import URL, event, text
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import AdaptedConnection
from sqlalchemy.exc import TimeoutError as PoolTimeout
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import AsyncAdaptedQueuePool, ConnectionPoolEntry, PoolProxiedConnection

from zeekagent.adapters.storage.internal.persistence.backups import background_backup_rotation
from zeekagent.adapters.storage.internal.persistence.checkpoint_saver import ManagedSqliteSaver
from zeekagent.adapters.storage.internal.persistence.database_schema import (
    framework_versions,
    initialize_schema,
    require_current_database,
)
from zeekagent.adapters.storage.internal.persistence.managed_store import ManagedSqliteStore
from zeekagent.adapters.storage.internal.persistence.restore_guard import require_runtime_ready
from zeekagent.adapters.storage.internal.persistence.sqlite_connection import (
    TransactionClosingConnection,
)
from zeekagent.adapters.storage.internal.persistence.sqlite_execution import (
    BusinessDriver,
    install_buffering,
)
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import new_id
from zeekagent.ports.api.cleanup import complete_cleanup


class ServiceConnectionPool(AsyncAdaptedQueuePool):
    """Own new drivers until SQLAlchemy finishes checkout, including initialization hooks."""

    _opening: ContextVar[AdaptedConnection | None] = ContextVar("opening_sqlite", default=None)

    @classmethod
    def remember_driver(cls, connection: AdaptedConnection, record: ConnectionPoolEntry) -> None:
        cls._opening.set(connection)

    def connect(self) -> PoolProxiedConnection:
        token = self._opening.set(None)
        try:
            return super().connect()
        except BaseException as exc:
            # A driver can exist before the pool has a record to return or discard.
            # Never shield a borrower waiting on an exhausted pool.
            if (driver := self._opening.get()) is not None:
                driver.run_async(lambda raw: complete_cleanup(raw.close()))
            if not isinstance(exc, PoolTimeout):
                raise
            raise ServiceError(
                ErrorCode.CAPACITY_EXCEEDED,
                "Database connections are busy. Retry using the original request identity.",
                503,
                retryable=True,
                details={"resource": "database_connections"},
            ) from exc
        finally:
            self._opening.reset(token)


class Connections:
    def __init__(self, settings: AppSettings, *, maintenance: bool = False) -> None:
        self.settings = settings
        self._maintenance = maintenance
        self.database: Path = settings.data_dir / "zeek.db"
        self.engine: AsyncEngine | None = None
        self.saver: AsyncSqliteSaver | None = None
        self.store: AsyncSqliteStore | None = None
        self.business: Database | None = None
        self._stack = AsyncExitStack()
        self._lifecycle_lock = asyncio.Lock()
        self._lock = FileLock(
            str(settings.data_dir / "service.lock"),
            timeout=0,
            thread_local=False,
            is_singleton=False,
        )

    async def open(self) -> None:
        async with self._lifecycle_lock:
            # FileLock is reentrant for the same owner. A second open must not replace
            # a live pool, saver or store, or acquire another claim on the same lock.
            if self.engine is not None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "These connections are already open.", 409
                )
            await self._open()

    async def _new_driver(self) -> aiosqlite.Connection:
        driver = BusinessDriver(self.database, timeout=self.settings.sqlite_busy_timeout_ms / 1000)
        # sqlite3.connect runs on the driver's thread. Let it return the handle
        # before propagating cancellation, otherwise there is nothing to close.
        try:
            return await complete_cleanup(driver.__aenter__())
        except BaseException:
            await complete_cleanup(driver.close())
            raise

    async def _open(self) -> None:
        self.settings.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._lock.acquire()
        except Timeout as exc:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Another service owns this data directory.", 409
            ) from exc
        self._stack.callback(self._lock.release)
        try:
            if not self._maintenance:
                await asyncio.to_thread(require_runtime_ready, self.settings.data_dir)
            await asyncio.to_thread(require_current_database, self.database)
            self.engine = create_async_engine(
                URL.create("sqlite+aiosqlite", database=str(self.database)),
                async_creator=self._new_driver,
                poolclass=ServiceConnectionPool,
                pool_size=16,
                max_overflow=0,
                # Keep recent SQLite page and statement caches useful after a burst.
                pool_use_lifo=True,
                pool_timeout=15,
                pool_reset_on_return="rollback",
            )
            self._stack.push_async_callback(self.engine.dispose)
            install_buffering(self.engine.sync_engine)

            event.listen(
                self.engine.sync_engine,
                "connect",
                ServiceConnectionPool.remember_driver,
                insert=True,
            )

            @event.listens_for(self.engine.sync_engine, "connect")
            def configure_connection(connection: Any, record: Any) -> None:
                cursor = connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute(f"PRAGMA busy_timeout={self.settings.sqlite_busy_timeout_ms}")
                cursor.close()

            async with self.engine.connect() as connection:
                await connection.execute(text("PRAGMA journal_mode=WAL"))
                await connection.commit()
            await initialize_schema(self.engine)
            saver_connection = await complete_cleanup(
                self._stack.enter_async_context(
                    aiosqlite.connect(self.database, factory=TransactionClosingConnection)
                )
            )
            store_connection = await complete_cleanup(
                self._stack.enter_async_context(
                    aiosqlite.connect(
                        self.database, isolation_level=None, factory=TransactionClosingConnection
                    )
                )
            )
            listing_reader = await complete_cleanup(
                self._stack.enter_async_context(
                    aiosqlite.connect(
                        self.database.absolute().as_uri() + "?mode=ro",
                        uri=True,
                        factory=TransactionClosingConnection,
                        timeout=self.settings.sqlite_busy_timeout_ms / 1000,
                    )
                )
            )
            self.saver = ManagedSqliteSaver(saver_connection, listing_reader=listing_reader)
            store = ManagedSqliteStore(store_connection)
            self.store = store
            self._stack.push_async_callback(store.close_worker)
            await self.store.conn.execute("PRAGMA foreign_keys=ON")
            await self.saver.setup()
            await self.store.setup()
            self.business = Database(self.engine)
            assert isinstance(self.saver, ManagedSqliteSaver)
            self.saver.bind_business(self.business)
            versions = await asyncio.to_thread(framework_versions)
            async with self.business.transaction() as transaction:
                await transaction.connection.execute(
                    insert(service_meta)
                    .values(key="event_signing_key", value_json=secrets.token_urlsafe(32))
                    .on_conflict_do_nothing(index_elements=[service_meta.c.key])
                )
                await transaction.connection.execute(
                    insert(service_meta)
                    .values(key="event_epoch", value_json=new_id("epoch"))
                    .on_conflict_do_nothing(index_elements=[service_meta.c.key])
                )
                await transaction.connection.execute(
                    insert(service_meta)
                    .values(key="framework_versions", value_json=versions)
                    .on_conflict_do_update(
                        index_elements=[service_meta.c.key],
                        set_={"value_json": versions},
                        where=service_meta.c.value_json != versions,
                    )
                )
            await self._stack.enter_async_context(
                background_backup_rotation(self.database, self.settings.limits.database_backups)
            )
        except BaseException:
            await self._release()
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
        async with self._lifecycle_lock:
            await self._release()

    async def _release(self) -> None:
        try:
            await complete_cleanup(self._stack.aclose())
        finally:
            self.engine = None
            self.saver = None
            self.store = None
            self.business = None
