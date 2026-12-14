import json
import os
import socket
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection, HTTPResponse
from socketserver import ThreadingMixIn
from threading import Barrier, Thread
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
        body = json.dumps(data) if data is not None else None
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

    def test_only_public_fields_are_serialized(self):
        pc = self.service.create_computer("PC", "Стандарт")
        booking = self.service.create_booking(pc.id, "Иван", 2)
        pc.internal_note = "private"
        booking.internal_note = "private"
        expected_pc = {
            "id": pc.id, "name": "PC", "type": "Стандарт", "status": "Занят",
            "hourly_price": 100, "max_hours": 6,
        }
        expected_booking = {
            "id": booking.id, "computer_id": pc.id, "customer_name": "Иван",
            "hours": 2, "total_price": 200, "status": "Активно",
        }
        for path, expected in (("/computers", expected_pc), ("/bookings", expected_booking)):
            self.assertEqual(self.request("GET", path), (200, [expected]))
            self.assertEqual(self.request("GET", f"{path}/{expected['id']}"), (200, expected))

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
