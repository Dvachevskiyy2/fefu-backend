import os

from django.conf import settings
from django.core.management import execute_from_command_line

from .database import postgres
from .summary import prepare_reports


def run_tests(output):
    os.environ["DJANGO_SETTINGS_MODULE"] = "club.settings"
    settings.TEST_OUTPUT_DIR = str(output)
    settings.TEST_OUTPUT_VERBOSE = 2
    settings.TEST_RUNNER = "xmlrunner.extra.djangotestrunner.XMLTestRunner"
    execute_from_command_line(["manage.py", "makemigrations", "--check", "--dry-run"])
    execute_from_command_line(["manage.py", "test", "club", "--noinput", "--shuffle"])


if __name__ == "__main__":
    output = prepare_reports("integration")
    with postgres() as database:
        os.environ.update(database)
        run_tests(output)
