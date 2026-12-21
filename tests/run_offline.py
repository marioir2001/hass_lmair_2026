"""Run the offline regression suite without pytest or any physical device."""
import importlib
import os
from pathlib import Path
import sys
import traceback
import unittest


def main():
    """Execute plain test functions and unittest cases, disabling hardware tests."""
    os.environ.pop("LMAIR_RUN_HARDWARE_TESTS", None)
    tests = Path(__file__).resolve().parent
    sys.path.insert(0, str(tests))
    passed = failed = skipped = 0
    for path in sorted(tests.glob("test_*.py")):
        module = importlib.import_module(path.stem)
        suite = unittest.defaultTestLoader.loadTestsFromModule(module)
        if suite.countTestCases():
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            errors = len(result.failures) + len(result.errors)
            skipped += len(result.skipped)
            failed += errors
            passed += result.testsRun - errors - len(result.skipped)
        for name in sorted(vars(module)):
            fn = getattr(module, name)
            if name.startswith("test_") and callable(fn):
                try:
                    fn()
                    passed += 1
                    print(f"PASS {path.stem}.{name}")
                except Exception:
                    failed += 1
                    print(f"FAIL {path.stem}.{name}")
                    traceback.print_exc()
    print(f"{passed} passed, {failed} failed, {skipped} skipped")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
