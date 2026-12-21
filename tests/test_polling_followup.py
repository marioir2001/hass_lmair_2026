"""Regression tests for backoff, shared health checks, and safe unload."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import test_health_and_polling as helpers


def test_polling_backoff_is_bounded_and_resets_after_success():
    async def run():
        names = helpers.load_classes()
        now = [100.0]
        names["monotonic"] = lambda: now[0]
        load = Mock(side_effect=ConnectionError("offline"))
        c = helpers.make_coordinator(names, SimpleNamespace(load_radio_signals=load))
        handler = c._update_handlers["radio"]
        for _ in range(2):
            await handler._handle_update()
            now[0] += 2
        assert handler.consecutive_failures == 2
        await handler._handle_update()
        assert handler.skipped_backoff == 1 and load.call_count == 2
        for _ in range(12):
            now[0] = handler._next_retry_at
            await handler._handle_update()
            assert handler._next_retry_at - now[0] <= 30
        now[0] = handler._next_retry_at
        load.side_effect = None
        load.return_value = []
        await handler._handle_update()
        assert handler._next_retry_at == 0
        assert handler.consecutive_failures == 0
        await handler._handle_update()
        assert handler.successes == 2
    asyncio.run(run())


def test_health_reuses_recent_marker_poll_but_explicit_refresh_fetches():
    async def run():
        names = helpers.load_classes()
        now = [100.0]
        names["monotonic"] = lambda: now[0]
        markers = Mock(return_value=["initial"])
        c = helpers.make_coordinator(names, SimpleNamespace(
            load_markers=markers, load_weather_channels=lambda: []
        ))
        await c._async_update_data()
        handler = c._update_handlers["markers"]
        handler._unsubscribe = Mock()
        markers.return_value = ["periodic"]
        await handler._handle_update()
        await c._async_update_data()
        assert markers.call_count == 2
        assert c.markers == ["periodic"]
        # Explicit commands must still refresh marker state.
        c.async_refresh = AsyncMock(side_effect=c._async_update_data)
        markers.return_value = ["after command"]
        await c.async_refresh_after_command()
        assert c.markers == ["after command"]
        assert markers.call_count == 3
        # A stale or already-consumed poll cannot hide a new failure.
        now[0] += 61
        await c._async_update_data()
        assert markers.call_count == 4
    asyncio.run(run())


def test_health_uses_poll_failure_without_duplicate_request_and_recovers():
    async def run():
        names = helpers.load_classes()
        names["monotonic"] = lambda: 100.0
        markers = Mock(return_value=[])
        c = helpers.make_coordinator(names, SimpleNamespace(
            load_markers=markers, load_weather_channels=lambda: []
        ))
        await c._async_update_data()
        handler = c._update_handlers["markers"]
        handler._unsubscribe = Mock()
        markers.side_effect = ConnectionError("offline")
        await handler._handle_update()
        await c._async_update_data()
        assert markers.call_count == 2
        assert c._health_failures == 1
        markers.side_effect = None
        await handler._handle_update()
        await c._async_update_data()
        assert markers.call_count == 3 and c._health_failures == 0
    asyncio.run(run())


def test_unload_drains_active_fetch_and_suppresses_late_event():
    async def run():
        names = helpers.load_classes()
        c = helpers.make_coordinator(names, SimpleNamespace(load_markers=lambda: []))
        c.markers = ["unchanged"]
        started, release = asyncio.Event(), asyncio.Event()
        async def executor(fn):
            started.set()
            await release.wait()
            return ["late"]
        c.hass.async_add_executor_job = executor
        handler = c._update_handlers["markers"]
        unsub = Mock()
        handler._unsubscribe = unsub
        active = asyncio.create_task(handler._handle_update())
        await started.wait()
        unload = asyncio.create_task(c.async_stop())
        await asyncio.sleep(0)
        assert not unload.done()
        release.set()
        await asyncio.gather(active, unload)
        unsub.assert_called_once()
        c.hass.bus.async_fire.assert_not_called()
        assert c.markers == ["unchanged"] and handler.discarded_updates == 1
        assert not c._fetch_tasks
    asyncio.run(run())


def test_stopped_timer_callback_cannot_restart_polling():
    async def run():
        names = helpers.load_classes()
        tracker = Mock(return_value=Mock())
        names["async_track_time_interval"] = tracker
        load = Mock(return_value=[])
        c = helpers.make_coordinator(names, SimpleNamespace(load_markers=load))
        handler = c._update_handlers["markers"]
        handler.start(immediate=False)
        stale_callback = tracker.call_args.args[1]
        handler.stop()
        await stale_callback()
        load.assert_not_called()
    asyncio.run(run())


def test_first_refresh_starts_only_radio_immediately():
    async def run():
        names = helpers.load_classes()
        names.update({
            "CONF_RADIO_POLLING_INTERVAL": "radio_interval",
            "CONF_MARKER_UPDATE_INTERVAL": "marker_interval",
            "CONF_WEATHER_UPDATE_INTERVAL": "weather_interval",
        })
        c = helpers.make_coordinator(names, SimpleNamespace())
        for handler in c._update_handlers.values():
            handler.start = Mock()
        c._start_enabled_update_handler(initial=True)
        c._update_handlers["radio"].start.assert_called_once_with(None)
        c._update_handlers["markers"].start.assert_called_once_with(None, immediate=False)
        c._update_handlers["weather"].start.assert_called_once_with(None, immediate=False)
    asyncio.run(run())
