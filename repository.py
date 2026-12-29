class InMemoryRepository:
    def __init__(self, model):
        self._model = model
        self._items = {}
        self._next_id = 1

    def create(self, *fields):
        item = self._model(self._next_id, *fields)
        self._items[item.id] = item
        self._next_id += 1
        return item

    def get(self, item_id, *, for_update=False):
        return self._items.get(item_id)

    def list(self):
        return list(self._items.values())

    def save(self, item):
        self._items[item.id] = item

    def delete(self, item_id):
        del self._items[item_id]


class InMemoryComputerRepository(InMemoryRepository):
    def list_filtered(self, computer_type=None, status=None):
        return [
            computer
            for computer in self.list()
            if (computer_type is None or computer.type == computer_type)
            and (status is None or computer.status == status)
        ]


class InMemoryBookingRepository(InMemoryRepository):
    def __init__(self, model, computers, active_user_ids=()):
        super().__init__(model)
        self._computers = computers
        self._active_user_ids = active_user_ids

    def active_owner_exists(self, owner_id):
        return owner_id in self._active_user_ids

    def get(self, item_id, owner_id=None, *, for_update=False):
        booking = super().get(item_id, for_update=for_update)
        if booking is not None and owner_id is not None and booking.owner_id != owner_id:
            return None
        return booking

    def list_filtered(self, status=None, computer_id=None, owner_id=None):
        return [
            booking
            for booking in self.list()
            if (status is None or booking.status == status)
            and (computer_id is None or booking.computer_id == computer_id)
            and (owner_id is None or booking.owner_id == owner_id)
        ]

    def list_with_computers(self, status=None, computer_id=None, owner_id=None):
        return [
            (booking, self._computers.get(booking.computer_id))
            for booking in self.list_filtered(status, computer_id, owner_id)
        ]

    def exists_for_computer(self, computer_id):
        return any(booking.computer_id == computer_id for booking in self.list())
