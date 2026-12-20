import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

root = Path(__file__).resolve().parents[1] / 'custom_components' / 'light_manager_air'


def load_setup(filename, classes):
    tree = ast.parse((root / filename).read_text())
    fn = next(x for x in tree.body if isinstance(x, ast.AsyncFunctionDef) and x.name == 'async_setup_entry')
    fn.returns = None
    for arg in fn.args.args:
        arg.annotation = None
    ns = {'DOMAIN': 'lma', 'DATA_UPDATE_EVENT': 'update', 'callback': lambda f: f, 'LightManagerAirCoordinator': object}
    for name in classes:
        ns[name] = lambda *args, _name=name: (_name, getattr(args[-1], 'channel_id', None))
    exec(compile(ast.Module(body=[fn], type_ignores=[]), '<setup>', 'exec'), ns)
    return ns['async_setup_entry']


def test_late_weather_sensors_are_added_once():
    names = ['LightManagerAirLastRadioSignalSensor', 'LightManagerAirIPAddressSensor', 'LightManagerAirConnectionStatusSensor', 'LightManagerAirCountSensor', 'LightManagerAirTemperatureSensor', 'LightManagerAirHumiditySensor']
    setup = load_setup('sensor.py', names)
    listeners = []
    hass = SimpleNamespace(data={'lma': {'entry': SimpleNamespace(weather_channels=[], device_id='dev')}}, bus=SimpleNamespace(async_listen=lambda event, fn: listeners.append(fn) or Mock()))
    entry = SimpleNamespace(entry_id='entry', async_on_unload=Mock())
    add = Mock()
    asyncio.run(setup(hass, entry, add))
    coordinator = hass.data['lma']['entry']
    coordinator.weather_channels = [SimpleNamespace(weather_id=None, channel_id=2, temperature=20, humidity=55)]
    evt = SimpleNamespace(data={'device_id': 'dev'})
    listeners[0](evt)
    listeners[0](evt)
    assert add.call_count == 2
    assert add.call_args.args[0] == [('LightManagerAirTemperatureSensor', 2), ('LightManagerAirHumiditySensor', 2)]
    entry.async_on_unload.assert_called_once()


def test_late_weather_entity_is_added_once():
    setup = load_setup('weather.py', ['LightManagerAirWeather'])
    listeners = []
    hass = SimpleNamespace(data={'lma': {'entry': SimpleNamespace(weather_channels=[], device_id='dev')}}, bus=SimpleNamespace(async_listen=lambda event, fn: listeners.append(fn) or Mock()))
    entry = SimpleNamespace(entry_id='entry', async_on_unload=Mock())
    add = Mock()
    asyncio.run(setup(hass, entry, add))
    hass.data['lma']['entry'].weather_channels = [SimpleNamespace(weather_id=800, channel_id=3)]
    listeners[0](SimpleNamespace(data={'device_id': 'other'}))
    assert not add.called
    evt = SimpleNamespace(data={'device_id': 'dev'})
    listeners[0](evt)
    listeners[0](evt)
    add.assert_called_once_with([('LightManagerAirWeather', 3)])
    entry.async_on_unload.assert_called_once()
