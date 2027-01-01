import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def build():
    output = Path("dist/club.pyz")
    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory() as tmp:
        # Отдельное окружение, чтобы в архив не попали тесты и инструменты CI.
        runtime = Path(tmp) / "runtime"
        # Убираем зависимость контрольных сумм пакетов от пути временной папки.
        subprocess.run(["uv", "venv", "--relocatable", "--python", sys.executable, runtime], check=True)
        subprocess.run([
            "uv", "sync", "--locked", "--no-default-groups", "--no-install-project",
            "--python", sys.executable, "--link-mode", "copy",
        ], check=True, env={**os.environ, "UV_PROJECT_ENVIRONMENT": str(runtime)})
        packages = next(runtime.rglob("site-packages"))

        for module in ("manage.py", "models.py", "service.py", "repository.py"):
            shutil.copyfile(module, packages / module)
        shutil.copytree("club", packages / "club", ignore=shutil.ignore_patterns("__pycache__", "test*.py"))
        subprocess.run([
            "shiv", "--site-packages", packages, "--entry-point", "manage:main",
            "--python", f"/usr/bin/env python{sys.version_info.major}.{sys.version_info.minor}",
            "--reproducible", "--output-file", output,
        ], check=True)


if __name__ == "__main__":
    build()
