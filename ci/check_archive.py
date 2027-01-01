import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from urllib.request import urlopen

import psycopg

from .database import postgres


def bash_path():
    git = shutil.which("git")
    if os.name == "nt" and git:
        git_bash = Path(git).parents[1] / "bin" / "bash.exe"
        if git_bash.is_file():
            return str(git_bash)
    return "bash"


def wait_for_server(server, url):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise RuntimeError("Сервер завершился при запуске")
        try:
            with urlopen(url + "/auth/csrf", timeout=2) as response:
                if response.status == 200:
                    return
        except (URLError, TimeoutError):
            time.sleep(0.3)
    raise TimeoutError("Сервер из архива не запустился")


def check_migrations(database):
    expected = {path.stem for path in Path("club/migrations").glob("[0-9]*.py")}
    with psycopg.connect(
        host=database["POSTGRES_HOST"], port=database["POSTGRES_PORT"],
        dbname=database["POSTGRES_DB"], user=database["POSTGRES_USER"],
        password=database["POSTGRES_PASSWORD"], connect_timeout=5,
    ) as connection:
        applied = {name for name, in connection.execute("SELECT name FROM django_migrations WHERE app = 'club'")}
    if not expected or applied != expected:
        raise RuntimeError(f"Миграции приложения не совпадают с исходниками: {expected ^ applied}")


def check_archive(database):
    with TemporaryDirectory() as tmp:
        shutil.copyfile("dist/club.pyz", Path(tmp) / "club.pyz")
        env = {**os.environ, **database, "SHIV_ROOT": str(Path(tmp) / "cache")}
        command = [sys.executable, "-I", "-S", "club.pyz"]
        subprocess.run([*command, "check"], cwd=tmp, env=env, check=True, timeout=60)

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            address = f"127.0.0.1:{sock.getsockname()[1]}"
        url = f"http://{address}"
        server = subprocess.Popen([*command, "runserver", address, "--noreload"], cwd=tmp, env=env)
        try:
            wait_for_server(server, url)
            check_migrations(database)
            password = secrets.token_urlsafe(24)
            subprocess.run(
                [*command, "createsuperuser", "--noinput", "--username", "admin", "--email", "admin@example.org"],
                cwd=tmp, env={**env, "DJANGO_SUPERUSER_PASSWORD": password}, check=True, timeout=30,
            )
            subprocess.run(
                [bash_path(), "--noprofile", "--norc", Path("requests.sh").resolve().as_posix()],
                cwd=tmp, check=True, timeout=180, stdout=subprocess.DEVNULL,
                env={**env, "BASE_URL": url, "ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": password,
                     "LEGACY_BOOKING_ID": "", "LEGACY_USER_ID": ""},
            )
        finally:
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    with postgres() as database:
        check_archive(database)
