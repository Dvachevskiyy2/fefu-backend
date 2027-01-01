from uuid import uuid4

from django.contrib.auth.hashers import make_password
from django.db import migrations


def transfer_old_bookings(apps, schema_editor):
    alias = schema_editor.connection.alias
    Booking = apps.get_model("club", "BookingRecord")
    User = apps.get_model("auth", "User")
    bookings = Booking.objects.using(alias).filter(owner__isnull=True)
    if not bookings.exists():
        return

    # Имя клиента в старой брони не доказывает принадлежность аккаунту.
    owner = User.objects.using(alias).create(
        username="legacy_" + uuid4().hex[:20],
        password=make_password(None),
        is_active=False,
    )
    bookings.update(owner_id=owner.pk, needs_assignment=True)


class Migration(migrations.Migration):
    dependencies = [("club", "0003_booking_owner")]
    operations = [migrations.RunPython(transfer_old_bookings, migrations.RunPython.noop)]
