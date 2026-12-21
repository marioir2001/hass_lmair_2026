import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

root = Path(__file__).resolve().parents[1] / 'custom_components' / 'light_manager_air'


def test_listener_is_released():
    tree = ast.parse((root / 'base_entity.py').read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'LightManagerAirBaseEntity')
    method = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'async_added_to_hass')
    class Parent:
        async def async_added_to_hass(self):
            pass
    cls.body = [method]
    cls.bases = [ast.Name(id='Parent', ctx=ast.Load())]
    ns = {'Parent': Parent, 'DATA_UPDATE_EVENT': 'update'}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[cls], type_ignores=[])), '<test>', 'exec'), ns)
    obj = ns['LightManagerAirBaseEntity']()
    unsubscribe = Mock()
    obj.hass = SimpleNamespace(bus=SimpleNamespace(async_listen=Mock(return_value=unsubscribe)))
    obj._update_marker_state = Mock()
    obj._handle_coordinator_update = Mock()
    obj.async_on_remove = Mock()
    asyncio.run(obj.async_added_to_hass())
    obj.async_on_remove.assert_called_once_with(unsubscribe)


def test_missing_humidity_does_not_raise():
    for filename in ('sensor.py', '__init__.py'):
        tree = ast.parse((root / filename).read_text())
        matches = [n for n in ast.walk(tree) if isinstance(n, ast.If) and 'channel.humidity is not None and channel.humidity > 0' in ast.unparse(n.test)]
        assert matches
        for node in matches:
            expr = compile(ast.Expression(node.test), '<condition>', 'eval')
            assert eval(expr, {'channel': SimpleNamespace(humidity=None), 'humidity_key': ('humidity', 1), 'added_channels': set()}) is False
            assert eval(expr, {'channel': SimpleNamespace(humidity=50), 'humidity_key': ('humidity', 1), 'added_channels': set()}) is True


