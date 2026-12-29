import json
import os
import unittest

if not os.environ.get("DJANGO_SETTINGS_MODULE"):
    raise unittest.SkipTest("Тесты доступа запускаются через python manage.py test")

from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from .models import BookingRecord, ComputerRecord
from .urls import service_for


class AccessApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.admin = users.create_user(username="admin", is_superuser=True)
        cls.owner = users.create_user(username="player")
        cls.other = users.create_user(username="other")
        club = service_for(cls.admin)
        cls.pc = club.create_computer("PC-1", "Стандарт")
        cls.free = club.create_computer("PC-2", "Игровой")
        cls.booking = service_for(cls.owner).create_booking(cls.pc.id, "Иван", 2)
        cls.path = f"/bookings/{cls.booking.id}"

    def setUp(self):
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.other)
        self.client.defaults["HTTP_X_CSRFTOKEN"] = self.client.get("/auth/csrf").json()["csrfToken"]

    def state(self):
        return (
            list(ComputerRecord.objects.order_by("pk").values()),
            list(BookingRecord.objects.order_by("pk").values()),
        )

    def request(self, method, path, data=None, expected=200):
        body = b"" if data is None else json.dumps(data).encode()
        response = self.client.generic(method, path, body, content_type="application/json")
        self.assertEqual(response.status_code, expected, response.content)
        return response.json()

    def test_admin_can_rename_busy_gaming_computer_without_changing_type(self):
        data = {"computer_id": self.free.id, "customer_name": "Иван", "hours": 12}
        booking = self.request("POST", "/bookings", data, 201)
        path = f"/computers/{self.free.id}"
        patch = {"name": "PC-new", "type": "Игровой"}
        before = self.state()
        self.request("PATCH", path, patch, 403)
        self.assertEqual(self.state(), before)

        self.client.force_login(self.admin)
        computer = self.request("GET", path)
        self.assertEqual(computer["status"], "Занят")
        renamed = self.request("PATCH", path, patch)
        self.assertEqual(renamed, {**computer, "name": "PC-new"})
        self.assertEqual(self.request("GET", path), renamed)
        self.assertEqual(self.request("GET", f"/bookings/{booking['id']}"), booking)

        before = self.state()
        self.request("PATCH", path, {"name": "Wrong", "type": "Стандарт"}, 400)
        self.assertEqual(self.state(), before)

    def test_booking_keeps_customer_name_after_each_update(self):
        data = {"computer_id": self.free.id, "customer_name": "Иван", "hours": 2}
        booking = self.request("POST", "/bookings", data, 201)
        path = f"/bookings/{booking['id']}"
        self.assertEqual(booking["customer_name"], "Иван")
        self.assertEqual(self.request("GET", path), booking)

        renamed = self.request("PATCH", path, {"customer_name": "Иван Петров"})
        self.assertEqual(renamed, {**booking, "customer_name": "Иван Петров"})
        self.assertEqual(self.request("GET", path), renamed)

        extended = self.request("PATCH", path, {"hours": 4})
        self.assertEqual(extended, {**renamed, "hours": 4, "total_price": 800})
        self.assertEqual(self.request("GET", path), extended)
        self.assertEqual(BookingRecord.objects.get(pk=booking["id"]).customer_name, "Иван Петров")

    def test_user_can_manage_own_booking(self):
        self.assertEqual(self.request("GET", f"/computers/{self.free.id}")["status"], "Доступен")
        data = {"computer_id": self.free.id, "customer_name": "Иван", "hours": 1}
        booking = self.request("POST", "/bookings", data, 201)
        path = f"/bookings/{booking['id']}"
        self.assertEqual(booking["owner_id"], self.other.pk)
        self.assertEqual(self.request("GET", path), booking)
        self.assertEqual(self.request("PATCH", path, {"hours": 3})["total_price"], 600)
        target = service_for(self.admin).create_computer("PC-3", "Стандарт")
        moved = self.request("POST", path + "/move", {"computer_id": target.id})
        self.assertEqual((moved["computer_id"], moved["total_price"]), (target.id, 300))
        self.assertEqual(self.request("POST", path + "/complete")["status"], "Завершено")
        self.request("DELETE", path)
        self.assertEqual(self.request("GET", "/bookings"), [])
        self.assertEqual(ComputerRecord.objects.get(pk=target.id).status, "Доступен")
        self.assertEqual(BookingRecord.objects.get().pk, self.booking.id)

    def test_foreign_booking_looks_like_a_missing_booking(self):
        before = self.state()
        missing = self.request("GET", f"/bookings/{self.booking.id + 1}", expected=404)
        for method, suffix, data in (
            ("GET", "", None),
            ("PATCH", "", {"hours": 4}),
            ("DELETE", "", None),
            ("POST", "/move", {"computer_id": self.free.id}),
            ("POST", "/complete", None),
            ("POST", "/cancel", None),
        ):
            with self.subTest(method=method, suffix=suffix):
                result = self.request(method, self.path + suffix, data, 404)
                self.assertEqual(result, missing)
                self.assertEqual(self.state(), before)

    def test_filters_cannot_expose_another_users_bookings(self):
        own = service_for(self.other).create_booking(self.free.id, "Иван", 2)
        for query in ("", "?include=computer", f"?computer_id={self.free.id}&include=computer"):
            with self.subTest(query=query):
                items = self.request("GET", "/bookings" + query)
                self.assertEqual([item["id"] for item in items], [own.id])
        self.assertEqual(self.request("GET", f"/bookings?computer_id={self.pc.id}"), [])
        self.request("GET", f"/bookings?owner_id={self.owner.pk}", expected=400)

    def test_admin_operations_are_forbidden_even_for_staff(self):
        before = self.state()
        for staff in (False, True):
            self.other.is_staff = staff
            self.other.save(update_fields=["is_staff"])
            for method, path, data in (
                ("POST", "/computers", {"name": "PC", "type": "Игровой"}),
                ("PATCH", f"/computers/{self.free.id}", {"name": "PC"}),
                ("DELETE", f"/computers/{self.free.id}", None),
                ("POST", self.path + "/assign", {"user_id": self.other.pk}),
            ):
                with self.subTest(staff=staff, method=method, path=path):
                    error = self.request(method, path, data, 403)
                    self.assertEqual(error["error"], "Недостаточно прав")
                    self.assertEqual(self.state(), before)

    def test_owner_cannot_change_ownership_fields(self):
        before = self.state()
        data = {"computer_id": self.free.id, "customer_name": "Иван", "hours": 2}
        self.request("POST", "/bookings", {**data, "owner_id": self.owner.pk}, 400)
        self.client.force_login(self.owner)
        for changes in ({"owner_id": self.other.pk}, {"needs_assignment": True}):
            self.request("PATCH", self.path, changes, 400)
        self.assertEqual(self.state(), before)

    def test_admin_can_manage_another_users_booking_without_taking_ownership(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.request("GET", self.path)["owner_id"], self.owner.pk)
        self.request("PATCH", self.path, {"hours": 3})
        self.request("POST", self.path + "/assign", {"user_id": self.other.pk}, 400)
        self.request("POST", self.path + "/cancel")
        saved = BookingRecord.objects.get(pk=self.booking.id)
        self.assertEqual((saved.owner_id, saved.hours, saved.status), (self.owner.pk, 3, "Отменено"))
        self.assertEqual(ComputerRecord.objects.get(pk=self.pc.id).status, "Доступен")

    def test_assignment_requires_an_active_user_and_a_valid_id(self):
        inactive = get_user_model().objects.create_user(username="inactive", is_active=False)
        BookingRecord.objects.update(owner=inactive, needs_assignment=True)
        before = self.state()
        path = self.path + "/assign"
        self.request("POST", path, {"user_id": self.other.pk}, 403)
        self.client.force_login(self.admin)
        self.request("GET", path, expected=405)
        for value in (True, 0, -1, "1", 1.5, None):
            with self.subTest(value=value):
                self.request("POST", path, {"user_id": value}, 400)
        for user_id in (inactive.pk, inactive.pk + 1):
            self.request("POST", path, {"user_id": user_id}, 404)
        self.assertEqual(self.state(), before)
