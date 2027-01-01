from django.db import migrations, models
from django.db.models.functions import Cast


def restore_tariffs(apps, schema_editor):
    bookings = apps.get_model("club", "BookingRecord").objects.using(schema_editor.connection.alias)
    # Тип компьютера мог измениться после завершения брони.
    for kind, price, limit in (("Стандарт", 100, 6), ("Игровой", 200, 12)):
        bookings.filter(hours__lte=limit, total_price=Cast("hours", models.BigIntegerField()) * price).update(
            tariff_type=kind, hourly_price=price, max_hours=limit
        )
    # В схеме 0006 все три поля обязательны. В 0007 неизвестные значения станут NULL.
    bookings.filter(tariff_type__isnull=True).update(tariff_type="Архивный", hourly_price=0, max_hours=0)


class Migration(migrations.Migration):
    dependencies = [("club", "0005_require_booking_owner")]
    operations = [
        migrations.AddField(
            model_name="bookingrecord", name="tariff_type", field=models.CharField(max_length=16, null=True)
        ),
        migrations.AddField(
            model_name="bookingrecord", name="hourly_price", field=models.PositiveIntegerField(null=True)
        ),
        migrations.AddField(
            model_name="bookingrecord", name="max_hours", field=models.PositiveIntegerField(null=True)
        ),
        migrations.RunPython(restore_tariffs, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="bookingrecord", name="tariff_type", field=models.CharField(max_length=16)
        ),
        migrations.AlterField(
            model_name="bookingrecord", name="hourly_price", field=models.PositiveIntegerField()
        ),
        migrations.AlterField(
            model_name="bookingrecord", name="max_hours", field=models.PositiveIntegerField()
        ),
    ]
