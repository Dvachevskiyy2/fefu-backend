import unittest
from pathlib import Path

from .runner import ReportRunner, test_modules
from .summary import prepare_reports


def main():
    output = prepare_reports("unit")
    modules = [path.stem for path in sorted(Path(".").glob("test*.py"))]
    suite = unittest.TestLoader().loadTestsFromNames(modules + test_modules("tests"))
    if not suite.countTestCases():
        raise SystemExit("Юнит-тесты не найдены")
    result = ReportRunner(output=str(output), verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
