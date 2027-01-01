import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

if not os.environ.get("DJANGO_SETTINGS_MODULE"):
    raise unittest.SkipTest("Тесты авторизации запускаются через python manage.py test")

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import DatabaseError, InterfaceError, OperationalError, connection, connections
from django.test import Client, TestCase, TransactionTestCase

from .models import ComputerRecord

User = get_user_model()


def post(client, path, data=None):
    token = client.get("/auth/csrf").json()["csrfToken"]
    return client.post(
        path, data if data is not None else b"", content_type="application/json", HTTP_X_CSRFTOKEN=token
    )


class AuthTests(TestCase):
    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.data = {"username": "player", "password": "Keyboard!418"}

    def test_registration_login_and_logout(self):
        result = post(self.client, "/auth/register", self.data)
        self.assertEqual(result.status_code, 201)
        user = User.objects.get(username="player")
        expected = {"id": user.pk, "username": "player", "role": "user"}
        self.assertEqual(result.json(), expected)
        self.assertFalse(user.is_staff or user.is_superuser)
        self.assertNotEqual(user.password, self.data["password"])
        self.assertTrue(user.check_password(self.data["password"]))
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        login = post(self.client, "/auth/login", self.data)
        self.assertEqual(login.json(), expected)
        self.assertEqual(bool(login.cookies["sessionid"]["secure"]), settings.SESSION_COOKIE_SECURE)
        self.assertEqual(bool(login.cookies["csrftoken"]["secure"]), settings.CSRF_COOKIE_SECURE)
        self.assertEqual(self.client.get("/auth/me").json(), expected)
        self.assertEqual(self.client.get("/computers").status_code, 200)

        old_session = Client()
        old_session.cookies.update(self.client.cookies.copy())
        self.assertEqual(post(self.client, "/auth/logout").status_code, 200)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        self.assertEqual(old_session.get("/computers").status_code, 401)

    def test_guest_cannot_access_resources(self):
        for path in ("/computers", "/computers/1", "/bookings", "/bookings/1", "/auth/me"):
            with self.subTest(path=path):
                result = self.client.get(path)
                self.assertEqual(result.status_code, 401)
                self.assertIn("error", result.json())
        for path in (
            "/computers", "/bookings", "/bookings/1/move", "/bookings/1/complete",
            "/bookings/1/cancel", "/bookings/1/assign", "/auth/logout",
        ):
            self.assertEqual(self.client.post(path).status_code, 401)
        for path in ("/computers/1", "/bookings/1"):
            self.assertEqual(self.client.patch(path).status_code, 401)
            self.assertEqual(self.client.delete(path).status_code, 401)
        self.assertFalse(ComputerRecord.objects.exists())

    def test_duplicate_login_and_invalid_password(self):
        self.assertEqual(post(self.client, "/auth/register", self.data).status_code, 201)
        other = {**self.data, "password": "Another!965"}
        self.assertEqual(post(self.client, "/auth/register", other).status_code, 409)
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(post(self.client, "/auth/login", other).status_code, 401)
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        self.assertEqual(post(self.client, "/auth/login", self.data).status_code, 200)

    def test_invalid_registration_and_role_fields(self):
        for changes in (
            {"username": ""}, {"username": "bad name"}, {"username": "a" * 151},
            {"username": ["test"]}, {"password": None}, {"password": "123"},
            {"password": "  "}, {"password": "bad\x00password"}, {"password": "\ud800"},
            {"role": "admin"}, {"is_superuser": True}, {"is_staff": True},
        ):
            with self.subTest(fields=list(changes)):
                response = post(self.client, "/auth/register", {**self.data, **changes})
                self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.exists())

    def test_invalid_auth_requests_do_not_change_accounts_or_sessions(self):
        duplicate = b'{"username":"one","username":"two","password":"Keyboard!418"}'
        self.assertEqual(post(self.client, "/auth/register", duplicate).status_code, 400)
        self.assertEqual(post(self.client, "/auth/register?role=admin", self.data).status_code, 400)
        self.assertFalse(User.objects.exists())

        user = User.objects.create_user(**self.data)
        self.assertEqual(post(self.client, "/auth/login?wrong=1", self.data).status_code, 400)
        self.assertFalse(Session.objects.exists())
        self.assertEqual(post(self.client, "/auth/login", self.data).status_code, 200)
        for path in ("/auth/me?wrong=1", "/auth/csrf?wrong=1"):
            self.assertEqual(self.client.get(path).status_code, 400)
        self.assertEqual(post(self.client, "/auth/logout?wrong=1").status_code, 400)
        self.assertEqual(self.client.get("/auth/me").json()["id"], user.pk)

    def test_csrf_required_for_registration_and_after_login(self):
        result = self.client.post("/auth/register", self.data, content_type="application/json")
        self.assertEqual(result.status_code, 403)
        self.assertIn("error", result.json())
        self.assertFalse(User.objects.exists())
        post(self.client, "/auth/register", self.data)
        old_token = self.client.get("/auth/csrf").json()["csrfToken"]
        self.assertEqual(post(self.client, "/auth/login", self.data).status_code, 200)
        result = self.client.post("/auth/logout", HTTP_X_CSRFTOKEN=old_token)
        self.assertEqual(result.status_code, 403)
        self.assertEqual(self.client.get("/auth/me").status_code, 200)

    def test_admin_login_and_disabled_account(self):
        admin = User.objects.create_superuser(**self.data)
        result = post(self.client, "/auth/login", self.data)
        self.assertEqual(result.json()["role"], "admin")
        admin.is_active = False
        admin.save(update_fields=["is_active"])
        self.assertEqual(self.client.get("/auth/me").status_code, 401)
        self.assertEqual(post(self.client, "/auth/login", self.data).status_code, 401)


class DatabaseErrorTests(TransactionTestCase):
    def setUp(self):
        self.data = {"username": "player", "password": "Keyboard!418"}
        self.user = User.objects.create_user(**self.data)

    def fail_query(self, fragment, error):
        def execute_query(execute, sql, params, many, context):
            if fragment in sql:
                raise error("Ошибка тестовой базы")
            return execute(sql, params, many, context)

        return connection.execute_wrapper(execute_query)

    def assert_unavailable(self, response):
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "База данных временно недоступна"})
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["X-Frame-Options"], "DENY")

    def test_failed_reads_return_json_and_preserve_session(self):
        self.client.force_login(self.user)
        for table in ("django_session", "auth_user", "bookings"):
            for error in (OperationalError, InterfaceError):
                with self.subTest(table=table, error=error):
                    with self.fail_query(f'FROM "{table}"', error):
                        self.assert_unavailable(self.client.get("/bookings"))
                    self.assertEqual(self.client.get("/auth/me").json()["id"], self.user.pk)

    def test_login_rolls_back_session_and_last_login_on_database_error(self):
        for query in (
            'FROM "auth_user"', 'INSERT INTO "django_session"',
            'UPDATE "auth_user"', 'UPDATE "django_session"',
        ):
            with self.subTest(query=query):
                with self.fail_query(query, OperationalError):
                    self.assert_unavailable(post(self.client, "/auth/login", self.data))
                self.user.refresh_from_db()
                self.assertIsNone(self.user.last_login)
                self.assertFalse(Session.objects.exists())
                self.assertEqual(self.client.get("/auth/me").status_code, 401)
        self.assertEqual(post(self.client, "/auth/login", self.data).status_code, 200)
        self.user.refresh_from_db()
        self.assertIsNotNone(self.user.last_login)
        self.assertEqual(Session.objects.count(), 1)

    def test_interrupted_session_is_not_a_connection_failure(self):
        # Django выбрасывает DatabaseError, если сессия уже удалена при обновлении.
        with self.fail_query('UPDATE "django_session"', DatabaseError):
            result = post(self.client, "/auth/login", self.data)
        self.assertEqual(result.status_code, 400)
        self.assertIn("error", result.json())
        self.assertFalse(Session.objects.exists())

    def test_unexpected_error_returns_json_without_internal_details(self):
        self.client.force_login(self.user)
        self.client.raise_request_exception = False
        with self.fail_query('FROM "bookings"', RuntimeError):
            result = self.client.get("/bookings")
        self.assertEqual(result.status_code, 500)
        self.assertEqual(result.json(), {"error": "Внутренняя ошибка сервера"})
        self.assertEqual(self.client.get("/bookings").status_code, 200)


class RegistrationRaceTests(TransactionTestCase):
    def test_same_username_can_only_be_registered_once(self):
        start = Barrier(2, timeout=5)

        def register(number):
            try:
                client = Client(enforce_csrf_checks=True)
                data = {"username": "same", "password": f"Different!48{number}"}
                start.wait()
                return post(client, "/auth/register", data).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(register, [1, 2]))
        self.assertEqual(sorted(statuses), [201, 409])
        self.assertEqual(User.objects.filter(username="same").count(), 1)
