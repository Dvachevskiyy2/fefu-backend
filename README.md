# Компьютерный клуб

API на Django. Данные хранятся в памяти и сбрасываются при перезапуске.

Запуск:

```bash
uv run --locked python manage.py runserver
```

Юнит-тесты:

```bash
uv run --locked python -m unittest test_service -v
```

HTTP-тесты запускают сервер на свободном порту:

```bash
uv run --locked python -m unittest test_api -v
```

Для проверки API запустите сервер и в отдельном терминале выполните `bash requests.sh`.
Скрипт берёт ID из ответов сервера и удаляет свои тестовые записи. Его можно запускать повторно.

Для отмены и завершения бронирования отправляйте POST без тела запроса.
