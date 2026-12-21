import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

root = Path(__file__).resolve().parents[1] / "custom_components" / "light_manager_air"


def test_cleanup_removes_stale_entities_only_from_this_entry():
    tree = ast.parse((root / "__init__.py").read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_async_cleanup_removed_entities")
    fn.returns = None
    for arg in fn.args.args:
        arg.annotation = None
    def entity(uid, config_entry="entry", platform="light_manager_air"):
        return SimpleNamespace(config_entry_id=config_entry, platform=platform, unique_id=uid,
                               domain="cover", entity_id="cover." + uid, device_id=None,
                               name=uid, original_name=uid)
    registry = SimpleNamespace(entities={x.unique_id: x for x in [
        entity("retained"), entity("removed"), entity("other", config_entry="other"),
        entity("foreign", platform="other"),
    ]}, async_remove=Mock())
    ns = {"_expected_entity_registry_keys": lambda hass, coordinator: {("cover", "retained")},
          "er": SimpleNamespace(async_get=lambda hass: registry), "DOMAIN": "light_manager_air",
          "_LOGGER": Mock()}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "<cleanup>", "exec"), ns)
    removed = asyncio.run(ns["_async_cleanup_removed_entities"](
        object(), SimpleNamespace(entry_id="entry"), SimpleNamespace(device_id="device")))
    assert removed == ["removed"]
    registry.async_remove.assert_called_once_with("cover.removed")


def test_cleanup_is_called_on_setup():
    tree = ast.parse((root / "__init__.py").read_text())
    setup = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "async_setup_entry")
    calls = {n.func.id for n in ast.walk(setup) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "_async_cleanup_if_confirmed" in calls


def test_missing_weather_sample_is_preserved():
    """A transient missing sample is not evidence that a sensor was deleted."""
    tree = ast.parse((root / "__init__.py").read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_async_cleanup_removed_entities")
    fn.returns = None
    for arg in fn.args.args:
        arg.annotation = None
    def item(domain, unique_id):
        return SimpleNamespace(config_entry_id="entry", platform="light_manager_air",
                               unique_id=unique_id, domain=domain,
                               entity_id=domain + ".test", device_id=None,
                               name="test", original_name="test")
    samples = [item("sensor", "device_temperature_1"), item("sensor", "device_humidity_2"),
               item("switch", "device_marker_1"), item("weather", "device_weather_1")]
    registry = SimpleNamespace(entities={item.unique_id: item for item in samples}, async_remove=Mock())
    ns = {"_expected_entity_registry_keys": lambda hass, coordinator: set(),
          "er": SimpleNamespace(async_get=lambda hass: registry),
          "DOMAIN": "light_manager_air", "_LOGGER": Mock()}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "<cleanup>", "exec"), ns)
    removed = asyncio.run(ns["_async_cleanup_removed_entities"](
        object(), SimpleNamespace(entry_id="entry"), SimpleNamespace(device_id="device")))
    assert removed == []
    registry.async_remove.assert_not_called()


def test_cleanup_runs_only_for_confirmed_snapshot():
    tree = ast.parse((root / "__init__.py").read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_async_cleanup_if_confirmed")
    entities, devices = AsyncMock(return_value=["old entity"]), AsyncMock(return_value=["old zone"])
    ns = {"_async_cleanup_removed_entities": entities, "_async_cleanup_removed_devices": devices, "_LOGGER": Mock()}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "<cleanup>", "exec"), ns)

    async def run(confirmed):
        async def executor(func):
            if isinstance(confirmed, Exception):
                raise confirmed
            return confirmed
        hass = SimpleNamespace(async_add_executor_job=executor)
        coordinator = SimpleNamespace(light_manager=SimpleNamespace(configuration_matches_fresh_snapshot=Mock()))
        return await ns["_async_cleanup_if_confirmed"](hass, object(), coordinator)

    assert asyncio.run(run(False)) == ([], [], True)
    assert asyncio.run(run(ConnectionError("offline"))) == ([], [], True)
    entities.assert_not_awaited()
    devices.assert_not_awaited()
    assert asyncio.run(run(True)) == (["old entity"], ["old zone"], False)
    entities.assert_awaited_once()
    devices.assert_awaited_once()


def test_cleanup_preserves_shared_devices_and_removes_unshared_stale_zone():
    tree = ast.parse((root / "__init__.py").read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_async_cleanup_removed_devices")
    fn.returns = None
    for arg in fn.args.args:
        arg.annotation = None
    def device(name, entries):
        return SimpleNamespace(id=name, name=name, identifiers={("light_manager_air", name)}, config_entries=set(entries))
    all_devices = [device("stale", ["entry"]), device("shared", ["entry", "other"]), device("current", ["entry"])]
    registry = SimpleNamespace(async_remove_device=Mock())
    ns = {"_expected_device_identifiers": lambda h, c: {("light_manager_air", "current")},
          "er": SimpleNamespace(async_get=lambda h: SimpleNamespace(entities={})),
          "dr": SimpleNamespace(async_get=lambda h: registry, async_entries_for_config_entry=lambda r, e: all_devices),
          "DOMAIN": "light_manager_air", "_LOGGER": Mock()}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "<cleanup>", "exec"), ns)
    removed = asyncio.run(ns["_async_cleanup_removed_devices"](object(), SimpleNamespace(entry_id="entry"), object()))
    assert removed == ["stale"]
    registry.async_remove_device.assert_called_once_with("stale")
