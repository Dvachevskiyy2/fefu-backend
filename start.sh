#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if command -v uv >/dev/null; then
  run=(uv run --locked --)
else
  export PATH="$PWD/.venv/bin:$PWD/.venv/Scripts:$PATH"
  run=()
fi

# Без аргументов запускаем Django, runserver сам применяет миграции.
if [[ $# -eq 0 ]]; then
  exec "${run[@]}" python manage.py runserver
fi

# Перед запуском WSGI применяем миграции один раз, до создания рабочих процессов.
"${run[@]}" python manage.py migrate --noinput
exec "${run[@]}" "$@"
