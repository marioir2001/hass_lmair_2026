"""Tests for periodic polling lifecycle."""
import ast
import asyncio
from time import monotonic
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


def load_handler():
    source = (Path(__file__).resolve().parents[1] / "custom_components" / "light_manager_air" / "coordinator.py").read_text()
    tree = ast.parse(source)
    handler = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "UpdateHandler")
    namespace = {"monotonic": monotonic, "datetime": datetime, "timezone": timezone, "timedelta": timedelta, "RADIO_SIGNAL_EVENT": "radio_signal", "DATA_UPDATE_EVENT": "update", "_LOGGER": Mock()}
    exec(compile(ast.Module(body=[handler], type_ignores=[]), "<handler>", "exec"), namespace)
    return namespace["UpdateHandler"]


def test_overlapping_poll_is_skipped_and_later_poll_runs():
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        calls = []

        def load():
            return ["marker"]

        async def executor(fn):
            calls.append(fn)
            started.set()
            await release.wait()
            return fn()

        hass = SimpleNamespace(async_add_executor_job=executor, bus=SimpleNamespace(async_fire=Mock()))
        coordinator = SimpleNamespace(light_manager=SimpleNamespace(load_markers=load), device_id="device")
        async def fetch(_kind, fn):
            return await hass.async_add_executor_job(fn)
        coordinator.async_fetch = fetch
        handler = load_handler()(hass, coordinator, "markers", 5000)
        first = asyncio.create_task(handler._handle_update())
        await started.wait()
        await handler._handle_update()
        assert len(calls) == 1
        release.set()
        await first
        await handler._handle_update()
        assert len(calls) == 2
        assert coordinator.markers == ["marker"]

    asyncio.run(scenario())


def test_retry_after_connection_error():
    async def scenario():
        calls = 0

        async def executor(fn):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise ConnectionError("offline")
            return []

        hass = SimpleNamespace(async_add_executor_job=executor, bus=SimpleNamespace(async_fire=Mock()))
        coordinator = SimpleNamespace(light_manager=SimpleNamespace(load_markers=lambda: []), device_id="device")
        async def fetch(_kind, fn):
            return await hass.async_add_executor_job(fn)
        coordinator.async_fetch = fetch
        handler = load_handler()(hass, coordinator, "markers", 5000)
        await handler._handle_update()
        await handler._handle_update()
        assert calls == 2

    asyncio.run(scenario())



def test_repeated_failures_log_once_and_recovery_is_logged():
    async def scenario():
        async def executor(fn):
            if fail[0]:
                raise ConnectionError('offline')
            return []
        fail = [True]
        hass = SimpleNamespace(async_add_executor_job=executor, bus=SimpleNamespace(async_fire=Mock()))
        coordinator = SimpleNamespace(light_manager=SimpleNamespace(load_markers=lambda: []), device_id='device')
        async def fetch(_kind, fn):
            return await hass.async_add_executor_job(fn)
        coordinator.async_fetch = fetch
        handler_class = load_handler()
        logger = handler_class._handle_update.__globals__['_LOGGER']
        handler = handler_class(hass, coordinator, 'markers', 5000)
        await handler._handle_update()
        await handler._handle_update()
        assert logger.warning.call_count == 1
        fail[0] = False
        handler._next_retry_at = 0.0
        await handler._handle_update()
        assert logger.info.call_count == 1
        fail[0] = True
        await handler._handle_update()
        assert logger.warning.call_count == 2
    asyncio.run(scenario())
