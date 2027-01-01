# Компьютерный клуб

[![CI](https://github.com/Dvachevskiyy2/fefu-backend/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Dvachevskiyy2/fefu-backend/actions/workflows/ci.yml?query=branch%3Amain)

API для бронирования компьютеров на Django и PostgreSQL 18.

## Запуск готового приложения

Для сборки из GitHub Actions нужны Linux x86-64, Python 3.13 и PostgreSQL 18.
В Windows можно использовать Ubuntu в WSL. Зависимости Python уже входят в архив.

1. Откройте [успешный запуск CI в main](https://github.com/Dvachevskiyy2/fefu-backend/actions/workflows/ci.yml?query=branch%3Amain+is%3Asuccess).
2. Скачайте артефакт `club-linux-x86_64-py313` и распакуйте ZIP.
3. Запустите PostgreSQL. Если установлен Docker Compose, из каталога репозитория выполните

   ```bash
   docker compose up -d --wait db
   ```

4. В каталоге с распакованным файлом выполните

   ```bash
   python3.13 club.pyz runserver --noreload
   ```

Сервер применит миграции и запустится на `http://127.0.0.1:8000`.
Проверить запуск можно командой `curl http://127.0.0.1:8000/auth/csrf`.
Для создания администратора в другом терминале выполните `python3.13 club.pyz createsuperuser`.

По умолчанию используется база `club` на `127.0.0.1:5432`, пользователь `club`
и пароль `club-dev` из локального `compose.yaml`. Для своей базы задайте
`POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER` и `POSTGRES_PASSWORD`.
Пользователю базы нужны права на создание таблиц. Чтобы сохранить сессии между
обновлениями приложения, задайте постоянный `DJANGO_SECRET_KEY`.

## Проверки и сборка из исходников

Нужны uv, Docker, Bash и curl. Команды выполняются из корня проекта.

```bash
uv sync --locked --group ci --python 3.13.18
source .venv/bin/activate
python -m compileall -q -f club ci *.py
python -m xmlrunner -v -o reports/unit test_service
python -m ci.integration
python ci/build.py
```

Для интеграционных тестов Testcontainers запускает отдельный PostgreSQL 18.
В тестах API выполняется и `requests.sh`. Результат сборки находится в `dist/club.pyz`.

CI запускается при создании и обновлении PR в `main` и при каждом push в `main`.
В сводке запуска видны результаты тестов. XML и логи доступны в артефакте
`test-reports`, в том числе при падении тестов.
