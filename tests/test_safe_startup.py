import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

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
        object(), SimpleNamespace(entry_id="entry"), object()))
    assert removed == ["removed"]
    registry.async_remove.assert_called_once_with("cover.removed")


def test_cleanup_is_called_on_setup():
    tree = ast.parse((root / "__init__.py").read_text())
    setup = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "async_setup_entry")
    calls = {n.func.id for n in ast.walk(setup) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert {"_async_cleanup_removed_entities", "_async_cleanup_removed_devices"} <= calls


def test_missing_weather_sample_is_treated_as_removed_by_original_cleanup():
    """Characterize the original cleanup when a transient sample is missing."""
    tree = ast.parse((root / "__init__.py").read_text())
    fn = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_async_cleanup_removed_entities")
    fn.returns = None
    for arg in fn.args.args:
        arg.annotation = None
    weather = SimpleNamespace(config_entry_id="entry", platform="light_manager_air",
                              unique_id="device_temperature_1", domain="sensor",
                              entity_id="sensor.temperature", device_id=None,
                              name="temperature", original_name="temperature")
    registry = SimpleNamespace(entities={weather.entity_id: weather}, async_remove=Mock())
    ns = {"_expected_entity_registry_keys": lambda hass, coordinator: set(),
          "er": SimpleNamespace(async_get=lambda hass: registry),
          "DOMAIN": "light_manager_air", "_LOGGER": Mock()}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "<cleanup>", "exec"), ns)
    removed = asyncio.run(ns["_async_cleanup_removed_entities"](
        object(), SimpleNamespace(entry_id="entry"), object()))
    assert removed == ["temperature"]
    registry.async_remove.assert_called_once_with("sensor.temperature")
