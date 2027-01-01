import json
import sys
from pathlib import Path
from xml.etree import ElementTree


def prepare_reports(group):
    directory = Path("reports") / group
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "manifest.json").unlink(missing_ok=True)
    # xmlrunner добавляет время запуска к имени каждого отчёта.
    for report in directory.glob("TEST-*.xml"):
        report.unlink()
    return directory


def read_reports(directory):
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    files = list(directory.glob("TEST-*.xml"))
    if not files or sorted(path.name for path in files) != manifest["files"]:
        raise ValueError("Набор XML-файлов не совпадает с результатами запуска")

    suites = [ElementTree.parse(path).getroot() for path in files]
    for suite in suites:
        if suite.tag != "testsuite" or len(suite.findall("testcase")) != int(suite.attrib["tests"]):
            raise ValueError("Неполный XML-отчёт")
    totals = tuple(
        sum(int(suite.attrib[field]) for suite in suites)
        for field in ("tests", "failures", "errors", "skipped")
    )
    if not (manifest["expected"] == manifest["ran"] == totals[0]):
        raise ValueError("Число тестов в XML не совпадает с результатами запуска")
    return totals


def main():
    print("| Тесты | Всего | Провалено | Ошибок | Пропущено |")
    print("|---|---:|---:|---:|---:|")
    failed = False
    for folder, title in (("unit", "Юнит"), ("integration", "Интеграционные")):
        try:
            total, failures, errors, skipped = read_reports(Path("reports") / folder)
        except (OSError, ValueError, KeyError, TypeError, ElementTree.ParseError) as error:
            print(f"| {title} | Ошибка отчёта | — | — | — |")
            print(f"Ошибка отчёта {folder} — {error}", file=sys.stderr)
            failed = True
            continue
        print(f"| {title} | {total} | {failures} | {errors} | {skipped} |")
        if not total or failures or errors or skipped:
            failed = True
    if failed:
        raise SystemExit("Часть тестов не прошла или не была выполнена")


if __name__ == "__main__":
    main()
