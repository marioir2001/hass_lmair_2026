import ast
import asyncio
from time import monotonic
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

root = Path(__file__).resolve().parents[1] / 'custom_components' / 'light_manager_air'


def load_classes():
    tree = ast.parse((root / 'coordinator.py').read_text())
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name in ('UpdateHandler', 'LightManagerAirCoordinator')]
    class Base:
        def __init__(self, hass, logger, name, update_interval):
            self.hass = hass
            self.last_update_success = True
            self.interval = update_interval
    names = {'monotonic': monotonic, 'datetime': datetime, 'timezone': timezone, 'asyncio': asyncio, 'timedelta': timedelta, 'DataUpdateCoordinator': Base, 'HomeAssistant': object, 'ConfigEntry': object, 'UpdateFailed': RuntimeError, '_LOGGER': Mock(), 'DOMAIN': 'lma', 'DATA_UPDATE_EVENT': 'update', 'RADIO_SIGNAL_EVENT': 'radio', 'DEFAULT_RADIO_POLLING_INTERVAL': 2000, 'DEFAULT_MARKER_UPDATE_INTERVAL': 5000, 'DEFAULT_WEATHER_UPDATE_INTERVAL': 30000, 'CONF_ENABLE_RADIO_BUS': 'radio', 'CONF_ENABLE_MARKER_UPDATES': 'marker', 'CONF_ENABLE_WEATHER_UPDATES': 'weather'}
    exec(compile(ast.Module(body=classes, type_ignores=[]), '<test>', 'exec'), names)
    return names


def make_coordinator(names, manager, options=None):
    async def executor(fn):
        return fn()
    hass = SimpleNamespace(async_add_executor_job=executor, async_create_task=asyncio.create_task, bus=SimpleNamespace(async_fire=Mock()))
    c = names['LightManagerAirCoordinator'](hass, SimpleNamespace(options=options or {}))
    c.light_manager, c.device_id = manager, 'device'
    return c


def test_coalesces_overlapping_marker_requests():
    async def run():
        names = load_classes()
        started, release = asyncio.Event(), asyncio.Event()
        calls = []
        c = make_coordinator(names, object())
        async def executor(fn):
            calls.append(1)
            started.set()
            await release.wait()
            return ['marker']
        c.hass.async_add_executor_job = executor
        a = asyncio.create_task(c.async_fetch('markers', lambda: None))
        await started.wait()
        b = asyncio.create_task(c.async_fetch('markers', lambda: None))
        await asyncio.sleep(0)
        release.set()
        assert await asyncio.gather(a, b) == [['marker'], ['marker']]
        assert len(calls) == 1
    asyncio.run(run())


def test_health_recovers_and_tolerates_two_failures():
    async def run():
        names = load_classes()
        failing = [False]
        def markers():
            if failing[0]:
                raise ConnectionError('offline')
            return ['ok']
        weather = Mock(return_value=['weather'])
        c = make_coordinator(names, SimpleNamespace(load_markers=markers, load_weather_channels=weather))
        await c._async_update_data()
        assert c._health_has_success and c.interval == timedelta(seconds=60)
        failing[0] = True
        await c._async_update_data()
        await c._async_update_data()
        try:
            await c._async_update_data()
        except RuntimeError:
            pass
        else:
            raise AssertionError('Third failure must report offline')
        failing[0] = False
        await c._async_update_data()
        assert c._health_failures == 0
        assert weather.call_count == 1
    asyncio.run(run())


def test_first_failure_prevents_setup():
    async def run():
        names = load_classes()
        def fail():
            raise ConnectionError('offline')
        c = make_coordinator(names, SimpleNamespace(load_markers=fail))
        try:
            await c._async_update_data()
        except RuntimeError:
            return
        raise AssertionError('Initial failure must fail setup')
    asyncio.run(run())


def test_disabled_optional_polling_does_not_disable_health():
    async def run():
        names = load_classes()
        options = {'radio': False, 'marker': False, 'weather': False}
        c = make_coordinator(names, SimpleNamespace(load_markers=lambda: [], load_weather_channels=lambda: []), options)
        for handler in c._update_handlers.values():
            handler.start = Mock()
        c._start_enabled_update_handler()
        for handler in c._update_handlers.values():
            handler.start.assert_not_called()
        await c._async_update_data()
        assert c._health_has_success
    asyncio.run(run())


def test_weather_failure_does_not_mark_hub_offline():
    async def run():
        names = load_classes()
        def fail():
            raise ConnectionError('weather offline')
        c = make_coordinator(names, SimpleNamespace(load_markers=lambda: ['ok'], load_weather_channels=fail))
        c.weather_channels = ['old']
        await c._async_update_data()
        assert c._health_has_success and c.weather_channels == ['old']
    asyncio.run(run())


def test_health_sensor_registers_and_removes_listener():
    tree = ast.parse((root / 'sensor.py').read_text())
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'LightManagerAirConnectionStatusSensor')
    method = next(node for node in cls.body if isinstance(node, ast.AsyncFunctionDef) and node.name == 'async_added_to_hass')
    class Parent:
        async def async_added_to_hass(self):
            pass
    cls.body = [method]
    cls.bases = [ast.Name(id='Parent', ctx=ast.Load())]
    ns = {'Parent': Parent}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), '<sensor>', 'exec'), ns)
    sensor = ns['LightManagerAirConnectionStatusSensor']()
    remove = Mock()
    sensor._coordinator = SimpleNamespace(async_add_listener=Mock(return_value=remove))
    sensor.async_on_remove = Mock()
    sensor.async_write_ha_state = Mock()
    asyncio.run(sensor.async_added_to_hass())
    sensor._coordinator.async_add_listener.assert_called_once_with(sensor.async_write_ha_state)
    sensor.async_on_remove.assert_called_once_with(remove)


def test_polling_recovers_after_outage_with_concurrent_requests():
    async def run():
        names = load_classes()
        offline = [True]
        def markers():
            if offline[0]:
                raise ConnectionError('offline')
            return ['marker']
        def radio():
            if offline[0]:
                raise ConnectionError('offline')
            return [{'signal_type': 'rf', 'signal_code': '123'}]
        c = make_coordinator(names, SimpleNamespace(load_markers=markers, load_radio_signals=radio))
        await asyncio.gather(c._update_handlers['markers']._handle_update(), c._update_handlers['radio']._handle_update())
        assert c._update_handlers['markers']._failed and c._update_handlers['radio']._failed
        offline[0] = False
        await asyncio.gather(c._update_handlers['markers']._handle_update(), c._update_handlers['radio']._handle_update(), c.async_fetch('markers', markers))
        assert c.markers == ['marker']
        assert not c._update_handlers['markers']._failed and not c._update_handlers['radio']._failed
        assert any(call.args[0] == 'radio' and call.args[1] == {'code': 'rf_123'} for call in c.hass.bus.async_fire.call_args_list)
    asyncio.run(run())


def test_health_diagnostics_track_failures_and_recovery():
    async def run():
        names = load_classes()
        offline = [False]
        def markers():
            if offline[0]:
                raise ConnectionError('offline')
            return []
        c = make_coordinator(names, SimpleNamespace(load_markers=markers, load_weather_channels=lambda: []))
        await c._async_update_data()
        assert c.health_last_success is not None and c.health_error_count == 0
        old_time = c.health_last_success
        offline[0] = True
        await c._async_update_data()
        assert c.health_error_count == 1 and c._health_failures == 1 and c.health_last_success == old_time
        offline[0] = False
        await c._async_update_data()
        assert c.health_error_count == 1 and c._health_failures == 0 and c.health_last_success >= old_time
    asyncio.run(run())


def test_fixture_download_failure_retries_setup():
    async def run():
        names = load_classes()
        class NotReady(Exception):
            pass
        def fail(_force):
            raise ConnectionError('temporary fixture download failure')
        manager = SimpleNamespace(load_fixtures=fail)
        names['ConfigEntryNotReady'] = NotReady
        names['LMAir'] = lambda *_args: manager
        names['CONF_HOST'], names['CONF_USERNAME'], names['CONF_PASSWORD'] = 'host', 'username', 'password'
        c = make_coordinator(names, manager)
        c.entry.data = {'host': 'example.test', 'username': '', 'password': ''}
        async def executor(fn, *args):
            return fn(*args)
        c.hass.async_add_executor_job = executor
        try:
            await c.async_setup()
        except NotReady:
            return
        raise AssertionError('Temporary fixture failure must retry setup')
    asyncio.run(run())
