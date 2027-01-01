from django.contrib.auth import get_user_model

from models import Booking, Computer, Tariff

from .models import BookingRecord, ComputerRecord


class DatabaseRepository:
    def get(self, item_id, *, for_update=False, **filters):
        rows = self.table.objects.filter(pk=item_id, **filters)
        if for_update:
            rows = rows.select_for_update()
        row = rows.first()
        return None if row is None else self.to_domain(row)

    def delete(self, item_id):
        self.table.objects.filter(pk=item_id).delete()


class ComputerRepository(DatabaseRepository):
    table = ComputerRecord

    @staticmethod
    def to_domain(row):
        return Computer(row.pk, row.name, row.type, row.status)

    def create(self, name, computer_type):
        return self.to_domain(self.table.objects.create(name=name, type=computer_type))

    def list_filtered(self, computer_type=None, status=None):
        rows = self.table.objects.order_by("pk")
        if computer_type is not None:
            rows = rows.filter(type=computer_type)
        if status is not None:
            rows = rows.filter(status=status)
        return [self.to_domain(row) for row in rows]

    def save(self, computer):
        self.table.objects.filter(pk=computer.id).update(
            name=computer.name, type=computer.type, status=computer.status
        )


class BookingRepository(DatabaseRepository):
    table = BookingRecord

    @staticmethod
    def to_domain(row):
        return Booking(
            row.pk, row.computer_id, row.customer_name, row.hours, row.total_price,
            owner_id=row.owner_id, needs_assignment=row.needs_assignment,
            tariff=Tariff(row.tariff_type, row.hourly_price, row.max_hours),
            transfer_count=row.transfer_count, status=row.status,
        )

    def create(self, computer_id, customer_name, hours, total_price, owner_id, tariff):
        row = self.table.objects.create(
            computer_id=computer_id, customer_name=customer_name, hours=hours,
            total_price=total_price, owner_id=owner_id,
            tariff_type=tariff.type, hourly_price=tariff.hourly_price, max_hours=tariff.max_hours,
        )
        return self.to_domain(row)

    def save(self, booking):
        self.table.objects.filter(pk=booking.id).update(
            computer_id=booking.computer_id,
            owner_id=booking.owner_id,
            needs_assignment=booking.needs_assignment,
            customer_name=booking.customer_name,
            hours=booking.hours,
            total_price=booking.total_price,
            tariff_type=booking.tariff.type,
            hourly_price=booking.tariff.hourly_price,
            max_hours=booking.tariff.max_hours,
            transfer_count=booking.transfer_count,
            status=booking.status,
        )

    def active_owner_exists(self, owner_id):
        users = get_user_model().objects.select_for_update()
        return users.filter(pk=owner_id, is_active=True).exists()

    def _filtered_rows(self, status, computer_id, owner_id):
        rows = self.table.objects.order_by("pk")
        if owner_id is not None:
            rows = rows.filter(owner_id=owner_id)
        if status is not None:
            rows = rows.filter(status=status)
        if computer_id is not None:
            rows = rows.filter(computer_id=computer_id)
        return rows

    def list_filtered(self, status=None, computer_id=None, owner_id=None):
        rows = self._filtered_rows(status, computer_id, owner_id)
        return [self.to_domain(row) for row in rows]

    def exists_for_computer(self, computer_id):
        return self.table.objects.filter(computer_id=computer_id).exists()

    def list_with_computers(self, status=None, computer_id=None, owner_id=None):
        rows = self._filtered_rows(status, computer_id, owner_id).select_related("computer")
        return [(self.to_domain(row), ComputerRepository.to_domain(row.computer)) for row in rows]
