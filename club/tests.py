import os
import unittest

if not os.environ.get("DJANGO_SETTINGS_MODULE"):
    raise unittest.SkipTest("Тесты с PostgreSQL запускаются через python manage.py test")

from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test import TransactionTestCase

from service import GameClubService

from .models import BookingRecord, ComputerRecord
from .storage import BookingRepository, ComputerRepository


class BookingDatabaseTests(TransactionTestCase):
    def setUp(self):
        self.service = GameClubService(ComputerRepository(), BookingRepository(), transaction.atomic)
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
        self.assertEqual(saved.computer.status, "Занят")
        self.assertEqual(saved.total_price, 600)
        self.assertEqual(saved.transfer_count, 1)
        self.assertEqual(ComputerRecord.objects.get(pk=self.source.id).status, "Доступен")

    def test_move_rolls_back_after_last_write(self):
        class FailingRepository(BookingRepository):
            def save(self, booking):
                super().save(booking)
                raise RuntimeError("Ошибка после записи брони")

        service = GameClubService(ComputerRepository(), FailingRepository(), transaction.atomic)
        with self.assertRaisesRegex(RuntimeError, "Ошибка после записи"):
            service.move_booking(self.booking.id, self.target.id)

        saved = BookingRecord.objects.get(pk=self.booking.id)
        self.assertEqual(saved.computer_id, self.source.id)
        self.assertEqual(saved.total_price, 300)
        self.assertEqual(saved.transfer_count, 0)
        self.assertEqual(ComputerRecord.objects.get(pk=self.source.id).status, "Занят")
        self.assertEqual(ComputerRecord.objects.get(pk=self.target.id).status, "Доступен")

    def test_foreign_key_and_protected_delete(self):
        with self.assertRaises(ProtectedError):
            ComputerRecord.objects.get(pk=self.source.id).delete()
        with self.assertRaises(IntegrityError):
            BookingRecord.objects.filter(pk=self.booking.id).update(computer_id=-1)
        self.assertEqual(BookingRecord.objects.get(pk=self.booking.id).computer_id, self.source.id)

    def test_database_rejects_second_active_booking(self):
        with self.assertRaises(IntegrityError):
            BookingRecord.objects.create(
                computer_id=self.source.id, customer_name="Пётр", hours=2, total_price=200
            )
        self.assertEqual(BookingRecord.objects.count(), 1)

    def test_expanded_list_uses_one_query_for_one_and_48_bookings(self):
        def check_list(expected_count):
            with self.assertNumQueries(1):
                response = self.client.get("/bookings", {"include": "computer", "status": "Активно"})
            self.assertEqual(response.status_code, 200)
            items = response.json()
            self.assertEqual(len(items), expected_count)
            for item in items:
                self.assertEqual(item["computer"]["id"], item["computer_id"])
                self.assertEqual(item["computer"]["status"], "Занят")

        check_list(1)
        computers = ComputerRecord.objects.bulk_create([
            ComputerRecord(name=f"Игровой ПК {i}", type="Игровой", status="Занят")
            for i in range(47)
        ])
        BookingRecord.objects.bulk_create([
            BookingRecord(computer=pc, customer_name="Клиент", hours=1, total_price=200)
            for pc in computers
        ])
        check_list(48)


class BookingMigrationTests(TransactionTestCase):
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

        self.restore_schema(latest)
        saved = BookingRecord.objects.get(pk=booking.pk)
        self.assertEqual(saved.computer_id, pc.pk)
        self.assertEqual(saved.computer.name, "PC-1")
        self.assertEqual(saved.computer.status, "Занят")
        self.assertEqual(saved.customer_name, "Иван")
        self.assertEqual(saved.hours, 2)
        self.assertEqual(saved.total_price, 200)
        self.assertEqual(saved.transfer_count, 0)

    @staticmethod
    def restore_schema(targets):
        MigrationExecutor(connection).migrate(targets)
