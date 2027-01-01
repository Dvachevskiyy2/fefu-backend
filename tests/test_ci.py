import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ci.summary import read_reports


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        shutil.copytree(
            Path(__file__).parents[1] / "ci", root / "ci", ignore=shutil.ignore_patterns("__pycache__")
        )
        nested = root / "tests" / "unit"
        nested.mkdir(parents=True)
        (root / "tests" / "__init__.py").touch()
        # Одинаковые имена файлов, в tests/unit нет __init__.py.
        for folder, expected in ((root, 4), (nested, 5)):
            (folder / "test_price.py").write_text(
                "import unittest\n"
                "class PriceTests(unittest.TestCase):\n"
                "    def test_price(self):\n"
                f"        self.assertEqual(2 + 2, {expected})\n",
                encoding="utf-8",
            )
        result = subprocess.run(
            [sys.executable, "-m", "ci.unit"], cwd=root, capture_output=True, timeout=30
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.reports = root / "reports" / "unit"

    def test_nested_failure_is_reported(self):
        self.assertEqual(read_reports(self.reports), (2, 1, 0, 0))

    def test_missing_failure_report_is_rejected(self):
        next(self.reports.glob("TEST-tests.unit.*.xml")).unlink()
        with self.assertRaises(ValueError):
            read_reports(self.reports)
