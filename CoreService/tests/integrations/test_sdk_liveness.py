"""SDK process liveness follows active I/O rather than total inference duration."""

import asyncio
import base64
import inspect
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx2
import pytest
from langchain_core.exceptions import ModelConnectionError, ModelTimeoutError
from langchain_core.messages import AIMessageChunk, message_to_dict

from tests.integrations.sdk_fixtures import host_runtime
from tests.integrations.test_models import binding
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations import sdk_models
from zeekagent.modules.capabilities.models.internal.integrations.provider_failures import (
    provider_failure_diagnostic,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_error_details import (
    safe_frame_details,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_models import SDKSession
from zeekagent.modules.capabilities.models.internal.integrations.sdk_wire import Channel
from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    NativeExecutor,
    ProcessResult,
)


def chunk(text="part"):
    return {"kind": "chunk", "message": message_to_dict(AIMessageChunk(content=text))}


def http_request():
    return {
        "kind": "http_request",
        "method": "POST",
        "url": "https://model.example.test/v1/chat/completions",
        "headers": [],
        "body": base64.b64encode(b"{}").decode(),
    }


def test_liveness_diagnostics_reject_untrusted_phase_and_timeout_values():
    assert safe_frame_details(
        {"reason": "sdk_worker_inactive", "phase": ["private"], "timeout_seconds": "private"}
    ) == {"reason": "sdk_worker_inactive"}


@pytest.fixture
def sdk_session(monkeypatch):
    @asynccontextmanager
    async def open_session(behavior, respond=None, *, inactivity_interval=0.15):
        active = set()

        async def execute(self, argv, cwd, sink, *, timeout_seconds, stop, env, **kwargs):
            token = object()
            active.add(token)

            async def worker():
                reader, writer = await asyncio.open_connection(
                    "127.0.0.1", int(env["ZEEK_SDK_PORT"])
                )
                channel = Channel(reader, writer)
                try:
                    await channel.write({"kind": "hello", "token": env["ZEEK_SDK_TOKEN"]})
                    await channel.read()
                    await behavior(channel, stop)
                finally:
                    writer.close()
                    await writer.wait_closed()

            try:
                await asyncio.wait_for(worker(), timeout_seconds)
                return ProcessResult(0, "completed", b"", b"")
            except TimeoutError:
                return ProcessResult(1, "timeout", b"", b"")
            finally:
                active.remove(token)

        monkeypatch.setattr(NativeExecutor, "run", execute)
        selected = binding("openai_chat")
        selected.provider = ProviderDefinition.model_validate(
            {
                **selected.provider.model_dump(mode="json"),
                "integration_id": "chatdeepseek",
                "sdk_runtime_ref": "sdk_" + "0" * 64,
            }
        )

        async def authorize():
            pass

        def unexpected_request(request):
            raise AssertionError("This test must not dispatch provider HTTP.")

        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(respond or unexpected_request)
        ) as http:
            session = SDKSession(
                SimpleNamespace(resolve_runtime=lambda *args: host_runtime(None, *args)),
                selected,
                http,
                inactivity_interval,
                authorize,
            )
            try:
                yield session
            finally:
                await session.aclose()
                assert not active

    return open_session


async def test_continuously_active_worker_outlives_the_inactivity_interval(sdk_session):
    async def behavior(channel, stop):
        for index in range(12):
            await asyncio.sleep(0.03)
            await channel.write(chunk(str(index)))
        await channel.write({"kind": "complete"})

    async with sdk_session(behavior) as session:
        frames = [frame async for frame in session.stream({"action": "invoke"})]
    assert len(frames) == 12


async def test_silent_worker_is_a_retryable_model_timeout_and_is_stopped(sdk_session):
    async def behavior(channel, stop):
        await channel.write(chunk())
        await stop.wait()

    async with sdk_session(behavior) as session:
        with pytest.raises(ModelTimeoutError) as failure:
            async for _ in session.stream({"action": "invoke"}):
                pass
    diagnostic = provider_failure_diagnostic(failure.value)
    assert diagnostic.code == "sdk_worker_timeout"
    assert diagnostic.details["phase"] == "stream"
    assert diagnostic.details["timeout_seconds"] == 0.15
    assert failure.value.is_retryable


async def test_worker_disconnect_is_a_model_connection_error(sdk_session):
    async def behavior(channel, stop):
        await channel.write(chunk())

    async with sdk_session(behavior) as session:
        with pytest.raises(ModelConnectionError):
            async for _ in session.stream({"action": "invoke"}):
                pass


async def test_expired_startup_closes_a_connection_delivered_during_shutdown(
    sdk_session, monkeypatch
):
    start_server = asyncio.start_server
    arrived, closing = asyncio.Event(), asyncio.Event()
    clients = []

    async def delayed_server(accept, *args, **kwargs):
        async def deliver(reader, writer):
            clients.append(writer)
            arrived.set()
            await closing.wait()
            result = accept(reader, writer)
            if inspect.isawaitable(result):
                await result

        server = await start_server(deliver, *args, **kwargs)
        close = server.close

        def close_listener():
            close()
            closing.set()

        monkeypatch.setattr(server, "close", close_listener)
        return server

    monkeypatch.setattr(asyncio, "start_server", delayed_server)

    async def unexpected_request(channel, stop):
        raise AssertionError("An expired startup cannot dispatch a model request.")

    async with sdk_session(unexpected_request) as session:

        async def invoke():
            async for _ in session.stream({"action": "invoke"}):
                pass

        call = asyncio.create_task(invoke())
        try:
            await asyncio.wait_for(arrived.wait(), timeout=2)
            await asyncio.wait_for(closing.wait(), timeout=2)
            finished, _ = await asyncio.wait({call}, timeout=1)
            assert call in finished, "SDK cleanup still owns the late worker connection."
            with pytest.raises(ModelTimeoutError) as failure:
                call.result()
            assert provider_failure_diagnostic(failure.value).details["phase"] == "startup"
        finally:
            for writer in clients:
                writer.close()
            await session.aclose()
            await asyncio.gather(call, return_exceptions=True)


async def test_environment_setup_failure_leaves_no_sdk_listener(sdk_session, monkeypatch):
    listeners = []
    start_server = asyncio.start_server

    async def observe_listener(*args, **kwargs):
        server = await start_server(*args, **kwargs)
        listeners.append(server)
        return server

    def unavailable(directory, plan):
        assert plan.adapter[0] == "langchain-deepseek"
        raise OSError("Test environment unavailable")

    async def unexpected_request(channel, stop):
        raise AssertionError("Environment setup failed before dispatch.")

    monkeypatch.setattr(asyncio, "start_server", observe_listener)
    monkeypatch.setattr(sdk_models, "worker_environment", unavailable)
    async with sdk_session(unexpected_request) as session:
        with pytest.raises(OSError, match="Test environment unavailable"):
            async for _ in session.stream({"action": "invoke"}):
                pass
        assert not any(server.is_serving() for server in listeners)


async def test_buffered_sdk_output_keeps_alive_while_approved_http_bytes_arrive(sdk_session):
    class Response(httpx2.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(12):
                await asyncio.sleep(0.03)
                yield b"part"

    def respond(request):
        return httpx2.Response(200, stream=Response())

    async def behavior(channel, stop):
        await channel.write(http_request())
        while (await channel.read())["kind"] != "http_end":
            pass
        await channel.write(chunk("complete output"))
        await channel.write({"kind": "complete"})

    async with sdk_session(behavior, respond) as session:
        frames = [frame async for frame in session.stream({"action": "invoke"})]
    assert len(frames) == 1


async def test_relay_denial_does_not_wait_for_a_silent_worker(sdk_session):
    async def behavior(channel, stop):
        request = http_request()
        request["url"] = "https://model.example.test/v1/unapproved"
        await channel.write(request)
        await stop.wait()

    async with sdk_session(behavior, inactivity_interval=1) as session, asyncio.timeout(0.5):
        with pytest.raises(ServiceError) as failure:
            async for _ in session.stream({"action": "invoke"}):
                pass
    assert failure.value.code == ErrorCode.PERMISSION_DENIED


async def test_broken_channel_does_not_replace_the_owner_permission_error(sdk_session):
    class BrokenChannel:
        async def write(self, value):
            raise BrokenPipeError("Closed worker")

    async def behavior(channel, stop):
        await stop.wait()

    async with sdk_session(behavior) as session:
        request = http_request()
        request["url"] = "https://model.example.test/v1/unapproved"
        with pytest.raises(ServiceError) as failure:
            await session._relay(BrokenChannel(), request)
    assert failure.value.code == ErrorCode.PERMISSION_DENIED
