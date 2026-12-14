from dataclasses import replace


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

    def get(self, item_id):
        return self._items.get(item_id)

    def list(self):
        return list(self._items.values())

    def update(self, item_id, **changes):
        item = replace(self._items[item_id], **changes)
        self._items[item_id] = item
        return item

    def delete(self, item_id):
        del self._items[item_id]
