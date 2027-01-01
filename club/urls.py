from django.db import transaction
from django.urls import path

from models import Actor
from service import GameClubService

from . import auth_views, views
from .storage import BookingRepository, ComputerRepository


def service_for(user):
    actor = Actor(user.pk, is_admin=user.is_superuser)
    return GameClubService(ComputerRepository(), BookingRepository(), transaction.atomic, actor)


api = views.GameClubViews(service_for)

urlpatterns = [
    path("auth/csrf", auth_views.csrf),
    path("auth/register", auth_views.register),
    path("auth/login", auth_views.login, name="login"),
    path("auth/logout", auth_views.logout),
    path("auth/me", auth_views.me),
    path("computers", api.computers),
    path("computers/<str:item_id>", api.computer),
    path("bookings", api.bookings),
    path("bookings/<str:item_id>", api.booking),
    path("bookings/<str:item_id>/complete", api.booking_action, {"action": "complete"}),
    path("bookings/<str:item_id>/cancel", api.booking_action, {"action": "cancel"}),
    path("bookings/<str:item_id>/move", api.move_booking),
    path("bookings/<str:item_id>/assign", api.assign_booking),
]

handler400 = views.bad_request
handler404 = views.route_not_found
handler500 = views.server_error
