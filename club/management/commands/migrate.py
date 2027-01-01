from time import monotonic, sleep

from django.core.management import CommandError
from django.core.management.commands.migrate import Command as MigrateCommand
from django.db import connections


MIGRATION_LOCK = 0x434C5542  # CLUB


class Command(MigrateCommand):
    def handle(self, *args, **options):
        # Блокируем до построения плана, чтобы второй процесс увидел уже применённые миграции.
        with connections[options["database"]].cursor() as cursor:
            deadline = monotonic() + 30
            while True:
                cursor.execute("SELECT pg_try_advisory_lock(%s)", [MIGRATION_LOCK])
                if cursor.fetchone()[0]:
                    break
                if monotonic() >= deadline:
                    raise CommandError("Не удалось дождаться завершения миграций")
                sleep(0.1)

            try:
                return super().handle(*args, **options)
            finally:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [MIGRATION_LOCK])
