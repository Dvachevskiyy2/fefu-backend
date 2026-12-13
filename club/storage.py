from django.db import connection

from models import Booking, Computer

from .models import BookingRecord, ComputerRecord


class DatabaseRepository:
    def get(self, item_id):
        rows = self.table.objects.all()
        if connection.in_atomic_block:
            rows = rows.select_for_update()
        row = rows.filter(pk=item_id).first()
        return None if row is None else self.to_domain(row)

    def list(self):
        return [self.to_domain(row) for row in self.table.objects.order_by("pk")]

    def delete(self, item_id):
        self.table.objects.filter(pk=item_id).delete()


class ComputerRepository(DatabaseRepository):
    table = ComputerRecord

    @staticmethod
    def to_domain(row):
        computer = Computer(row.pk, row.name, row.type)
        computer.status = row.status
        return computer

    def create(self, name, computer_type):
        computer = Computer(None, name, computer_type)
        row = self.table.objects.create(name=computer.name, type=computer.type, status=computer.status)
        computer.id = row.pk
        return computer

    def save(self, computer):
        self.table.objects.filter(pk=computer.id).update(
            name=computer.name, type=computer.type, status=computer.status
        )


class BookingRepository(DatabaseRepository):
    table = BookingRecord

    @staticmethod
    def to_domain(row):
        booking = Booking(row.pk, row.computer_id, row.customer_name, row.hours, row.total_price)
        booking.status = row.status
        booking.transfer_count = row.transfer_count
        return booking

    def create(self, computer_id, customer_name, hours, total_price):
        row = self.table.objects.create(
            computer_id=computer_id, customer_name=customer_name, hours=hours, total_price=total_price
        )
        return self.to_domain(row)

    def save(self, booking):
        self.table.objects.filter(pk=booking.id).update(
            computer_id=booking.computer_id,
            customer_name=booking.customer_name,
            hours=booking.hours,
            total_price=booking.total_price,
            transfer_count=booking.transfer_count,
            status=booking.status,
        )

    def _filtered_rows(self, status, computer_id):
        rows = self.table.objects.order_by("pk")
        if status is not None:
            rows = rows.filter(status=status)
        if computer_id is not None:
            rows = rows.filter(computer_id=computer_id)
        return rows

    def list_filtered(self, status=None, computer_id=None):
        return [self.to_domain(row) for row in self._filtered_rows(status, computer_id)]

    def list_with_computers(self, status=None, computer_id=None):
        rows = self._filtered_rows(status, computer_id).select_related("computer")
        return [(self.to_domain(row), ComputerRepository.to_domain(row.computer)) for row in rows]
