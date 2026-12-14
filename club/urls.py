from django.urls import path

from models import Booking, Computer
from repository import InMemoryRepository
from service import GameClubService

from . import views

service = GameClubService(InMemoryRepository(Computer), InMemoryRepository(Booking))
api = views.GameClubViews(service)

urlpatterns = [
    path("computers", api.computers),
    path("computers/<str:item_id>", api.computer),
    path("bookings", api.bookings),
    path("bookings/<str:item_id>", api.booking),
    path("bookings/<str:item_id>/complete", api.booking_action, {"action": "complete"}),
    path("bookings/<str:item_id>/cancel", api.booking_action, {"action": "cancel"}),
]

handler400 = views.bad_request
handler404 = views.route_not_found
