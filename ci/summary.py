from pathlib import Path
from xml.etree import ElementTree


def main():
    print("| Тесты | Всего | Провалено | Ошибок | Пропущено |")
    print("|---|---:|---:|---:|---:|")
    failed = False
    for folder, title in (("unit", "Юнит"), ("integration", "Интеграционные")):
        files = (Path("reports") / folder).glob("*.xml")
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
