import unittest
from contextlib import nullcontext
from dataclasses import FrozenInstanceError, replace

from models import Actor, Booking, Computer, Tariff, ValidationError
from repository import InMemoryBookingRepository, InMemoryComputerRepository
from service import ForbiddenError, GameClubService, NotFoundError


class GameClubServiceTests(unittest.TestCase):
    def setUp(self):
        computers = InMemoryComputerRepository(Computer)
        self.bookings = InMemoryBookingRepository(Booking, computers)
        self.actor = Actor(1, is_admin=True)
        self.service = GameClubService(computers, self.bookings, nullcontext, self.actor)

    def computer(self, computer_type="Стандарт"):
        return self.service.create_computer("PC-1", computer_type)

    def statuses(self, *computers):
        return tuple(self.service.get_computer(pc.id).status for pc in computers)

    def test_transaction_is_required(self):
        computers = InMemoryComputerRepository(Computer)
        bookings = InMemoryBookingRepository(Booking, computers)
        with self.assertRaises(TypeError):
            GameClubService(computers, bookings, actor=self.actor)

    def test_ids_must_be_positive_integers(self):
        computer = self.computer()
        target = self.computer("Игровой")
        booking = self.service.create_booking(computer.id, "Иван", 1)
        for item_id in (True, False, 1.0, 1.5, "1", 0, -1, []):
            for operation in (
                self.service.get_computer, self.service.get_booking,
                self.service.update_computer, self.service.update_booking,
                self.service.delete_computer, self.service.delete_booking,
                self.service.cancel_booking, self.service.complete_booking,
            ):
                with self.subTest(operation=operation.__name__, item_id=item_id):
                    with self.assertRaises(ValidationError):
                        operation(item_id)
            with self.subTest(item_id=item_id):
                with self.assertRaises(ValidationError):
                    self.service.filter_bookings(computer_id=item_id)
                with self.assertRaises(ValidationError):
                    self.service.move_booking(item_id, target.id)
                with self.assertRaises(ValidationError):
                    self.service.move_booking(booking.id, item_id)
        self.assertEqual(self.service.get_booking(booking.id), booking)
        self.service.delete_booking(booking.id)
        with self.assertRaises(ValidationError):
            self.service.delete_computer(True)
        self.assertEqual(self.service.get_computer(computer.id), computer)

    def test_returned_objects_cannot_change_stored_state(self):
        pc = self.computer()
        booking = self.service.create_booking(pc.id, "Иван", 2)
        [active] = self.service.filter_bookings("Активно")
        with self.assertRaises(FrozenInstanceError):
            self.service.get_computer(pc.id).status = "Доступен"
        with self.assertRaises(FrozenInstanceError):
            active.status = "Отменено"
        with self.assertRaises(ValidationError):
            self.service.create_booking(pc.id, "Пётр", 1)
        self.service.cancel_booking(booking.id)
        self.assertEqual(active.status, "Активно")
        self.assertEqual(self.service.filter_bookings("Активно"), [])

    def test_booking_owner_is_independent_of_customer_name(self):
        pc = self.computer()
        target = self.computer("Игровой")
        booking = self.service.create_booking(pc.id, "Иван", 2)
        self.assertEqual(booking.owner_id, self.actor.id)
        self.assertFalse(booking.needs_assignment)
        self.service.update_booking(booking.id, customer_name="Ирина")
        self.service.move_booking(booking.id, target.id)
        self.service.complete_booking(booking.id)
        self.assertEqual(self.service.get_booking(booking.id).owner_id, self.actor.id)

    def test_create_and_update_computer(self):
        computer = self.computer()
        self.assertEqual(self.service.get_computer(computer.id).status, "Доступен")
        self.assertEqual(computer.hourly_price, 150)
        self.assertEqual(computer.max_hours, 6)

        updated = self.service.update_computer(computer.id, "PC-2", "Игровой")
        self.assertEqual(updated.name, "PC-2")
        self.assertEqual(updated.type, "Игровой")
        self.assertEqual(updated.hourly_price, 200)
        self.assertEqual(updated.max_hours, 12)
        self.assertEqual(self.service.get_computer(computer.id), updated)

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

    def test_database_incompatible_names_are_rejected(self):
        computer = self.computer()
        for name in ("Иван\x00", "\ud800"):
            with self.subTest(name=name):
                with self.assertRaises(ValidationError):
                    self.service.create_booking(computer.id, name, 1)
                with self.assertRaises(ValidationError):
                    self.service.update_computer(computer.id, name=name)

        self.assertEqual(self.service.get_computer(computer.id).name, "PC-1")
        self.assertEqual(self.service.get_computer(computer.id).status, "Доступен")

    def test_limits_and_prices_at_boundaries(self):
        for computer_type, limit, price in (("Стандарт", 6, 100), ("Игровой", 12, 200)):
            with self.subTest(computer_type=computer_type):
                computer = self.computer(computer_type)
                with self.assertRaises(ValidationError):
                    self.service.create_booking(computer.id, "Иван", limit + 1)
                self.assertEqual(self.service.get_computer(computer.id).status, "Доступен")

                booking = self.service.create_booking(computer.id, "Иван", limit)
                self.assertEqual(booking.customer_name, "Иван")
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

    def test_occupied_computer_can_be_renamed_with_unchanged_type(self):
        for computer_type in ("Стандарт", "Игровой"):
            with self.subTest(computer_type=computer_type):
                computer = self.computer(computer_type)
                booking = self.service.create_booking(computer.id, "Иван", 2)
                busy = self.service.get_computer(computer.id)

                renamed = self.service.update_computer(computer.id, "PC-new", computer_type)
                self.assertEqual(renamed, replace(busy, name="PC-new"))
                self.assertEqual(self.service.get_computer(computer.id), renamed)
                unchanged = self.service.update_computer(computer.id, computer_type=computer_type)
                self.assertEqual(unchanged, renamed)
                self.assertEqual(self.service.get_booking(booking.id), booking)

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
        self.service.update_booking(booking.id, "Иван Петров", 4)
        booking = self.service.get_booking(booking.id)
        self.assertEqual((booking.customer_name, booking.hours, booking.total_price), ("Иван Петров", 4, 800))

        with self.assertRaises(ValidationError):
            self.service.update_booking(booking.id, "Пётр", 13)
        self.assertEqual(self.service.get_booking(booking.id), booking)

    def test_unknown_tariff_preserves_price_until_move(self):
        computer = self.computer()
        target = self.computer("Игровой")
        booking = self.service.create_booking(computer.id, "Иван", 2)
        old = replace(booking, tariff=Tariff("Архивный", None, None), total_price=300)
        self.bookings.save(old)
        for hours in (3, 2.0, True):
            with self.subTest(hours=hours), self.assertRaises(ValidationError):
                self.service.update_booking(old.id, "Пётр", hours)
        self.assertEqual(self.service.get_booking(old.id), old)
        renamed = self.service.update_booking(old.id, "Иван Петров", 2)
        self.assertEqual(renamed, replace(old, customer_name="Иван Петров"))
        moved = self.service.move_booking(old.id, target.id)
        self.assertEqual((moved.tariff, moved.total_price), (target.tariff, 400))
        self.assertEqual(self.service.update_booking(old.id, hours=3).total_price, 600)

    def test_finished_bookings_keep_their_tariff(self):
        for finish in (self.service.complete_booking, self.service.cancel_booking):
            with self.subTest(operation=finish.__name__):
                computer = self.computer("Игровой")
                booking = self.service.create_booking(computer.id, "Иван", 12)
                finish(booking.id)
                self.service.update_computer(computer.id, computer_type="Стандарт")
                saved = self.service.get_booking(booking.id)
                self.assertEqual(saved.tariff, Tariff("Игровой", 200, 12))
                self.assertEqual(saved.total_price, 2400)

    def test_move_updates_computers_and_recalculates_price(self):
        previous = self.computer()
        target = self.computer("Игровой")
        booking = self.service.create_booking(previous.id, "Иван", 4)

        moved = self.service.move_booking(booking.id, target.id)

        self.assertEqual(moved.id, booking.id)
        self.assertEqual(moved.tariff, Tariff("Игровой", 200, 12))
        self.assertEqual((moved.computer_id, moved.total_price, moved.transfer_count), (target.id, 800, 1))
        self.assertEqual(self.service.get_booking(booking.id), moved)
        self.assertEqual(self.service.get_computer(previous.id).status, "Доступен")
        self.assertEqual(self.service.get_computer(target.id).status, "Занят")
        [(expanded, computer)] = self.service.filter_bookings("Активно", target.id, include_computer=True)
        self.assertEqual(computer, self.service.get_computer(target.id))
        self.assertEqual(expanded.computer_id, target.id)

        moved_back = self.service.move_booking(booking.id, previous.id)
        self.assertEqual(moved_back.tariff, Tariff("Стандарт", 100, 6))
        self.assertEqual(self.service.get_booking(booking.id), moved_back)
        self.assertEqual((moved_back.computer_id, moved_back.total_price, moved_back.transfer_count), (previous.id, 400, 2))

    def test_move_rejects_same_missing_or_occupied_computer(self):
        previous = self.computer()
        target = self.computer("Игровой")
        booking = self.service.create_booking(previous.id, "Иван", 4)
        other = self.service.create_booking(target.id, "Пётр", 2)
        for computer_id, exception in (
            (previous.id, ValidationError),
            (999, NotFoundError),
            (target.id, ValidationError),
        ):
            with self.subTest(computer_id=computer_id):
                with self.assertRaises(exception):
                    self.service.move_booking(booking.id, computer_id)

        booking = self.service.get_booking(booking.id)
        self.assertEqual((booking.computer_id, booking.total_price, booking.transfer_count), (previous.id, 400, 0))
        self.assertEqual(self.service.get_booking(other.id), other)
        self.assertEqual(self.statuses(previous, target), ("Занят", "Занят"))

    def test_move_requires_active_booking_and_hours_within_target_limit(self):
        previous = self.computer("Игровой")
        target = self.computer()
        booking = self.service.create_booking(previous.id, "Иван", 7)
        with self.assertRaises(ValidationError):
            self.service.move_booking(booking.id, target.id)
        booking = self.service.get_booking(booking.id)
        self.assertEqual((booking.computer_id, booking.total_price, booking.transfer_count), (previous.id, 1400, 0))
        self.assertEqual(self.statuses(previous, target), ("Занят", "Доступен"))

        self.service.complete_booking(booking.id)
        with self.assertRaises(ValidationError):
            self.service.move_booking(booking.id, target.id)
        self.assertEqual(self.statuses(previous, target), ("Доступен", "Доступен"))

    def test_complete_and_cancel_release_computer_and_close_booking(self):
        computer = self.computer()
        for action, expected in (
            (self.service.complete_booking, "Завершено"),
            (self.service.cancel_booking, "Отменено"),
        ):
            with self.subTest(status=expected):
                booking = self.service.create_booking(computer.id, "Иван", 1)
                self.assertEqual(action(booking.id).status, expected)
                self.assertEqual(self.service.get_booking(booking.id).status, expected)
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


class AccessTests(unittest.TestCase):
    def setUp(self):
        computers = InMemoryComputerRepository(Computer)
        self.bookings = InMemoryBookingRepository(Booking, computers, active_user_ids={1, 2, 3})
        self.admin = GameClubService(computers, self.bookings, nullcontext, Actor(1, is_admin=True))
        self.owner = GameClubService(computers, self.bookings, nullcontext, Actor(2))
        self.other = GameClubService(computers, self.bookings, nullcontext, Actor(3))
        self.pc = self.admin.create_computer("PC-1", "Стандарт")
        self.free = self.admin.create_computer("PC-2", "Игровой")
        self.booking = self.owner.create_booking(self.pc.id, "Иван", 2)

    def test_only_admin_can_manage_computers(self):
        before = self.admin.filter_computers()
        self.assertEqual(self.owner.filter_computers(), before)
        for operation, args in (
            (self.owner.create_computer, ("PC-3", "Стандарт")),
            (self.owner.update_computer, (self.free.id, "PC-3")),
            (self.owner.delete_computer, (self.free.id,)),
        ):
            with self.subTest(operation=operation.__name__):
                with self.assertRaises(ForbiddenError):
                    operation(*args)
                self.assertEqual(self.admin.filter_computers(), before)

    def test_same_customer_name_does_not_grant_access(self):
        second = self.other.create_booking(self.free.id, "Иван", 1)
        self.assertEqual(self.booking.owner_id, 2)
        self.assertEqual(self.owner.filter_bookings(), [self.booking])
        self.assertEqual(self.other.filter_bookings("Активно", self.pc.id), [])
        self.assertEqual(self.admin.filter_bookings(), [self.booking, second])
        self.assertEqual(
            self.other.filter_bookings(include_computer=True),
            [(second, self.other.get_computer(self.free.id))],
        )

    def test_foreign_booking_is_hidden_for_every_operation(self):
        before = self.admin.filter_computers()
        for operation, args in (
            (self.other.get_booking, ()),
            (self.other.update_booking, ("Пётр", 3)),
            (self.other.move_booking, (self.free.id,)),
            (self.other.complete_booking, ()),
            (self.other.cancel_booking, ()),
            (self.other.delete_booking, ()),
        ):
            with self.subTest(operation=operation.__name__):
                with self.assertRaises(NotFoundError):
                    operation(self.booking.id, *args)
                self.assertEqual(self.admin.filter_bookings(), [self.booking])
                self.assertEqual(self.admin.filter_computers(), before)

    def test_admin_can_assign_an_old_booking_only_once(self):
        old = replace(self.booking, owner_id=4, needs_assignment=True, transfer_count=3)
        self.bookings.save(old)
        with self.assertRaises(ForbiddenError):
            self.owner.assign_booking(old.id, 2)
        with self.assertRaises(NotFoundError):
            self.admin.assign_booking(old.id, 4)
        self.assertEqual(self.admin.get_booking(old.id), old)
        assigned = self.admin.assign_booking(old.id, 2)
        self.assertEqual(assigned, replace(old, owner_id=2, needs_assignment=False))
        with self.assertRaises(ValidationError):
            self.admin.assign_booking(old.id, 3)
        self.assertEqual(self.owner.get_booking(old.id), assigned)
        self.assertEqual(self.other.filter_bookings(), [])


if __name__ == "__main__":
    unittest.main()
