from django.conf import settings
from django.db import models
from django.db.models import Q


class ComputerRecord(models.Model):
    name = models.TextField()
    type = models.CharField(max_length=16)
    status = models.CharField(max_length=16, default="Доступен")

    class Meta:
        db_table = "computers"
        constraints = [
            models.CheckConstraint(
                condition=Q(type__in=("Стандарт", "Игровой")),
                name="computer_type_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=("Доступен", "Занят")),
                name="computer_status_valid",
            ),
        ]


class BookingRecord(models.Model):
    computer = models.ForeignKey(ComputerRecord, on_delete=models.PROTECT, related_name="bookings")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="bookings")
    needs_assignment = models.BooleanField(default=False)
    customer_name = models.TextField()
    hours = models.PositiveIntegerField()
    total_price = models.PositiveIntegerField()
    tariff_type = models.CharField(max_length=16)
    hourly_price = models.PositiveIntegerField()
    max_hours = models.PositiveIntegerField()
    transfer_count = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=16, default="Активно")

    class Meta:
        db_table = "bookings"
        constraints = [
            models.CheckConstraint(condition=Q(hours__gt=0), name="booking_hours_positive"),
            models.CheckConstraint(
                condition=Q(status__in=("Активно", "Завершено", "Отменено")),
                name="booking_status_valid",
            ),
            models.UniqueConstraint(
                fields=["computer"],
                condition=Q(status="Активно"),
                name="one_active_booking_per_computer",
            ),
        ]
