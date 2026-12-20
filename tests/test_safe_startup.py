import ast
from pathlib import Path

root = Path(__file__).resolve().parents[1] / 'custom_components' / 'light_manager_air'


def test_setup_does_not_remove_registry_entries_on_partial_configuration():
    tree = ast.parse((root / '__init__.py').read_text())
    setup = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef) and node.name == 'async_setup_entry')
    calls = {node.func.id for node in ast.walk(setup) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert '_async_cleanup_removed_entities' not in calls
    assert '_async_cleanup_removed_devices' not in calls
