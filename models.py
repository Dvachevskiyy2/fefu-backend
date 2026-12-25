from dataclasses import dataclass


COMPUTER_TYPES = {
    "Стандарт": {"hourly_price": 100, "max_hours": 6},
    "Игровой": {"hourly_price": 200, "max_hours": 12}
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
    def hourly_price(self):
        return COMPUTER_TYPES[self.type]["hourly_price"]

    @property
    def max_hours(self):
        return COMPUTER_TYPES[self.type]["max_hours"]


@dataclass(frozen=True, slots=True)
class Booking:
    id: int
    computer_id: int
    customer_name: str
    hours: int
    total_price: int
    owner_id: int
    needs_assignment: bool = False
    transfer_count: int = 0
    status: str = "Активно"
