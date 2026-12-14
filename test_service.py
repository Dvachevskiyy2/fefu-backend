import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import FrozenInstanceError
from threading import Barrier
from time import sleep

from models import Booking, Computer, ValidationError
from repository import InMemoryRepository
from service import GameClubService, NotFoundError


class GameClubServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = GameClubService(InMemoryRepository(Computer), InMemoryRepository(Booking))

    def computer(self, computer_type="Стандарт"):
        return self.service.create_computer("PC-1", computer_type)

    def test_concurrent_bookings_through_service(self):
        class SlowBookingRepository(InMemoryRepository):
            def create(self, *fields):
                # Даём второму потоку время войти между проверкой и записью.
                sleep(0.05)
                return super().create(*fields)

        service = GameClubService(InMemoryRepository(Computer), SlowBookingRepository(Booking))
        computer = service.create_computer("PC-1", "Стандарт")
        start = Barrier(2, timeout=3)

        def book(name):
            start.wait()
            try:
                return service.create_booking(computer.id, name, 1)
            except ValidationError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(book, ["Иван", "Пётр"]))

        accepted = [booking for booking in results if booking is not None]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(service.filter_bookings("Активно"), accepted)
        self.assertEqual(service.get_computer(computer.id).status, "Занят")

    def test_create_and_update_computer(self):
        computer = self.computer()
        self.assertEqual(computer.status, "Доступен")
        self.assertEqual(computer.hourly_price, 100)
        self.assertEqual(computer.max_hours, 6)

        updated = self.service.update_computer(computer.id, "PC-2", "Игровой")
        self.assertEqual(updated.name, "PC-2")
        self.assertEqual(updated.type, "Игровой")
        self.assertEqual(updated.hourly_price, 200)
        self.assertEqual(updated.max_hours, 12)
        self.assertEqual(self.service.get_computer(computer.id), updated)

    def test_returned_objects_cannot_change_stored_state(self):
        computer = self.computer()
        booking = self.service.create_booking(computer.id, "Иван", 1)

        with self.assertRaises(FrozenInstanceError):
            computer.status = "Доступен"
        with self.assertRaises(FrozenInstanceError):
            self.service.get_booking(booking.id).status = "Отменено"
        with self.assertRaises(ValidationError):
            self.service.create_booking(computer.id, "Пётр", 2)

        self.assertEqual(self.service.get_computer(computer.id).status, "Занят")
        self.assertEqual(self.service.filter_bookings("Активно"), [booking])

    def test_filtered_results_keep_their_state_after_cancellation(self):
        computer = self.computer()
        booking = self.service.create_booking(computer.id, "Иван", 1)
        occupied = self.service.filter_computers(status="Занят")
        active = self.service.filter_bookings("Активно")

        self.service.cancel_booking(booking.id)

        self.assertEqual(occupied[0].status, "Занят")
        self.assertEqual(active[0].status, "Активно")
        self.assertEqual(self.service.filter_computers(status="Занят"), [])
        self.assertEqual(self.service.filter_bookings("Активно"), [])

    def test_invalid_ids_cannot_match_existing_resources(self):
        computer = self.computer()
        booking = self.service.create_booking(computer.id, "Иван", 1)
        for item_id in (True, False, 1.0, "1", 0, -1, []):
            for operation in (
                self.service.get_computer, self.service.get_booking,
                self.service.update_computer, self.service.update_booking,
                self.service.complete_booking, self.service.cancel_booking,
                self.service.delete_booking, self.service.delete_computer,
            ):
                with self.subTest(operation=operation.__name__, item_id=item_id):
                    with self.assertRaises(ValidationError):
                        operation(item_id)
            with self.assertRaises(ValidationError):
                self.service.filter_bookings(computer_id=item_id)

        self.assertEqual(self.service.get_booking(booking.id), booking)
        self.service.delete_booking(booking.id)
        with self.assertRaises(ValidationError):
            self.service.delete_computer(True)
        self.assertEqual(self.service.get_computer(computer.id), computer)

    def test_reject_invalid_computer_and_leave_existing_record_unchanged(self):
        for name, computer_type in (("", "Стандарт"), (None, "Игровой"), ("PC", "Другой")):
            with self.subTest(name=name, computer_type=computer_type):
                with self.assertRaises(ValidationError):
                    self.service.create_computer(name, computer_type)
        self.assertEqual(self.service.filter_computers(), [])

        computer = self.computer()
        with self.assertRaises(ValidationError):
            self.service.update_computer(computer.id, "Новое имя", "Другой")
        self.assertEqual(self.service.get_computer(computer.id), computer)

    def test_limits_and_prices_at_boundaries(self):
        for computer_type, limit, price in (("Стандарт", 6, 100), ("Игровой", 12, 200)):
            with self.subTest(computer_type=computer_type):
                computer = self.computer(computer_type)
                with self.assertRaises(ValidationError):
                    self.service.create_booking(computer.id, "Иван", limit + 1)
                self.assertEqual(self.service.get_computer(computer.id).status, "Доступен")

                booking = self.service.create_booking(computer.id, "Иван", limit)
                self.assertEqual(booking.total_price, limit * price)
                self.assertEqual(booking.status, "Активно")
                self.assertEqual(self.service.get_computer(computer.id).status, "Занят")

    def test_hours_must_be_positive_integers(self):
        computer = self.computer()
        for hours in (0, -1, True, 1.5, "1"):
            with self.subTest(hours=hours):
                with self.assertRaises(ValidationError):
                    self.service.create_booking(computer.id, "Иван", hours)
        self.assertEqual(self.service.filter_bookings(), [])
        self.assertEqual(self.service.get_computer(computer.id).status, "Доступен")
        self.assertEqual(self.service.create_booking(computer.id, "Иван", 1).total_price, 100)

    def test_reject_invalid_customer_or_computer_id(self):
        computer = self.computer()
        with self.assertRaises(ValidationError):
            self.service.create_booking(computer.id, "   ", 1)
        with self.assertRaises(ValidationError):
            self.service.create_booking(True, "Иван", 1)
        with self.assertRaises(NotFoundError):
            self.service.create_booking(999, "Иван", 1)
        self.assertEqual(self.service.get_computer(computer.id).status, "Доступен")

    def test_occupied_computer_cannot_be_booked_again_or_change_type(self):
        computer = self.computer()
        booking = self.service.create_booking(computer.id, "Иван", 1)
        with self.assertRaises(ValidationError):
            self.service.create_booking(computer.id, "Пётр", 2)
        with self.assertRaises(ValidationError):
            self.service.update_computer(computer.id, "PC-3", "Игровой")
        computer = self.service.get_computer(computer.id)
        self.assertEqual((computer.name, computer.type, computer.status), ("PC-1", "Стандарт", "Занят"))
        self.assertEqual(self.service.filter_bookings(computer_id=computer.id), [booking])

    def test_update_booking_recalculates_price_and_rejects_invalid_patch(self):
        computer = self.computer("Игровой")
        booking = self.service.create_booking(computer.id, "Иван", 2)
        booking = self.service.update_booking(booking.id, "Иван Петров", 4)
        self.assertEqual((booking.customer_name, booking.hours, booking.total_price), ("Иван Петров", 4, 800))

        with self.assertRaises(ValidationError):
            self.service.update_booking(booking.id, "Пётр", 13)
        self.assertEqual(self.service.get_booking(booking.id), booking)

    def test_complete_and_cancel_release_computer_and_close_booking(self):
        computer = self.computer()
        for action, expected in (
            (self.service.complete_booking, "Завершено"),
            (self.service.cancel_booking, "Отменено"),
        ):
            with self.subTest(status=expected):
                booking = self.service.create_booking(computer.id, "Иван", 1)
                self.assertEqual(action(booking.id).status, expected)
                self.assertEqual(self.service.get_computer(computer.id).status, "Доступен")
                for invalid_action in (
                    self.service.complete_booking,
                    self.service.cancel_booking,
                    self.service.update_booking,
                ):
                    with self.assertRaises(ValidationError):
                        invalid_action(booking.id)

    def test_delete_active_booking_releases_computer(self):
        computer = self.computer()
        booking = self.service.create_booking(computer.id, "Иван", 1)
        with self.assertRaises(ValidationError):
            self.service.delete_computer(computer.id)

        self.service.delete_booking(booking.id)
        self.assertEqual(self.service.get_computer(computer.id).status, "Доступен")
        with self.assertRaises(NotFoundError):
            self.service.get_booking(booking.id)

        self.service.delete_computer(computer.id)
        with self.assertRaises(NotFoundError):
            self.service.get_computer(computer.id)

    def test_delete_finished_booking_does_not_release_new_booking(self):
        computer = self.computer()
        first = self.service.create_booking(computer.id, "Иван", 1)
        self.service.complete_booking(first.id)
        with self.assertRaises(ValidationError):
            self.service.delete_computer(computer.id)

        second = self.service.create_booking(computer.id, "Пётр", 1)
        self.service.delete_booking(first.id)
        self.assertEqual(self.service.get_computer(computer.id).status, "Занят")
        self.assertEqual(self.service.get_booking(second.id).status, "Активно")

    def test_filters_can_be_combined(self):
        standard = self.computer()
        gaming = self.computer("Игровой")
        active = self.service.create_booking(standard.id, "Иван", 1)
        cancelled = self.service.create_booking(gaming.id, "Пётр", 1)
        cancelled = self.service.cancel_booking(cancelled.id)

        self.assertEqual(self.service.filter_computers("Игровой", "Доступен"), [gaming])
        self.assertEqual(self.service.filter_computers("Стандарт", "Доступен"), [])
        self.assertEqual(self.service.filter_bookings("Активно", standard.id), [active])
        self.assertEqual(self.service.filter_bookings("Отменено", gaming.id), [cancelled])
        self.assertEqual(self.service.filter_bookings("Активно", gaming.id), [])
        with self.assertRaises(ValidationError):
            self.service.filter_computers(status="Другой")
        with self.assertRaises(ValidationError):
            self.service.filter_bookings(status="Другой")

    def test_missing_resources_report_not_found(self):
        for operation in (
            self.service.get_booking,
            self.service.get_computer,
            self.service.complete_booking,
            self.service.cancel_booking,
            self.service.update_booking,
            self.service.update_computer,
            self.service.delete_booking,
            self.service.delete_computer,
        ):
            with self.subTest(operation=operation.__name__):
                with self.assertRaises(NotFoundError):
                    operation(999)


if __name__ == "__main__":
    unittest.main()
