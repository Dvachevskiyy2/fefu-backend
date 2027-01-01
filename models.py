from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Tariff:
    type: str
    hourly_price: int | None
    max_hours: int | None


COMPUTER_TYPES = {
    "Стандарт": Tariff("Стандарт", 100, 6),
    "Игровой": Tariff("Игровой", 200, 12),
}


class ValidationError(ValueError):
    pass


def validate_computer_type(computer_type):
    if not isinstance(computer_type, str) or computer_type not in COMPUTER_TYPES:
        raise ValidationError("Неизвестный тип компьютера")


@dataclass(frozen=True, slots=True)
class Actor:
    id: int
    is_admin: bool = False


@dataclass(frozen=True, slots=True)
class Computer:
    id: int
    name: str
    type: str
    status: str = "Доступен"

    @property
    def tariff(self):
        return COMPUTER_TYPES[self.type]

    @property
    def hourly_price(self):
        return self.tariff.hourly_price

    @property
    def max_hours(self):
        return self.tariff.max_hours


@dataclass(frozen=True, slots=True)
class Booking:
    id: int
    computer_id: int
    customer_name: str
    hours: int
    total_price: int
    owner_id: int
    tariff: Tariff
    needs_assignment: bool = False
    transfer_count: int = 0
    status: str = "Активно"
