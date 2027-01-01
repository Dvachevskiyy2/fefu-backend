import json
from pathlib import Path

from xmlrunner import XMLTestRunner


def test_modules(folder):
    # В Python 3.13 discover пропускает подпапки без __init__.py.
    files = sorted(Path(folder).rglob("test*.py"))
    return [".".join(path.with_suffix("").parts) for path in files if path.is_file()]


class ReportRunner(XMLTestRunner):
    def run(self, suite):
        expected = suite.countTestCases()
        result = super().run(suite)
        directory = Path(self.output)
        # Число тестов берём у раннера независимо от содержимого XML.
        manifest = {
            "expected": expected,
            "ran": result.testsRun,
            "files": sorted(path.name for path in directory.glob("TEST-*.xml")),
        }
        (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return result
