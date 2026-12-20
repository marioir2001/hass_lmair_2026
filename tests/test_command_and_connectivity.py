import ast
import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import requests

root = Path(__file__).resolve().parents[1] / 'custom_components' / 'light_manager_air'
spec = importlib.util.spec_from_file_location('lmair_test', root / 'lmair.py')
lmair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lmair)


def test_commands_are_not_repeated_after_read_timeout():
    connector = lmair._LMConnector('http://example.test', '', '', adapter_ip='127.0.0.1')
    with patch.object(lmair.requests, 'post', side_effect=requests.exceptions.ReadTimeout()) as post:
        try:
            connector.send('/control', cmd={'cmd': 'toggle'}, retry=True)
        except ConnectionError:
            pass
        else:
            raise AssertionError('Expected connection error')
        assert post.call_count == 1


def test_connect_timeout_retry_retains_timeout():
    connector = lmair._LMConnector('http://example.test', '', '', adapter_ip='127.0.0.1')
    response = Mock(status_code=200, reason='OK')
    with patch.object(lmair.requests, 'post', side_effect=[requests.exceptions.ConnectTimeout(), response]) as post:
        assert connector.send('/control', cmd={'cmd': 'x'}, retry=True, timeout=2500) is response
        assert [x.kwargs['timeout'] for x in post.call_args_list] == [2.5, 2.5]


def test_weather_failure_keeps_hub_refresh_successful():
    tree = ast.parse((root / 'coordinator.py').read_text())
    cls = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == 'LightManagerAirCoordinator')
    fn = next(x for x in cls.body if isinstance(x, ast.AsyncFunctionDef) and x.name == '_async_update_data')
    ns = {'_LOGGER': Mock(), 'UpdateFailed': RuntimeError, 'DATA_UPDATE_EVENT': 'update'}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), '<test>', 'exec'), ns)
    async def executor(fn):
        return fn()
    def fail():
        raise ConnectionError('weather unavailable')
    handler = SimpleNamespace(_failed=False)
    obj = SimpleNamespace(light_manager=SimpleNamespace(load_markers=lambda: ['marker'], load_weather_channels=fail), hass=SimpleNamespace(async_add_executor_job=executor, bus=SimpleNamespace(async_fire=Mock())), weather_channels=['previous'], _update_handlers={'weather': handler}, device_id='device')
    asyncio.run(ns['_async_update_data'](obj))
    assert obj.markers == ['marker'] and obj.weather_channels == ['previous']
    assert handler._failed
    obj.hass.bus.async_fire.assert_called_once()


def test_marker_failure_reports_hub_refresh_failure():
    tree = ast.parse((root / 'coordinator.py').read_text())
    cls = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == 'LightManagerAirCoordinator')
    fn = next(x for x in cls.body if isinstance(x, ast.AsyncFunctionDef) and x.name == '_async_update_data')
    ns = {'_LOGGER': Mock(), 'UpdateFailed': RuntimeError, 'DATA_UPDATE_EVENT': 'update'}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), '<test>', 'exec'), ns)
    async def executor(fn):
        raise ConnectionError('hub unavailable')
    obj = SimpleNamespace(light_manager=SimpleNamespace(load_markers=lambda: []), hass=SimpleNamespace(async_add_executor_job=executor))
    try:
        asyncio.run(ns['_async_update_data'](obj))
    except RuntimeError:
        return
    raise AssertionError('Expected hub refresh failure')
