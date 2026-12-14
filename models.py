from dataclasses import dataclass


COMPUTER_TYPES = {
    "Стандарт": {"hourly_price": 100, "max_hours": 6},
    "Игровой": {"hourly_price": 200, "max_hours": 12}
}


class ValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Computer:
    id: int
    name: str
    type: str
    status: str = "Доступен"

    def __post_init__(self):
        if not isinstance(self.type, str) or self.type not in COMPUTER_TYPES:
            raise ValidationError("Неизвестный тип компьютера")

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
    status: str = "Активно"
