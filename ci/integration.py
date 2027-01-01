import os

from django.conf import settings
from django.core.management import execute_from_command_line
from xmlrunner.extra.djangotestrunner import XMLTestRunner

from .database import postgres
from .runner import ReportRunner, test_modules
from .summary import prepare_reports


class IntegrationRunner(XMLTestRunner):
    test_runner = ReportRunner


def run_tests(output):
    os.environ["DJANGO_SETTINGS_MODULE"] = "club.settings"
    settings.TEST_OUTPUT_DIR = str(output)
    settings.TEST_OUTPUT_VERBOSE = 2
    settings.TEST_RUNNER = "ci.integration.IntegrationRunner"
    execute_from_command_line(["manage.py", "makemigrations", "--check", "--dry-run"])
    modules = test_modules("club")
    if not modules:
        raise SystemExit("Интеграционные тесты не найдены")
    execute_from_command_line(["manage.py", "test", *modules, "--noinput", "--shuffle"])


if __name__ == "__main__":
    output = prepare_reports("integration")
    with postgres() as database:
        os.environ.update(database)
        run_tests(output)
