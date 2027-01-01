import json
import os
import unittest
from unittest.mock import patch

if not os.environ.get("DJANGO_SETTINGS_MODULE"):
    raise unittest.SkipTest("Тесты с PostgreSQL запускаются через python manage.py test")

from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import IntegrityError, OperationalError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase

from models import Actor, ValidationError
from service import GameClubService

from .management.commands.migrate import MIGRATION_LOCK, MigrateCommand
from .models import BookingRecord, ComputerRecord
from .storage import BookingRepository, ComputerRepository


class MigrationLockTests(TransactionTestCase):
    def test_migrate_waits_and_releases_lock_after_error(self):
        other = connection.copy()
        self.addCleanup(other.close)
        with other.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_lock(%s)", [MIGRATION_LOCK])

            def finish_first_migration(_):
                cursor.execute("SELECT pg_advisory_unlock(%s)", [MIGRATION_LOCK])

            with patch("club.management.commands.migrate.sleep", side_effect=finish_first_migration) as wait:
                with patch.object(MigrateCommand, "handle", side_effect=CommandError("test")):
                    with self.assertRaisesMessage(CommandError, "test"):
                        call_command("migrate", interactive=False)
                wait.assert_called_once()

            cursor.execute("SELECT pg_try_advisory_lock(%s)", [MIGRATION_LOCK])
            self.assertTrue(cursor.fetchone()[0])


class ApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_user(username="admin", is_superuser=True)
        cls.free = ComputerRecord.objects.create(id=10, name="PC-10", type="Игровой")
        cls.busy = ComputerRecord.objects.create(id=11, name="PC-11", type="Стандарт", status="Занят")
        cls.booking = BookingRecord.objects.create(
            id=10, computer=cls.busy, owner=cls.admin, customer_name="Иван", hours=2, total_price=200,
            tariff_type="Стандарт", hourly_price=100, max_hours=6,
        )

    def setUp(self):
        self.client.force_login(self.admin)

    def state(self):
        return (
            list(ComputerRecord.objects.order_by("pk").values()),
            list(BookingRecord.objects.order_by("pk").values()),
        )

    def test_bad_ids_never_match_record_ten(self):
        before = self.state()
        for item_id in ("1_0", "+10", "%2010", "10.0", "0", "-1", "１０"):
            with self.subTest(item_id=item_id):
                path = f"/bookings/{item_id}"
                self.assertEqual(self.client.delete(f"/computers/{item_id}").status_code, 400)
                self.assertEqual(self.client.delete(path).status_code, 400)
                self.assertEqual(self.client.post(path + "/cancel", data=b"", content_type="").status_code, 400)
                response = self.client.post(path + "/move", {"computer_id": 10}, content_type="application/json")
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.client.get(f"/bookings?computer_id={item_id}").status_code, 400)
                self.assertEqual(self.state(), before)

    def test_json_content_type_required_on_all_writes_with_fields(self):
        before = self.state()
        for method, path, data in (
            ("POST", "/computers", {"name": "PC", "type": "Стандарт"}),
            ("PATCH", "/computers/10", {"name": "changed"}),
            ("POST", "/bookings", {"computer_id": 10, "customer_name": "Пётр", "hours": 1}),
            ("PATCH", "/bookings/10", {"hours": 3}),
            ("POST", "/bookings/10/move", {"computer_id": 10}),
            ("POST", "/bookings/10/assign", {"user_id": self.admin.pk}),
        ):
            body = json.dumps(data).encode()
            for content_type in ("text/plain", "application/jsonp", ""):
                with self.subTest(path=path, content_type=content_type):
                    response = self.client.generic(method, path, body, content_type=content_type)
                    self.assertEqual(response.status_code, 415)
                    self.assertEqual(self.state(), before)

        response = self.client.patch(
            "/computers/10", b'{"name":"new"}', content_type="application/json; charset=utf-8"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "new")

    def test_requests_that_require_an_empty_body(self):
        before = self.state()
        for method, path in (
            ("GET", "/auth/csrf"),
            ("GET", "/auth/me"),
            ("GET", "/computers"),
            ("GET", "/computers/10"),
            ("GET", "/bookings?include=computer"),
            ("GET", "/bookings/10"),
            ("DELETE", "/computers/10"),
            ("DELETE", "/bookings/10"),
            ("POST", "/bookings/10/cancel"),
            ("POST", "/bookings/10/complete"),
        ):
            for body, media, code in (
                (b"{", "application/json", 400),
                (b"{}", "application/json", 400),
                (b"text", "text/plain", 415),
            ):
                with self.subTest(path=path, body=body):
                    response = self.client.generic(method, path, body, content_type=media)
                    self.assertEqual(response.status_code, code)
                    self.assertIn("error", response.json())
                    self.assertEqual(self.state(), before)

    def test_unsupported_query_parameters_leave_resources_unchanged(self):
        before = self.state()
        for method, path, body in (
            ("GET", "/computers/10?type=unknown", b""),
            ("GET", "/bookings/10?include=computer", b""),
            ("GET", "/bookings?include=computer&include=computer", b""),
            ("POST", "/bookings?owner_id=1", b'{"computer_id":10,"customer_name":"Ivan","hours":1}'),
            ("POST", "/bookings/10/cancel?wrong=1", b""),
            ("POST", "/bookings/10/complete?status=other", b""),
            ("POST", "/bookings/10/move?wrong=1", b'{"computer_id":10}'),
            ("PATCH", "/bookings/10?wrong=1", b'{"hours":5}'),
            ("DELETE", "/bookings/10?unknown=1", b""),
            ("DELETE", "/computers/10?unknown=1", b""),
        ):
            with self.subTest(method=method, path=path):
                result = self.client.generic(method, path, body, content_type="application/json")
                self.assertEqual(result.status_code, 400)
                self.assertIn("error", result.json())
                self.assertEqual(self.state(), before)

    def test_duplicate_json_fields_are_rejected_before_update(self):
        before = self.state()
        for path, body in (
            ("/bookings/10", b'{"hours":0,"hours":5}'),
            ("/bookings/10", b'{"hours":3,"hours":3}'),
            ("/bookings/10", br'{"hours":1,"h\u006furs":5}'),
            ("/computers/10", b'{"name":"PC","name":"Other"}'),
        ):
            with self.subTest(body=body):
                result = self.client.patch(path, body, content_type="application/json")
                self.assertEqual(result.status_code, 400)
                self.assertIn("error", result.json())
                self.assertEqual(self.state(), before)

    def test_owner_comes_from_session_only(self):
        data = {"computer_id": self.free.pk, "customer_name": "Иван", "hours": 1}
        before = self.state()
        for field in ("owner_id", "owner", "needs_assignment", "tariff", "hourly_price", "max_hours", "tariff_type"):
            response = self.client.post("/bookings", {**data, field: 12}, content_type="application/json")
            self.assertEqual(response.status_code, 400)
            self.assertEqual(self.state(), before)
        response = self.client.post("/bookings", data, content_type="application/json")
        self.assertEqual(response.status_code, 201)
        saved = BookingRecord.objects.get(pk=response.json()["id"])
        self.assertEqual(saved.owner_id, self.admin.pk)
        self.assertFalse(saved.needs_assignment)

    def test_exact_public_fields_including_related_computer(self):
        pc = {
            "id": 11, "name": "PC-11", "type": "Стандарт", "status": "Занят",
            "hourly_price": 100, "max_hours": 6,
        }
        booking = {
            "id": 10, "computer_id": 11, "customer_name": "Иван", "hours": 2,
            "total_price": 200, "transfer_count": 0, "status": "Активно",
            "tariff": {"type": "Стандарт", "hourly_price": 100, "max_hours": 6},
            "owner_id": self.admin.id, "needs_assignment": False,
        }
        self.assertEqual(self.client.get("/computers/11").json(), pc)
        self.assertEqual(self.client.get("/computers", {"status": "Занят"}).json(), [pc])
        self.assertEqual(self.client.get("/bookings/10").json(), booking)
        self.assertEqual(self.client.get("/bookings").json(), [booking])
        self.assertEqual(self.client.get("/bookings?include=computer").json(), [{**booking, "computer": pc}])


class BookingDatabaseTests(TransactionTestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_user(username="admin", is_superuser=True)
        self.client.force_login(self.admin)
        self.actor = Actor(self.admin.pk, is_admin=True)
        self.service = GameClubService(ComputerRepository(), BookingRepository(), transaction.atomic, self.actor)
        self.source = self.service.create_computer("PC-1", "Стандарт")
        self.target = self.service.create_computer("PC-2", "Игровой")
        self.booking = self.service.create_booking(self.source.id, "Иван", 3)

    def test_move_saves_booking_and_both_computers(self):
        response = self.client.post(
            f"/bookings/{self.booking.id}/move",
            {"computer_id": self.target.id},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        saved = BookingRecord.objects.select_related("computer").get(pk=self.booking.id)
        self.assertEqual(saved.computer_id, self.target.id)
        self.assertEqual(saved.owner_id, self.admin.pk)
        self.assertEqual(saved.computer.status, "Занят")
        self.assertEqual(saved.total_price, 600)
        self.assertEqual((saved.tariff_type, saved.hourly_price, saved.max_hours), ("Игровой", 200, 12))
        self.assertEqual(saved.transfer_count, 1)
        self.assertEqual(ComputerRecord.objects.get(pk=self.source.id).status, "Доступен")

    def test_computer_filters(self):
        free = self.service.create_computer("PC-3", "Стандарт")
        gaming = self.service.create_computer("PC-4", "Игровой")
        self.service.create_booking(gaming.id, "Пётр", 1)
        for filters, expected in (
            ({"type": "Стандарт"}, [self.source.id, free.id]),
            ({"type": "Игровой"}, [self.target.id, gaming.id]),
            ({"status": "Занят"}, [self.source.id, gaming.id]),
            ({"type": "Стандарт", "status": "Занят"}, [self.source.id]),
            ({"type": "Игровой", "status": "Доступен"}, [self.target.id]),
        ):
            with self.subTest(filters=filters), self.assertNumQueries(3):
                response = self.client.get("/computers", filters)
                self.assertEqual(response.status_code, 200)
                self.assertEqual([pc["id"] for pc in response.json()], expected)

    def test_booking_filters_with_and_without_computer(self):
        self.service.complete_booking(self.booking.id)
        cancelled = self.service.create_booking(self.source.id, "Иван", 1)
        self.service.cancel_booking(cancelled.id)
        current = self.service.create_booking(self.source.id, "Пётр", 3)
        other = self.service.create_booking(self.target.id, "Иван", 2)
        for filters, expected in (
            ({"status": "Завершено"}, [self.booking.id]),
            ({"status": "Отменено"}, [cancelled.id]),
            ({"status": "Активно"}, [current.id, other.id]),
            ({"status": "Активно", "computer_id": self.source.id}, [current.id]),
            ({"status": "Отменено", "computer_id": self.target.id}, []),
        ):
            for extra in ({}, {"include": "computer"}):
                with self.subTest(filters=filters, extra=extra), self.assertNumQueries(3):
                    response = self.client.get("/bookings", {**filters, **extra})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual([item["id"] for item in response.json()], expected)

    def test_booking_keeps_tariff_after_computer_type_changes(self):
        booking = self.service.create_booking(self.target.id, "Иван", 12)
        self.service.complete_booking(booking.id)
        self.service.update_computer(self.target.id, computer_type="Стандарт")
        saved = self.client.get(f"/bookings/{booking.id}").json()
        self.assertEqual((saved["hours"], saved["total_price"]), (12, 2400))
        self.assertEqual(saved["tariff"], {"type": "Игровой", "hourly_price": 200, "max_hours": 12})
        [item] = self.client.get("/bookings", {"status": "Завершено", "include": "computer"}).json()
        computer = item.pop("computer")
        self.assertEqual(item, saved)
        self.assertEqual(computer, self.client.get(f"/computers/{self.target.id}").json())
        self.assertEqual(computer["type"], "Стандарт")

    def test_bad_ids_never_reach_the_database(self):
        with self.assertNumQueries(0):
            for item_id in (True, 1.5, "1"):
                with self.assertRaises(ValidationError):
                    self.service.get_booking(item_id)
                with self.assertRaises(ValidationError):
                    self.service.get_computer(item_id)

    def test_rejected_patch_preserves_all_booking_fields(self):
        path = f"/bookings/{self.booking.id}"
        response = self.client.patch(path, {"hours": 6}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        saved = response.json()
        self.assertEqual(saved["total_price"], 600)
        response = self.client.patch(
            path, {"customer_name": "Пётр", "hours": 7}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(path).json(), saved)

    def test_cancel_rolls_back_if_computer_cannot_be_released(self):
        path = f"/bookings/{self.booking.id}/cancel"
        with patch.object(ComputerRepository, "save", side_effect=OperationalError):
            response = self.client.post(path, b"", content_type="application/json")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"error": "База данных временно недоступна"})
        self.assertEqual(self.service.get_booking(self.booking.id), self.booking)
        self.assertEqual(self.service.get_computer(self.source.id).status, "Занят")

        self.assertEqual(self.client.post(path, b"", content_type="application/json").status_code, 200)
        self.assertEqual(self.service.get_computer(self.source.id).status, "Доступен")

    def test_move_rolls_back_after_last_write(self):
        class FailingRepository(BookingRepository):
            def save(self, booking):
                super().save(booking)
                raise RuntimeError("Ошибка после записи брони")

        service = GameClubService(ComputerRepository(), FailingRepository(), transaction.atomic, self.actor)
        with self.assertRaisesRegex(RuntimeError, "Ошибка после записи"):
            service.move_booking(self.booking.id, self.target.id)

        saved = BookingRecord.objects.get(pk=self.booking.id)
        self.assertEqual(saved.computer_id, self.source.id)
        self.assertEqual(saved.total_price, 300)
        self.assertEqual((saved.tariff_type, saved.hourly_price, saved.max_hours), ("Стандарт", 100, 6))
        self.assertEqual(saved.transfer_count, 0)
        self.assertEqual(ComputerRecord.objects.get(pk=self.source.id).status, "Занят")
        self.assertEqual(ComputerRecord.objects.get(pk=self.target.id).status, "Доступен")

    def test_booking_owner_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.admin.delete()
        self.assertEqual(BookingRecord.objects.get(pk=self.booking.id).owner_id, self.admin.pk)

    def test_foreign_key_and_protected_delete(self):
        with self.assertRaises(ProtectedError):
            ComputerRecord.objects.get(pk=self.source.id).delete()
        with self.assertRaises(IntegrityError):
            BookingRecord.objects.filter(pk=self.booking.id).update(computer_id=-1)
        self.assertEqual(BookingRecord.objects.get(pk=self.booking.id).computer_id, self.source.id)

    def test_database_rejects_invalid_tariff_and_price(self):
        booking = BookingRecord.objects.filter(pk=self.booking.id)
        before = booking.values().get()
        for changes in (
            {"hours": 7, "total_price": 700},
            {"total_price": 1},
            {"hourly_price": 0, "total_price": 0},
            {"hourly_price": 150, "total_price": 450},
            {"max_hours": 0},
            {"max_hours": 12},
            {"tariff_type": "Другой"},
            {"tariff_type": "Игровой"},
            {"tariff_type": "Архивный"},
            {"hourly_price": None},
            {"max_hours": None},
            {"hourly_price": None, "max_hours": None},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(IntegrityError):
                    booking.update(**changes)
                self.assertEqual(booking.values().get(), before)

    def test_database_rejects_second_active_booking(self):
        with self.assertRaises(IntegrityError):
            BookingRecord.objects.create(
                owner=self.admin, computer_id=self.source.id, customer_name="Пётр", hours=2, total_price=200,
                tariff_type="Стандарт", hourly_price=100, max_hours=6,
            )
        self.assertEqual(BookingRecord.objects.count(), 1)

    def test_expanded_list_uses_one_query_for_one_and_48_bookings(self):
        def check_list(expected_count, owner):
            # Два запроса авторизации и один JOIN при любом размере списка.
            with self.assertNumQueries(3) as queries:
                response = self.client.get("/bookings", {"include": "computer", "status": "Активно"})
            self.assertIn("JOIN", queries.captured_queries[-1]["sql"])
            self.assertEqual(response.status_code, 200)
            items = response.json()
            self.assertEqual(len(items), expected_count)
            for item in items:
                self.assertEqual(item["owner_id"], owner.pk)
                self.assertEqual(item["computer"]["id"], item["computer_id"])
                self.assertEqual(item["computer"]["status"], "Занят")

        old = self.service.create_booking(self.target.id, "Клиент", 1)
        self.service.cancel_booking(old.id)
        check_list(1, self.admin)
        computers = ComputerRecord.objects.bulk_create([
            ComputerRecord(name=f"Игровой ПК {i}", type="Игровой", status="Занят")
            for i in range(47)
        ])
        BookingRecord.objects.bulk_create([
            BookingRecord(
                computer=pc, owner=self.admin, customer_name="Клиент", hours=1, total_price=200,
                tariff_type="Игровой", hourly_price=200, max_hours=12,
            )
            for pc in computers
        ])
        check_list(48, self.admin)

        player = get_user_model().objects.create_user(username="player")
        self.client.force_login(player)
        BookingRecord.objects.filter(pk__in=[self.booking.id, old.id]).update(owner=player)
        check_list(1, player)
        BookingRecord.objects.filter(computer__in=computers).update(owner=player)
        self.service.create_booking(self.target.id, "Другой клиент", 1)
        check_list(48, player)


class BookingMigrationTests(TransactionTestCase):
    def test_unknown_tariff_preserves_booking_and_its_owner(self):
        executor = MigrationExecutor(connection)
        previous = [("club", "0005_require_booking_owner")]
        latest = executor.loader.graph.leaf_nodes()
        self.addCleanup(self.restore_schema, latest)
        executor.migrate(previous)
        apps = executor.loader.project_state(previous).apps
        owner = get_user_model().objects.create_user(username="player")
        pc = apps.get_model("club", "ComputerRecord").objects.create(
            name="PC", type="Стандарт", status="Занят"
        )
        old = apps.get_model("club", "BookingRecord").objects.create(
            computer=pc, owner_id=owner.pk, customer_name="Иван", hours=2, total_price=300, transfer_count=2
        )
        self.restore_schema(latest)
        self.client.force_login(owner)
        path = f"/bookings/{old.pk}"
        booking = self.client.get(path).json()
        self.assertEqual(booking["tariff"], {"type": "Архивный", "hourly_price": None, "max_hours": None})
        self.assertEqual((booking["hours"], booking["total_price"]), (2, 300))
        self.assertEqual((booking["owner_id"], booking["transfer_count"]), (owner.pk, 2))
        response = self.client.patch(path, {"hours": 3, "customer_name": "Пётр"}, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.get(path).json(), booking)
        response = self.client.post(path + "/complete", b"", content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(path).json(), {**booking, "status": "Завершено"})
        self.assertEqual(ComputerRecord.objects.get(pk=pc.pk).status, "Доступен")

    def test_existing_booking_survives_upgrade(self):
        executor = MigrationExecutor(connection)
        initial = [("club", "0001_initial")]
        latest = executor.loader.graph.leaf_nodes()
        self.addCleanup(self.restore_schema, latest)
        executor.migrate(initial)
        apps = executor.loader.project_state(initial).apps
        old_computer = apps.get_model("club", "ComputerRecord")
        old_booking = apps.get_model("club", "BookingRecord")
        pc = old_computer.objects.create(name="PC-1", type="Стандарт", status="Занят")
        booking = old_booking.objects.create(
            computer=pc, customer_name="Иван", hours=2, total_price=200
        )
        finished = old_booking.objects.create(
            computer=pc, customer_name="Пётр", hours=12, total_price=2400, status="Завершено"
        )

        namesake = get_user_model().objects.create_user(username="Иван")
        self.restore_schema(latest)
        history = BookingRecord.objects.get(pk=finished.pk)
        self.assertEqual((history.tariff_type, history.hourly_price, history.max_hours), ("Игровой", 200, 12))
        self.assertEqual((history.hours, history.total_price, history.status), (12, 2400, "Завершено"))
        saved = BookingRecord.objects.get(pk=booking.pk)
        self.assertEqual((saved.tariff_type, saved.hourly_price, saved.max_hours), ("Стандарт", 100, 6))
        self.assertTrue(saved.needs_assignment)
        self.assertNotEqual(saved.owner_id, namesake.pk)
        self.assertFalse(saved.owner.is_active)
        self.assertFalse(saved.owner.has_usable_password())
        self.assertEqual(saved.computer_id, pc.pk)
        self.assertEqual(saved.computer.name, "PC-1")
        self.assertEqual(saved.computer.status, "Занят")
        self.assertEqual(saved.customer_name, "Иван")
        self.assertEqual(saved.hours, 2)
        self.assertEqual(saved.total_price, 200)
        self.assertEqual(saved.transfer_count, 0)

        path = f"/bookings/{saved.pk}"
        self.client.force_login(namesake)
        self.assertEqual(self.client.get(path).status_code, 404)
        admin = get_user_model().objects.create_user(username="admin", is_superuser=True)
        self.client.force_login(admin)
        before = self.client.get(path).json()
        result = self.client.post(path + "/assign", {"user_id": namesake.pk}, content_type="application/json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {**before, "owner_id": namesake.pk, "needs_assignment": False})
        self.client.force_login(namesake)
        self.assertEqual(self.client.get(path).json(), result.json())
        response = self.client.post(path + "/cancel", b"", content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ComputerRecord.objects.get(pk=pc.pk).status, "Доступен")

    @staticmethod
    def restore_schema(targets):
        MigrationExecutor(connection).migrate(targets)
