from dataclasses import replace
from functools import wraps

from models import ValidationError, validate_computer_type


class NotFoundError(ValueError):
    pass


class ForbiddenError(PermissionError):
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


def validate_id(item_id):
    if type(item_id) is not int or item_id <= 0:
        raise ValidationError("ID должен быть положительным целым числом")


def validate_hours(hours, tariff):
    if type(hours) is not int or hours <= 0:
        raise ValidationError("Количество часов должно быть положительным целым числом")
    if tariff.max_hours is None or tariff.hourly_price is None:
        raise ValidationError("Нельзя изменить длительность бронирования с неизвестным тарифом")
    if hours > tariff.max_hours:
        raise ValidationError(f"Для типа «{tariff.type}» максимум {tariff.max_hours} ч.")


class GameClubService:
    def __init__(self, computers, bookings, transaction, actor):
        validate_id(actor.id)
        self._actor = actor
        self._computers = computers
        self._bookings = bookings
        self._transaction = transaction

    def _require_admin(self):
        if not self._actor.is_admin:
            raise ForbiddenError("Недостаточно прав")

    def _booking_filter(self):
        return {} if self._actor.is_admin else {"owner_id": self._actor.id}

    @atomic_operation
    def create_computer(self, name, computer_type):
        self._require_admin()
        validate_name(name, "Имя компьютера")
        validate_computer_type(computer_type)
        return self._computers.create(name, computer_type)

    @atomic_operation
    def create_booking(self, computer_id, customer_name, hours):
        computer = self.get_computer(computer_id, for_update=True)

        if computer.status != "Доступен":
            raise ValidationError("Компьютер уже занят")

        validate_name(customer_name, "Имя пользователя")

        tariff = computer.tariff
        validate_hours(hours, tariff)
        booking = self._bookings.create(
            computer_id, customer_name, hours, hours * tariff.hourly_price, self._actor.id, tariff
        )
        self._computers.save(replace(computer, status="Занят"))
        return booking

    @atomic_operation
    def assign_booking(self, booking_id, user_id):
        self._require_admin()
        validate_id(user_id)
        booking = self.get_booking(booking_id, for_update=True)
        if not booking.needs_assignment:
            raise ValidationError("У бронирования уже есть владелец")
        if not self._bookings.active_owner_exists(user_id):
            raise NotFoundError("Пользователь не найден")

        booking = replace(booking, owner_id=user_id, needs_assignment=False)
        self._bookings.save(booking)
        return booking

    @atomic_operation
    def move_booking(self, booking_id, computer_id):
        validate_id(computer_id)
        booking = self.get_booking(booking_id, for_update=True)
        if booking.status != "Активно":
            raise ValidationError("Переносить можно только активное бронирование")
        if booking.computer_id == computer_id:
            raise ValidationError("Бронирование уже относится к этому компьютеру")

        # Во всех переносах блокируем компьютеры в одном порядке.
        computers = {
            item_id: self.get_computer(item_id, for_update=True)
            for item_id in sorted((booking.computer_id, computer_id))
        }
        previous = computers[booking.computer_id]
        target = computers[computer_id]
        if target.status != "Доступен":
            raise ValidationError("Компьютер уже занят")
        validate_hours(booking.hours, target.tariff)

        booking = replace(
            booking,
            computer_id=target.id,
            tariff=target.tariff,
            total_price=booking.hours * target.hourly_price,
            transfer_count=booking.transfer_count + 1,
        )
        self._computers.save(replace(previous, status="Доступен"))
        self._computers.save(replace(target, status="Занят"))
        self._bookings.save(booking)
        return booking

    def complete_booking(self, booking_id):
        return self._finish_booking(booking_id, "Завершено")

    def cancel_booking(self, booking_id):
        return self._finish_booking(booking_id, "Отменено")

    @atomic_operation
    def _finish_booking(self, booking_id, status):
        booking = self.get_booking(booking_id, for_update=True)
        if booking.status != "Активно":
            raise ValidationError("Бронирование уже не активно")

        computer = self.get_computer(booking.computer_id, for_update=True)
        booking = replace(booking, status=status)
        self._bookings.save(booking)
        self._computers.save(replace(computer, status="Доступен"))
        return booking

    def get_computer(self, computer_id, *, for_update=False):
        validate_id(computer_id)
        computer = self._computers.get(computer_id, for_update=for_update)
        if computer is None:
            raise NotFoundError("Компьютер не найден")
        return computer

    def filter_computers(self, computer_type=None, status=None):
        if computer_type is not None:
            validate_computer_type(computer_type)
        if status is not None and status not in ("Доступен", "Занят"):
            raise ValidationError("Неизвестный статус компьютера")

        return self._computers.list_filtered(computer_type, status)

    def get_booking(self, booking_id, *, for_update=False):
        validate_id(booking_id)
        booking = self._bookings.get(booking_id, for_update=for_update, **self._booking_filter())
        if booking is None:
            raise NotFoundError("Бронирование не найдено")
        return booking

    def filter_bookings(self, status=None, computer_id=None, include_computer=False):
        if computer_id is not None:
            validate_id(computer_id)
        if status is not None and status not in ("Активно", "Завершено", "Отменено"):
            raise ValidationError("Неизвестный статус бронирования")

        if include_computer:
            return self._bookings.list_with_computers(status, computer_id, **self._booking_filter())
        return self._bookings.list_filtered(status, computer_id, **self._booking_filter())

    @atomic_operation
    def update_computer(self, computer_id, name=None, computer_type=None):
        self._require_admin()
        computer = self.get_computer(computer_id, for_update=True)

        if name is not None:
            validate_name(name, "Имя компьютера")

        if computer_type is not None:
            validate_computer_type(computer_type)
            if computer.status == "Занят" and computer_type != computer.type:
                raise ValidationError("Нельзя менять тип занятого компьютера")

        computer = replace(
            computer,
            name=computer.name if name is None else name,
            type=computer.type if computer_type is None else computer_type,
        )

        self._computers.save(computer)
        return computer

    @atomic_operation
    def update_booking(self, booking_id, customer_name=None, hours=None):
        booking = self.get_booking(booking_id, for_update=True)

        if booking.status != "Активно":
            raise ValidationError("Можно менять только активное бронирование")

        if customer_name is not None:
            validate_name(customer_name, "Имя пользователя")
            booking = replace(booking, customer_name=customer_name)
        if hours is not None and (type(hours) is not int or hours != booking.hours):
            validate_hours(hours, booking.tariff)
            booking = replace(booking, hours=hours, total_price=hours * booking.tariff.hourly_price)

        self._bookings.save(booking)
        return booking

    @atomic_operation
    def delete_booking(self, booking_id):
        booking = self.get_booking(booking_id, for_update=True)

        if booking.status == "Активно":
            computer = self.get_computer(booking.computer_id, for_update=True)
            self._computers.save(replace(computer, status="Доступен"))

        self._bookings.delete(booking_id)

    @atomic_operation
    def delete_computer(self, computer_id):
        self._require_admin()
        computer = self.get_computer(computer_id, for_update=True)

        if computer.status == "Занят":
            raise ValidationError("Нельзя удалить занятый компьютер")

        if self._bookings.exists_for_computer(computer_id):
            raise ValidationError("Сначала удалите связанные бронирования")

        self._computers.delete(computer_id)
