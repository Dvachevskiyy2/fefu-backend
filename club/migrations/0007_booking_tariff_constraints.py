from django.db import migrations, models
from django.db.models import F, Q
from django.db.models.functions import Cast


known_tariff = (
    Q(hourly_price__isnull=False, max_hours__isnull=False)
    & (
        Q(tariff_type="Стандарт", hourly_price=100, max_hours=6)
        | Q(tariff_type="Игровой", hourly_price=200, max_hours=12)
    )
    & Q(hours__lte=F("max_hours"))
    & Q(total_price=Cast("hours", models.BigIntegerField()) * F("hourly_price"))
)


def mark_unknown_tariffs(apps, schema_editor):
    bookings = apps.get_model("club", "BookingRecord").objects.using(schema_editor.connection.alias)
    # Учитываем и базы, в которых 0006 уже была применена до появления ограничений.
    bookings.exclude(known_tariff).update(tariff_type="Архивный", hourly_price=None, max_hours=None)


def restore_required_fields(apps, schema_editor):
    bookings = apps.get_model("club", "BookingRecord").objects.using(schema_editor.connection.alias)
    bookings.filter(tariff_type="Архивный").update(hourly_price=0, max_hours=0)


class Migration(migrations.Migration):
    dependencies = [("club", "0006_booking_tariff")]
    operations = [
        migrations.AlterField(
            model_name="bookingrecord", name="hourly_price", field=models.PositiveIntegerField(null=True)
        ),
        migrations.AlterField(
            model_name="bookingrecord", name="max_hours", field=models.PositiveIntegerField(null=True)
        ),
        migrations.RunPython(mark_unknown_tariffs, restore_required_fields),
        migrations.AddConstraint(
            model_name="bookingrecord",
            constraint=models.CheckConstraint(
                condition=(
                    Q(tariff_type="Архивный", hourly_price__isnull=True, max_hours__isnull=True)
                    | known_tariff
                ),
                name="booking_tariff_valid",
            ),
        ),
    ]
