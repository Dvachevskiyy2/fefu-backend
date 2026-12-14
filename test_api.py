import json
import os
import socket
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPResponse
from socketserver import ThreadingMixIn
from threading import Barrier, Event, Thread
from urllib.parse import urlencode
from unittest.mock import patch

from models import Booking, Computer
from repository import InMemoryRepository
from service import GameClubService


class GameClubApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "club.settings")
        from django.core.wsgi import get_wsgi_application
        from django.core.servers.basehttp import WSGIRequestHandler

        application = get_wsgi_application()
        from club.management.commands.runserver import TimeoutWSGIServer

        class TestServer(ThreadingMixIn, TimeoutWSGIServer):
            daemon_threads = True

        cls.server = TestServer(("127.0.0.1", 0), WSGIRequestHandler)
        cls.addClassCleanup(cls.server.server_close)
        cls.server.set_app(application)
        thread = Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        self.service = GameClubService(InMemoryRepository(Computer), InMemoryRepository(Booking))
        api = patch("club.urls.api.service", self.service)
        api.start()
        self.addCleanup(api.stop)

    def request(self, method, path, data=None, content_type="application/json", timeout=5):
        connection = HTTPConnection(*self.server.server_address, timeout=timeout)
        body = data if data is None or isinstance(data, bytes) else json.dumps(data)
        headers = {"Content-Type": content_type} if body and content_type else {}
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            return response.status, json.load(response)
        finally:
            connection.close()

    def test_invalid_id_cannot_delete_or_change_resource(self):
        for index in range(10):
            computer = self.service.create_computer(f"PC-{index + 1}", "Стандарт")
            booking = self.service.create_booking(computer.id, "Иван", 1)
            if index < 9:
                self.service.complete_booking(booking.id)

        for method, path in (
            ("DELETE", "/computers/1_0"),
            ("DELETE", "/bookings/1_0"),
            ("POST", "/bookings/1_0/cancel"),
            ("GET", "/computers/+10"),
            ("GET", "/bookings?computer_id=1_0"),
            ("GET", "/bookings?computer_id=%2010"),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.request(method, path)[0], 400)

        self.assertEqual(self.request("GET", "/bookings/10")[1]["status"], "Активно")
        self.service.delete_booking(10)
        self.assertEqual(self.request("DELETE", "/computers/1_0")[0], 400)
        self.assertEqual(self.request("GET", "/computers/10")[1]["name"], "PC-10")

    def test_content_type_for_create_and_update(self):
        data = {"name": "PC", "type": "Игровой"}
        for content_type in ("text/plain", "application/jsonp", None):
            with self.subTest(content_type=content_type):
                self.assertEqual(self.request("POST", "/computers", data, content_type)[0], 415)
        self.assertEqual(self.request("GET", "/computers"), (200, []))

        status, pc = self.request("POST", "/computers", data, "application/json; charset=utf-8")
        self.assertEqual(status, 201)
        path = f"/computers/{pc['id']}"
        self.assertEqual(self.request("PATCH", path, {"name": "Other"}, "text/plain")[0], 415)
        self.assertEqual(self.request("GET", path), (200, pc))

    def test_booking_price_and_state_after_valid_and_invalid_patch(self):
        status, pc = self.request("POST", "/computers", {"name": "PC", "type": "Стандарт"})
        self.assertEqual(status, 201)
        computer_path = f"/computers/{pc['id']}"
        data = {"computer_id": pc["id"], "customer_name": "Иван", "hours": 3}
        status, booking = self.request("POST", "/bookings", data)
        self.assertEqual(status, 201)
        self.assertEqual(booking["total_price"], 300)

        path = f"/bookings/{booking['id']}"
        status, updated = self.request("PATCH", path, {"hours": 6})
        self.assertEqual(status, 200)
        self.assertEqual(updated["total_price"], 600)
        invalid = {"customer_name": "Пётр", "hours": 7}
        self.assertEqual(self.request("PATCH", path, invalid)[0], 400)
        self.assertEqual(self.request("GET", path), (200, updated))
        self.assertEqual(self.request("GET", computer_path)[1]["status"], "Занят")

        self.assertEqual(self.request("POST", path + "/complete")[0], 200)
        self.assertEqual(self.request("GET", computer_path), (200, pc))

    def test_only_public_fields_are_serialized(self):
        @dataclass(frozen=True)
        class InternalComputer(Computer):
            internal_note: str = "private"

        @dataclass(frozen=True)
        class InternalBooking(Booking):
            internal_note: str = "private"

        service = GameClubService(InMemoryRepository(InternalComputer), InMemoryRepository(InternalBooking))
        pc = service.create_computer("PC", "Стандарт")
        booking = service.create_booking(pc.id, "Иван", 2)
        expected_pc = {
            "id": pc.id, "name": "PC", "type": "Стандарт", "status": "Занят",
            "hourly_price": 100, "max_hours": 6,
        }
        expected_booking = {
            "id": booking.id, "computer_id": pc.id, "customer_name": "Иван",
            "hours": 2, "total_price": 200, "status": "Активно",
        }
        with patch("club.urls.api.service", service):
            for path, expected in (("/computers", expected_pc), ("/bookings", expected_booking)):
                self.assertEqual(self.request("GET", path), (200, [expected]))
                self.assertEqual(self.request("GET", f"{path}/{expected['id']}"), (200, expected))

    def test_booking_actions_reject_bodies_without_changing_state(self):
        pc = self.service.create_computer("PC", "Стандарт")
        for action in ("cancel", "complete"):
            booking = self.service.create_booking(pc.id, "Иван", 2)
            path = f"/bookings/{booking.id}/{action}"
            for data, media_type, expected in (
                (b"{", "application/json", 400),
                ({}, "application/json", 400),
                (b"text", "text/plain", 415),
                (b"text", None, 415),
            ):
                with self.subTest(action=action, data=data, media_type=media_type):
                    status, result = self.request("POST", path, data, media_type)
                    self.assertEqual(status, expected)
                    self.assertIn("error", result)
                    self.assertEqual(self.service.get_booking(booking.id), booking)
                    self.assertEqual(self.service.get_computer(pc.id).status, "Занят")
            self.assertEqual(self.request("POST", path)[0], 200)
            self.assertEqual(self.service.get_computer(pc.id).status, "Доступен")

    def test_cancellation_between_filter_and_serialization(self):
        from club.views import serialize_resource

        pc = self.service.create_computer("PC", "Стандарт")
        booking = self.service.create_booking(pc.id, "Иван", 2)
        path = "/bookings?" + urlencode({"status": "Активно"})
        started, resume = Event(), Event()

        def delayed_serialization(resource):
            started.set()
            if not resume.wait(3):
                raise TimeoutError("Не дождались отмены бронирования")
            return serialize_resource(resource)

        with patch("club.views.serialize_resource", delayed_serialization), ThreadPoolExecutor(1) as pool:
            response = pool.submit(self.request, "GET", path)
            try:
                self.assertTrue(started.wait(3))
                self.service.cancel_booking(booking.id)
            finally:
                resume.set()
            status, records = response.result(timeout=5)

        self.assertEqual(status, 200)
        self.assertEqual([(b["id"], b["status"]) for b in records], [(booking.id, "Активно")])
        self.assertEqual(self.request("GET", path), (200, []))

    def test_incomplete_json_times_out_without_blocking_other_requests(self):
        from django.conf import settings

        with socket.create_connection(self.server.server_address, timeout=settings.REQUEST_TIMEOUT + 2) as conn:
            conn.sendall(
                b"POST /computers HTTP/1.1\r\nHost: localhost\r\n"
                b"Content-Type: application/json\r\nContent-Length: 20\r\n\r\n{"
            )
            self.assertEqual(self.request("GET", "/computers", timeout=1), (200, []))
            with HTTPResponse(conn) as response:
                response.begin()
                self.assertEqual(response.status, 408)
                self.assertIn("error", json.load(response))
        self.assertEqual(self.request("GET", "/computers"), (200, []))

    def test_concurrent_http_bookings(self):
        pc = self.service.create_computer("PC", "Стандарт")
        start = Barrier(2, timeout=3)

        def book(name):
            start.wait()
            data = {"computer_id": pc.id, "customer_name": name, "hours": 1}
            return self.request("POST", "/bookings", data)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(book, ["Иван", "Пётр"]))

        self.assertEqual(sorted(status for status, _ in results), [201, 400])
        accepted = [item for status, item in results if status == 201]
        self.assertEqual(self.request("GET", "/bookings"), (200, accepted))
        self.assertEqual(self.request("GET", f"/computers/{pc.id}")[1]["status"], "Занят")
