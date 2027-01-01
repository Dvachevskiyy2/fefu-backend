from pathlib import Path
from xml.etree import ElementTree


def prepare_reports(group):
    directory = Path("reports") / group
    directory.mkdir(parents=True, exist_ok=True)
    # xmlrunner добавляет время запуска к имени каждого отчёта.
    for report in directory.glob("TEST-*.xml"):
        report.unlink()
    return directory


def main():
    print("| Тесты | Всего | Провалено | Ошибок | Пропущено |")
    print("|---|---:|---:|---:|---:|")
    failed = False
    for folder, title in (("unit", "Юнит"), ("integration", "Интеграционные")):
        files = (Path("reports") / folder).glob("TEST-*.xml")
        suites = [ElementTree.parse(path).getroot() for path in files]
        total, failures, errors, skipped = (
            sum(int(suite.get(field, "0")) for suite in suites)
            for field in ("tests", "failures", "errors", "skipped")
        )
        print(f"| {title} | {total} | {failures} | {errors} | {skipped} |")
        if not total or failures or errors or skipped:
            failed = True
    if failed:
        raise SystemExit("Часть тестов не прошла или не была выполнена")


if __name__ == "__main__":
    main()
