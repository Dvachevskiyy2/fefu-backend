from contextlib import nullcontext
from functools import wraps

from models import COMPUTER_TYPES, ValidationError


class NotFoundError(ValueError):
    pass


def atomic_operation(operation):
    @wraps(operation)
    def run(self, *args, **kwargs):
        with self._transaction():
            return operation(self, *args, **kwargs)

    return run


def validate_name(name, field_name):
    if not isinstance(name, str) or not name.strip():
        raise ValidationError(f"{field_name} должно быть непустой строкой")
    try:
        name.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValidationError(f"{field_name} содержит недопустимые символы") from error
    if "\x00" in name:
        raise ValidationError(f"{field_name} содержит недопустимые символы")


def validate_computer_id(computer_id):
    if type(computer_id) is not int or computer_id <= 0:
        raise ValidationError("ID компьютера должен быть положительным целым числом")


def validate_hours(hours, computer):
    if type(hours) is not int or hours <= 0:
        raise ValidationError("Количество часов должно быть положительным целым числом")
    if hours > computer.max_hours:
        raise ValidationError(f"Для типа «{computer.type}» максимум {computer.max_hours} ч.")


class GameClubService:
    def __init__(self, computers, bookings, transaction=nullcontext):
        self._computers = computers
        self._bookings = bookings
        self._transaction = transaction

    @atomic_operation
    def create_computer(self, name, computer_type):
        validate_name(name, "Имя компьютера")
        return self._computers.create(name, computer_type)

    @atomic_operation
    def create_booking(self, computer_id, customer_name, hours):
        validate_computer_id(computer_id)
        computer = self.get_computer(computer_id)

        if computer.status != "Доступен":
            raise ValidationError("Компьютер уже занят")

        validate_name(customer_name, "Имя пользователя")

        validate_hours(hours, computer)

        total_price = hours * computer.hourly_price
        booking = self._bookings.create(computer_id, customer_name, hours, total_price)
        computer.status = "Занят"
        self._computers.save(computer)
        return booking

    @atomic_operation
    def move_booking(self, booking_id, computer_id):
        validate_computer_id(computer_id)
        booking = self.get_booking(booking_id)
        if booking.status != "Активно":
            raise ValidationError("Переносить можно только активное бронирование")
        if booking.computer_id == computer_id:
            raise ValidationError("Бронирование уже относится к этому компьютеру")

        # Во всех переносах блокируем компьютеры в одном порядке.
        computers = {
            item_id: self.get_computer(item_id)
            for item_id in sorted((booking.computer_id, computer_id))
        }
        previous = computers[booking.computer_id]
        target = computers[computer_id]
        if target.status != "Доступен":
            raise ValidationError("Компьютер уже занят")
        validate_hours(booking.hours, target)

        previous.status = "Доступен"
        target.status = "Занят"
        booking.computer_id = target.id
        booking.total_price = booking.hours * target.hourly_price
        booking.transfer_count += 1
        self._computers.save(previous)
        self._computers.save(target)
        self._bookings.save(booking)
        return booking

    def complete_booking(self, booking_id):
        return self._finish_booking(booking_id, "Завершено")

    def cancel_booking(self, booking_id):
        return self._finish_booking(booking_id, "Отменено")

    @atomic_operation
    def _finish_booking(self, booking_id, status):
        booking = self.get_booking(booking_id)
        if booking.status != "Активно":
            raise ValidationError("Бронирование уже не активно")

        computer = self.get_computer(booking.computer_id)
        booking.status = status
        computer.status = "Доступен"
        self._bookings.save(booking)
        self._computers.save(computer)
        return booking

    def get_computer(self, computer_id):
        computer = self._computers.get(computer_id)
        if computer is None:
            raise NotFoundError("Компьютер не найден")
        return computer

    def filter_computers(self, computer_type=None, status=None):
        if computer_type is not None and (
            not isinstance(computer_type, str) or computer_type not in COMPUTER_TYPES
        ):
            raise ValidationError("Неизвестный тип компьютера")
        if status is not None and status not in ("Доступен", "Занят"):
            raise ValidationError("Неизвестный статус компьютера")

        result = []

        for computer in self._computers.list():
            if computer_type is not None and computer.type != computer_type:
                continue
            if status is not None and computer.status != status:
                continue

            result.append(computer)
        return result

    def get_booking(self, booking_id):
        booking = self._bookings.get(booking_id)
        if booking is None:
            raise NotFoundError("Бронирование не найдено")
        return booking

    def filter_bookings(self, status=None, computer_id=None, include_computer=False):
        if status is not None and status not in ("Активно", "Завершено", "Отменено"):
            raise ValidationError("Неизвестный статус бронирования")

        if include_computer:
            return [
                {**vars(booking), "computer": computer}
                for booking, computer in self._bookings.list_with_computers(status, computer_id)
            ]
        return self._bookings.list_filtered(status, computer_id)

    @atomic_operation
    def update_computer(self, computer_id, name=None, computer_type=None):
        computer = self.get_computer(computer_id)

        if name is not None:
            validate_name(name, "Имя компьютера")

        if computer_type is not None:
            if computer.status == "Занят":
                raise ValidationError("Нельзя менять тип занятого компьютера")
            computer.set_type(computer_type)

        if name is not None:
            computer.name = name

        self._computers.save(computer)
        return computer

    @atomic_operation
    def update_booking(self, booking_id, customer_name=None, hours=None):
        booking = self.get_booking(booking_id)

        if booking.status != "Активно":
            raise ValidationError("Можно менять только активное бронирование")

        if customer_name is not None:
            validate_name(customer_name, "Имя пользователя")
        if hours is not None:
            computer = self.get_computer(booking.computer_id)
            validate_hours(hours, computer)
            booking.hours = hours
            booking.total_price = hours * computer.hourly_price
        if customer_name is not None:
            booking.customer_name = customer_name

        self._bookings.save(booking)
        return booking

    @atomic_operation
    def delete_booking(self, booking_id):
        booking = self.get_booking(booking_id)

        if booking.status == "Активно":
            computer = self.get_computer(booking.computer_id)
            computer.status = "Доступен"
            self._computers.save(computer)

        self._bookings.delete(booking_id)

    @atomic_operation
    def delete_computer(self, computer_id):
        computer = self.get_computer(computer_id)

        if computer.status == "Занят":
            raise ValidationError("Нельзя удалить занятый компьютер")

        if self._bookings.list_filtered(computer_id=computer_id):
            raise ValidationError("Сначала удалите связанные бронирования")

        self._computers.delete(computer_id)
