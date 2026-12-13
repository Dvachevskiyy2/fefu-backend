COMPUTER_TYPES = {
    "Стандарт": {"hourly_price": 100, "max_hours": 6},
    "Игровой": {"hourly_price": 200, "max_hours": 12}
}


class ValidationError(ValueError):
    pass


class Computer:
    def __init__(self, computer_id, name, computer_type):
        self.id = computer_id
        self.name = name
        self.status = "Доступен"
        self.set_type(computer_type)

    def set_type(self, computer_type):
        if not isinstance(computer_type, str) or computer_type not in COMPUTER_TYPES:
            raise ValidationError("Неизвестный тип компьютера")

        rules = COMPUTER_TYPES[computer_type]
        self.type = computer_type
        self.hourly_price = rules["hourly_price"]
        self.max_hours = rules["max_hours"]


class Booking:
    def __init__(self, booking_id, computer_id, customer_name, hours, total_price=0):
        self.id = booking_id
        self.computer_id = computer_id
        self.customer_name = customer_name
        self.hours = hours
        self.total_price = total_price
        self.transfer_count = 0
        self.status = "Активно"
