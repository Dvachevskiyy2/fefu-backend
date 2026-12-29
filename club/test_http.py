import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPResponse
from pathlib import Path
from threading import Barrier

if not os.environ.get("DJANGO_SETTINGS_MODULE"):
    raise unittest.SkipTest("HTTP-тесты запускаются через python manage.py test")

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.servers.basehttp import ThreadedWSGIServer
from django.db import transaction
from django.test import Client, LiveServerTestCase, override_settings
from django.test.testcases import LiveServerThread

from .management.commands.runserver import TimeoutWSGIServer
from .models import BookingRecord, ComputerRecord
from .urls import service_for


class ClubServer(TimeoutWSGIServer, ThreadedWSGIServer):
    pass


class ClubServerThread(LiveServerThread):
    server_class = ClubServer


@override_settings(STATIC_URL="/static/", MEDIA_URL="/media/")
class CurlTests(LiveServerTestCase):
    host = "127.0.0.1"
    server_thread_class = ClubServerThread

    def test_requests_script(self):
        bash = shutil.which("bash")
        git = shutil.which("git")
        if os.name == "nt" and git:
            # В Windows используем Git Bash, чтобы не зависеть от WSL.
            git_bash = Path(git).parents[1] / "bin" / "bash.exe"
            if git_bash.exists():
                bash = str(git_bash)
        if not bash or not shutil.which("curl"):
            self.skipTest("Для requests.sh нужны Bash и curl")

        users = get_user_model().objects
        password = secrets.token_urlsafe(24)
        admin = users.create_superuser(username="admin", password=password)
        legacy = users.create_user(username="legacy", is_active=False)
        owner = users.create_user(username="owner")
        pc = ComputerRecord.objects.create(name="PC-old", type="Стандарт", status="Занят")
        booking = BookingRecord.objects.create(
            computer=pc, owner=legacy, needs_assignment=True, customer_name="Иван",
            hours=2, total_price=200, transfer_count=3,
            tariff_type="Стандарт", hourly_price=100, max_hours=6,
        )
        result = subprocess.run(
            [bash, "--noprofile", "--norc", "requests.sh"],
            cwd=Path(__file__).resolve().parent.parent,
            env={
                **os.environ,
                "PATH": str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"],
                "BASE_URL": self.live_server_url,
                "ADMIN_USERNAME": admin.username,
                "ADMIN_PASSWORD": password,
                "LEGACY_BOOKING_ID": str(booking.pk),
                "LEGACY_USER_ID": str(owner.pk),
            },
            capture_output=True, encoding="utf-8", errors="replace", timeout=180,
        )
        self.assertEqual(result.returncode, 0, result.stdout[-500:] + result.stderr[-500:])
        self.assertNotIn(password, result.stdout + result.stderr)
        self.assertFalse(Session.objects.exists())
        self.assertEqual(ComputerRecord.objects.get().pk, pc.pk)
        pc.refresh_from_db()
        self.assertEqual(pc.status, "Занят")
        saved = BookingRecord.objects.get()
        self.assertEqual((saved.pk, saved.owner_id, saved.needs_assignment), (booking.pk, owner.pk, False))
        self.assertEqual((saved.status, saved.transfer_count), ("Активно", 3))


@override_settings(STATIC_URL="/static/", MEDIA_URL="/media/")
class BookingHttpTests(LiveServerTestCase):
    host = "127.0.0.1"
    server_thread_class = ClubServerThread

    def setUp(self):
        admin = get_user_model().objects.create_user(username="admin", is_superuser=True)
        self.service = service_for(admin)
        self.headers = self.headers_for(admin)

    def headers_for(self, user):
        client = Client()
        client.force_login(user)
        token = client.get("/auth/csrf").json()["csrfToken"]
        cookies = "; ".join(f"{key}={value.value}" for key, value in client.cookies.items())
        return {"Cookie": cookies, "X-CSRFToken": token}

    def request(self, method, path, data=None, headers=None, timeout=6):
        client = HTTPConnection(self.host, self.server_thread.port, timeout=timeout)
        body = json.dumps(data) if data is not None else None
        headers = self.headers.copy() if headers is None else headers.copy()
        if body:
            headers["Content-Type"] = "application/json"
        try:
            client.request(method, path, body=body, headers=headers)
            response = client.getresponse()
            return response.status, json.load(response)
        finally:
            client.close()

    def parallel_posts(self, first, second):
        start = Barrier(2, timeout=5)

        def send(request):
            start.wait()
            return self.request("POST", *request)

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(send, [first, second]))

    def test_incomplete_body_times_out_without_blocking_other_requests(self):
        address = (self.host, self.server_thread.port)
        with socket.create_connection(address, timeout=settings.REQUEST_TIMEOUT + 2) as conn:
            headers = "".join(f"{key}: {value}\r\n" for key, value in self.headers.items())
            conn.sendall(
                b"POST /computers HTTP/1.1\r\nHost: localhost\r\n"
                + headers.encode("ascii")
                + b"Content-Type: application/json\r\nContent-Length: 20\r\n\r\n{"
            )
            self.assertEqual(self.request("GET", "/computers", timeout=1), (200, []))
            with HTTPResponse(conn) as response:
                response.begin()
                self.assertEqual(response.status, 408)
                self.assertIn("error", json.load(response))
        self.assertEqual(self.request("GET", "/computers"), (200, []))

    def test_only_one_user_can_book_a_computer(self):
        pc = self.service.create_computer("PC", "Стандарт")
        first = get_user_model().objects.create_user(username="first")
        second = get_user_model().objects.create_user(username="second")
        sessions = [self.headers_for(first), self.headers_for(second)]
        data = {"computer_id": pc.id, "customer_name": "Иван", "hours": 1}
        results = self.parallel_posts(
            ("/bookings", data, sessions[0]),
            ("/bookings", data, sessions[1]),
        )
        self.assertEqual(sorted(status for status, _ in results), [201, 400])
        saved = BookingRecord.objects.get()
        for user, headers, (status, item) in zip((first, second), sessions, results):
            if status == 201:
                self.assertEqual(saved.owner_id, user.pk)
                self.assertEqual(item["owner_id"], user.pk)
                self.assertEqual(self.request("GET", "/bookings"), (200, [item]))
            expected = [item] if status == 201 else []
            self.assertEqual(self.request("GET", "/bookings", headers=headers), (200, expected))
        self.assertEqual(self.service.get_computer(pc.id).status, "Занят")

    def test_two_admins_cannot_assign_the_same_booking_twice(self):
        users = get_user_model().objects
        other_admin = users.create_user(username="admin2", is_superuser=True)
        legacy = users.create_user(username="legacy", is_active=False)
        first = users.create_user(username="first")
        second = users.create_user(username="second")
        pc = self.service.create_computer("PC", "Стандарт")
        booking = BookingRecord.objects.create(
            computer_id=pc.id, owner=legacy, needs_assignment=True, customer_name="Иван",
            hours=2, total_price=200, status="Завершено", transfer_count=3,
            tariff_type="Стандарт", hourly_price=100, max_hours=6,
        )
        path = f"/bookings/{booking.pk}/assign"
        results = self.parallel_posts(
            (path, {"user_id": first.pk}, self.headers),
            (path, {"user_id": second.pk}, self.headers_for(other_admin)),
        )
        self.assertEqual(sorted(code for code, _ in results), [200, 400])
        booking.refresh_from_db()
        self.assertFalse(booking.needs_assignment)
        self.assertEqual((booking.status, booking.transfer_count), ("Завершено", 3))
        for user, (code, item) in zip((first, second), results):
            if code == 200:
                self.assertEqual(booking.owner_id, user.pk)
                self.assertEqual(item["owner_id"], user.pk)
            self.assertEqual(len(service_for(user).filter_bookings()), int(code == 200))

    def test_two_transfers_to_one_computer(self):
        a = self.service.create_computer("A", "Стандарт")
        b = self.service.create_computer("B", "Стандарт")
        target = self.service.create_computer("C", "Игровой")
        first = self.service.create_booking(a.id, "Иван", 2)
        second = self.service.create_booking(b.id, "Пётр", 2)
        results = self.parallel_posts(
            (f"/bookings/{first.id}/move", {"computer_id": target.id}),
            (f"/bookings/{second.id}/move", {"computer_id": target.id}),
        )
        self.assertEqual(sorted(code for code, _ in results), [200, 400])
        for booking, (code, _) in zip((first, second), results):
            saved = self.service.get_booking(booking.id)
            source = self.service.get_computer(booking.computer_id)
            if code == 200:
                self.assertEqual((saved.computer_id, saved.transfer_count, saved.total_price), (target.id, 1, 400))
                self.assertEqual(source.status, "Доступен")
            else:
                self.assertEqual(saved, booking)
                self.assertEqual(source.status, "Занят")
        self.assertEqual(self.service.get_computer(target.id).status, "Занят")

    def test_move_and_cancel_leave_both_computers_free(self):
        source = self.service.create_computer("A", "Стандарт")
        target = self.service.create_computer("B", "Игровой")
        booking = self.service.create_booking(source.id, "Иван", 2)
        path = f"/bookings/{booking.id}"
        move, cancel = self.parallel_posts(
            (path + "/move", {"computer_id": target.id}), (path + "/cancel", None)
        )
        self.assertEqual(cancel[0], 200)
        self.assertIn(move[0], (200, 400))
        saved = self.service.get_booking(booking.id)
        self.assertEqual(saved.status, "Отменено")
        self.assertEqual(saved.transfer_count, int(move[0] == 200))
        self.assertEqual(saved.computer_id, target.id if move[0] == 200 else source.id)
        self.assertEqual(self.service.filter_computers(status="Занят"), [])

    def test_reading_in_transaction_does_not_block_updates(self):
        pc = self.service.create_computer("PC", "Стандарт")
        booking = self.service.create_booking(pc.id, "Иван", 1)
        with transaction.atomic():
            self.assertEqual(self.service.get_computer(pc.id).name, "PC")
            self.assertEqual(self.service.get_booking(booking.id), booking)
            code, _ = self.request("PATCH", f"/computers/{pc.id}", {"name": "PC-new"})
            self.assertEqual(code, 200)
            code, _ = self.request("PATCH", f"/bookings/{booking.id}", {"hours": 2})
            self.assertEqual(code, 200)
        self.assertEqual(self.service.get_computer(pc.id).name, "PC-new")
        self.assertEqual(self.service.get_booking(booking.id).total_price, 200)

    def test_lock_timeout_does_not_create_a_booking_after_release(self):
        pc = self.service.create_computer("PC", "Стандарт")
        data = {"computer_id": pc.id, "customer_name": "Иван", "hours": 1}
        with transaction.atomic():
            self.service.get_computer(pc.id, for_update=True)
            code, result = self.request("POST", "/bookings", data)
            self.assertEqual(code, 503)
            self.assertIn("error", result)

        self.assertFalse(BookingRecord.objects.exists())
        self.assertEqual(self.service.get_computer(pc.id).status, "Доступен")
        self.assertEqual(self.request("POST", "/bookings", data)[0], 201)
