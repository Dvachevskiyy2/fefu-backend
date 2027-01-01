import secrets
from contextlib import contextmanager

from testcontainers.community.postgres import PostgresContainer


@contextmanager
def postgres():
    with PostgresContainer(
        "postgres:18", username="club", password=secrets.token_urlsafe(24), dbname="club", driver=None
    ) as db:
        yield {
            "POSTGRES_HOST": db.get_container_host_ip(),
            "POSTGRES_PORT": str(db.get_exposed_port(5432)),
            "POSTGRES_DB": db.dbname,
            "POSTGRES_USER": db.username,
            "POSTGRES_PASSWORD": db.password,
        }
