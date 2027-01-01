import unittest
from pathlib import Path

from xmlrunner import XMLTestRunner

from .summary import prepare_reports


def main():
    output = prepare_reports("unit")
    loader = unittest.TestLoader()
    # Тесты из club требуют Django и выполняются отдельно.
    modules = [path.stem for path in sorted(Path(".").glob("test*.py"))]
    suite = loader.loadTestsFromNames(modules)
    if Path("tests").is_dir():
        suite.addTests(loader.discover("tests"))
    if not suite.countTestCases():
        raise SystemExit("Юнит-тесты не найдены")
    result = XMLTestRunner(output=str(output), verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
