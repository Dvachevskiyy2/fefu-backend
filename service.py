from functools import wraps
from threading import RLock

from models import COMPUTER_TYPES, ValidationError


class NotFoundError(ValueError):
    pass


def validate_id(item_id):
    if type(item_id) is not int or item_id <= 0:
        raise ValidationError("ID должен быть положительным целым числом")


def validate_hours(hours, computer):
    if type(hours) is not int or hours <= 0:
        raise ValidationError("Количество часов должно быть положительным целым числом")
    if hours > computer.max_hours:
        raise ValidationError(f"Для типа «{computer.type}» максимум {computer.max_hours} ч.")


def synchronized(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapped


class GameClubService:
    def __init__(self, computers, bookings):
        self._computers = computers
        self._bookings = bookings
        # Изменяющие операции вызывают get_computer и get_booking под той же блокировкой.
        self._lock = RLock()

    @synchronized
    def create_computer(self, name, computer_type):
        if not isinstance(name, str) or not name.strip():
            raise ValidationError("Имя компьютера должно быть непустой строкой")
        return self._computers.create(name, computer_type)

    @synchronized
    def create_booking(self, computer_id, customer_name, hours):
        computer = self.get_computer(computer_id)

        if computer.status != "Доступен":
            raise ValidationError("Компьютер уже занят")

        if not isinstance(customer_name, str) or not customer_name.strip():
            raise ValidationError("Имя пользователя должно быть непустой строкой")

        validate_hours(hours, computer)

        total_price = hours * computer.hourly_price
        booking = self._bookings.create(computer_id, customer_name, hours, total_price)
        self._computers.update(computer_id, status="Занят")
        return booking

    def complete_booking(self, booking_id):
        return self._finish_booking(booking_id, "Завершено")

    def cancel_booking(self, booking_id):
        return self._finish_booking(booking_id, "Отменено")

    @synchronized
    def _finish_booking(self, booking_id, status):
        booking = self.get_booking(booking_id)
        if booking.status != "Активно":
            raise ValidationError("Бронирование уже не активно")

        self._computers.update(booking.computer_id, status="Доступен")
        return self._bookings.update(booking_id, status=status)

    @synchronized
    def get_computer(self, computer_id):
        validate_id(computer_id)
        computer = self._computers.get(computer_id)
        if computer is None:
            raise NotFoundError("Компьютер не найден")
        return computer

    @synchronized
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

    @synchronized
    def get_booking(self, booking_id):
        validate_id(booking_id)
        booking = self._bookings.get(booking_id)
        if booking is None:
            raise NotFoundError("Бронирование не найдено")
        return booking

    @synchronized
    def filter_bookings(self, status=None, computer_id=None):
        if computer_id is not None:
            validate_id(computer_id)
        if status is not None and status not in ("Активно", "Завершено", "Отменено"):
            raise ValidationError("Неизвестный статус бронирования")

        result = []
        for booking in self._bookings.list():
            if status is not None and booking.status != status:
                continue

            if computer_id is not None and booking.computer_id != computer_id:
                continue
            result.append(booking)
        return result

    @synchronized
    def update_computer(self, computer_id, name=None, computer_type=None):
        computer = self.get_computer(computer_id)

        if name is not None and (not isinstance(name, str) or not name.strip()):
            raise ValidationError("Имя компьютера должно быть непустой строкой")

        if computer_type is not None and computer.status == "Занят":
            raise ValidationError("Нельзя менять тип занятого компьютера")

        return self._computers.update(
            computer_id,
            name=computer.name if name is None else name,
            type=computer.type if computer_type is None else computer_type,
        )

    @synchronized
    def update_booking(self, booking_id, customer_name=None, hours=None):
        booking = self.get_booking(booking_id)

        if booking.status != "Активно":
            raise ValidationError("Можно менять только активное бронирование")

        if customer_name is not None and (
            not isinstance(customer_name, str) or not customer_name.strip()
        ):
            raise ValidationError("Имя пользователя должно быть непустой строкой")
        total_price = booking.total_price
        if hours is not None:
            computer = self.get_computer(booking.computer_id)
            validate_hours(hours, computer)
            total_price = hours * computer.hourly_price

        return self._bookings.update(
            booking_id,
            customer_name=booking.customer_name if customer_name is None else customer_name,
            hours=booking.hours if hours is None else hours,
            total_price=total_price,
        )

    @synchronized
    def delete_booking(self, booking_id):
        booking = self.get_booking(booking_id)

        if booking.status == "Активно":
            self._computers.update(booking.computer_id, status="Доступен")

        self._bookings.delete(booking_id)

    @synchronized
    def delete_computer(self, computer_id):
        computer = self.get_computer(computer_id)

        if computer.status == "Занят":
            raise ValidationError("Нельзя удалить занятый компьютер")

        for booking in self._bookings.list():
            if booking.computer_id == computer_id:
                raise ValidationError("Сначала удалите связанные бронирования")

        self._computers.delete(computer_id)
