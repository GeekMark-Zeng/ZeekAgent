"""Own one recoverable service lifetime, independent of the HTTP transport."""

from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.browser.api.desktop_host import DesktopBrowserHost
from zeekagent.modules.capabilities.models.api.models import NativeAdapterImports
from zeekagent.modules.contracts.api.cleanup import complete_cleanup
from zeekagent.modules.execution.api.runtime import apply_startup_limits
from zeekagent.modules.service.internal.runtime.assembly import RuntimeAssembly
from zeekagent.modules.service.internal.runtime.services import RuntimeServices, RuntimeTransports
from zeekagent.modules.storage.api.connections import Connections


class CoreRuntime:
    def __init__(
        self,
        settings: AppSettings,
        *,
        start_executor: bool = True,
        browser_host_secret: str | None = None,
        transports: RuntimeTransports | None = None,
    ) -> None:
        self.settings = settings
        self.baseline = settings.model_copy(deep=True)
        self.executor_enabled = start_executor
        self._browser_host_secret = browser_host_secret
        self.browser_host = DesktopBrowserHost(browser_host_secret)
        self.transports = transports or RuntimeTransports()
        self.connections = Connections(settings)
        self._active = False

    def _retire_browser(self) -> None:
        # The HTTP host may inspect the initial pairing port before startup.
        # No subsequent lifetime can renew its epoch or claim its executions.
        self.browser_host.shutdown()
        self.browser_host = DesktopBrowserHost(self._browser_host_secret)

    @asynccontextmanager
    async def serve(self) -> AsyncIterator[RuntimeServices]:
        if self._active:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The service runtime is already active.", 409
            )
        state = RuntimeServices(
            self.settings, self.connections, self.browser_host, self.executor_enabled
        )
        cleanup = AsyncExitStack()
        self._active = True
        try:
            await apply_startup_limits(self.settings)
            await self.connections.open()
            cleanup.push_async_callback(self.connections.close)
            cleanup.callback(self._retire_browser)
            imports = NativeAdapterImports()
            cleanup.push_async_callback(imports.close)
            assembly = RuntimeAssembly(state, self.baseline, self.transports, imports, cleanup)
            await assembly.start()
            state.accepting_requests = True
            yield state
        finally:
            state.accepting_requests = False
            try:
                await complete_cleanup(cleanup.aclose())
            finally:
                self._active = False
