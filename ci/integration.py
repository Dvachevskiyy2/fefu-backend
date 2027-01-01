import os
import secrets

from django.conf import settings
from django.core.management import execute_from_command_line
from testcontainers.community.postgres import PostgresContainer


def run_tests():
    os.environ["DJANGO_SETTINGS_MODULE"] = "club.settings"
    settings.TEST_OUTPUT_DIR = "reports/integration"
    settings.TEST_OUTPUT_VERBOSE = 2
    settings.TEST_RUNNER = "xmlrunner.extra.djangotestrunner.XMLTestRunner"
    execute_from_command_line(["manage.py", "makemigrations", "--check", "--dry-run"])
    execute_from_command_line(["manage.py", "test", "club", "--noinput", "--shuffle"])


if __name__ == "__main__":
    with PostgresContainer(
        "postgres:18", username="club", password=secrets.token_urlsafe(24), dbname="club", driver=None
    ) as db:
        os.environ.update(
            POSTGRES_HOST=db.get_container_host_ip(),
            POSTGRES_PORT=str(db.get_exposed_port(5432)),
            POSTGRES_DB=db.dbname,
            POSTGRES_USER=db.username,
            POSTGRES_PASSWORD=db.password,
        )
        run_tests()
