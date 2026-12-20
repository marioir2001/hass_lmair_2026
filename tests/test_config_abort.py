import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

root = Path(__file__).resolve().parents[1] / 'custom_components' / 'light_manager_air'


def test_duplicate_entry_abort_is_not_swallowed():
    tree = ast.parse((root / 'config_flow.py').read_text())
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'LightManagerAirConfigFlow')
    fn = next(node for node in cls.body if isinstance(node, ast.AsyncFunctionDef) and node.name == 'async_step_user')
    fn.returns = None
    for arg in fn.args.args:
        arg.annotation = None
    class AbortFlow(Exception):
        pass
    class Manager:
        @staticmethod
        def discover():
            return []
        def __init__(self, *_args):
            self.host, self.username, self.password = 'host', '', ''
            self.fw_version, self.mac_address = '12.0', 'mac'
    ns = {'LMAir': Manager, 'AbortFlow': AbortFlow, 'CONF_HOST': 'host', 'CONF_USERNAME': 'username', 'CONF_PASSWORD': 'password', 'MINIMUM_FIRMWARE_VERSION': '11.1', 'version': SimpleNamespace(parse=lambda value: tuple(int(x) for x in value.split('.'))), '_LOGGER': Mock()}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), '<config>', 'exec'), ns)
    async def executor(fn, *args):
        return fn(*args)
    async def set_id(_value):
        pass
    def abort():
        raise AbortFlow('already_configured')
    flow = SimpleNamespace(hass=SimpleNamespace(async_add_executor_job=executor), async_set_unique_id=set_id, _abort_if_unique_id_configured=abort)
    try:
        asyncio.run(ns['async_step_user'](flow, {'host': 'host'}))
    except AbortFlow:
        return
    raise AssertionError('The duplicate-entry abort was swallowed')
