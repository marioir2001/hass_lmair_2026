import ast
import asyncio
import copy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

root = Path(__file__).resolve().parents[1] / 'custom_components' / 'light_manager_air'


def class_method(filename, class_name, method_name, namespace, parent=None):
    tree = ast.parse((root / filename).read_text())
    cls = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == class_name)
    method = next(x for x in cls.body if isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef)) and x.name == method_name)
    cls.body = [method]
    cls.bases = [ast.Name(id='Parent', ctx=ast.Load())] if parent else []
    if parent:
        namespace['Parent'] = parent
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), '<test>', 'exec'), namespace)
    return namespace[class_name]


def test_radio_listener_unsubscribes_on_remove():
    class Parent:
        async def async_added_to_hass(self):
            pass
    cls = class_method('event.py', 'LightManagerAirRadioEvent', 'async_added_to_hass', {'RADIO_SIGNAL_EVENT': 'radio'}, Parent)
    entity = cls()
    unsubscribe = Mock()
    entity.hass = SimpleNamespace(bus=SimpleNamespace(async_listen=Mock(return_value=unsubscribe)))
    entity._handle_event = Mock()
    entity.async_on_remove = Mock()
    asyncio.run(entity.async_added_to_hass())
    entity.async_on_remove.assert_called_once_with(unsubscribe)


def test_weather_condition_uses_latest_value():
    cls = class_method('weather.py', 'LightManagerAirWeather', 'condition', {'HA_CONDITION_MAP': {1: 'sunny', 2: 'rainy'}})
    entity = cls()
    channel = SimpleNamespace(weather_id=1)
    entity._get_weather_channel = lambda: channel
    assert entity.condition == 'sunny'
    channel.weather_id = 2
    assert entity.condition == 'rainy'
    entity._get_weather_channel = lambda: None
    assert entity.condition is None


def test_simultaneous_position_saves_preserve_both():
    async def run():
        data = {}
        class Store:
            async def async_load(self):
                result = copy.deepcopy(data)
                await asyncio.sleep(0)
                return result
            async def async_save(self, value):
                await asyncio.sleep(0)
                data.clear()
                data.update(value)
        cls = class_method('cover.py', 'LightManagerAirCover', '_save_position', {'_LOGGER': Mock()})
        lock = asyncio.Lock()
        first, second = cls(), cls()
        for obj, name, position in [(first, 'one', 20), (second, 'two', 80)]:
            obj._position_store_lock = lock
            obj._store = Store()
            obj._unique_id = name
            obj._tc = SimpleNamespace(current_position=lambda p=position: p)
        await asyncio.gather(first._save_position(), second._save_position())
        assert data['positions'] == {'one': 20, 'two': 80}
    asyncio.run(run())


def test_invalid_interval_uses_default():
    tree = ast.parse((root / 'coordinator.py').read_text())
    cls = next(x for x in tree.body if isinstance(x, ast.ClassDef) and x.name == 'UpdateHandler')
    from datetime import timedelta
    tracker = Mock(return_value=Mock())
    ns = {'timedelta': timedelta, 'async_track_time_interval': tracker}
    exec(compile(ast.Module(body=[cls], type_ignores=[]), '<handler>', 'exec'), ns)
    def discard(coroutine):
        coroutine.close()
    hass = SimpleNamespace(async_create_task=discard)
    handler = ns['UpdateHandler'](hass, object(), 'markers', 5000)
    handler.start(-1)
    assert tracker.call_args.args[2] == timedelta(seconds=5)
