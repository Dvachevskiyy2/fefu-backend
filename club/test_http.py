import json
import os
import socket
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPResponse
from threading import Barrier

if not os.environ.get("DJANGO_SETTINGS_MODULE"):
    raise unittest.SkipTest("HTTP-тесты запускаются через python manage.py test")

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.servers.basehttp import ThreadedWSGIServer
from django.db import transaction
from django.test import LiveServerTestCase, override_settings
from django.test.testcases import LiveServerThread

from .management.commands.runserver import TimeoutWSGIServer
from .models import BookingRecord, ComputerRecord
from .urls import service_for


class ClubServer(TimeoutWSGIServer, ThreadedWSGIServer):
    pass


class ClubServerThread(LiveServerThread):
    server_class = ClubServer


@override_settings(STATIC_URL="/static/", MEDIA_URL="/media/")
class BookingHttpTests(LiveServerTestCase):
    host = "127.0.0.1"
    server_thread_class = ClubServerThread

    def setUp(self):
        admin = get_user_model().objects.create_user(username="admin", is_superuser=True)
        self.client.force_login(admin)
        self.service = service_for(admin)
        token = self.client.get("/auth/csrf").json()["csrfToken"]
        cookies = "; ".join(f"{key}={value.value}" for key, value in self.client.cookies.items())
        self.headers = {"Cookie": cookies, "X-CSRFToken": token}

    def request(self, method, path, data=None, timeout=6):
        client = HTTPConnection(self.host, self.server_thread.port, timeout=timeout)
        body = json.dumps(data) if data is not None else None
        headers = self.headers.copy()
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

    def test_only_one_request_can_book_a_computer(self):
        pc = self.service.create_computer("PC", "Стандарт")
        results = self.parallel_posts(
            ("/bookings", {"computer_id": pc.id, "customer_name": "Иван", "hours": 1}),
            ("/bookings", {"computer_id": pc.id, "customer_name": "Пётр", "hours": 2}),
        )
        self.assertEqual(sorted(status for status, _ in results), [201, 400])
        accepted = [item for status, item in results if status == 201]
        self.assertEqual(self.request("GET", "/bookings"), (200, accepted))
        self.assertEqual(self.service.get_computer(pc.id).status, "Занят")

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

    def test_lock_timeout_does_not_create_a_booking_after_release(self):
        pc = self.service.create_computer("PC", "Стандарт")
        data = {"computer_id": pc.id, "customer_name": "Иван", "hours": 1}
        with transaction.atomic():
            ComputerRecord.objects.select_for_update().get(pk=pc.id)
            code, result = self.request("POST", "/bookings", data)
            self.assertEqual(code, 503)
            self.assertIn("error", result)

        self.assertFalse(BookingRecord.objects.exists())
        self.assertEqual(self.service.get_computer(pc.id).status, "Доступен")
        self.assertEqual(self.request("POST", "/bookings", data)[0], 201)
