from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.contrib.sessions.backends.base import UpdateError
from django.contrib.sessions.exceptions import SessionInterrupted
from django.contrib.sessions.middleware import SessionMiddleware
from django.db import InterfaceError, OperationalError, transaction
from django.http import JsonResponse
from django.urls import reverse

from .views import database_unavailable


class ApiLoginRequiredMiddleware(LoginRequiredMiddleware):
    def process_view(self, request, view_func, view_args, view_kwargs):
        try:
            return super().process_view(request, view_func, view_args, view_kwargs)
        except (OperationalError, InterfaceError):
            return database_unavailable()

    def handle_no_permission(self, request, view_func):
        return JsonResponse({"error": "Требуется вход в систему"}, status=401)


class ApiSessionMiddleware(SessionMiddleware):
    async_capable = False

    def __call__(self, request):
        try:
            if request.method != "POST" or request.path != reverse("login"):
                return super().__call__(request)

            # Django обновляет last_login в обработчике входа, а сессию сохраняет позже.
            with transaction.atomic():
                response = super().__call__(request)
                if response.status_code >= 400:
                    transaction.set_rollback(True)
                return response
        except (OperationalError, InterfaceError):
            return database_unavailable()
        except SessionInterrupted as error:
            # Django также прерывает сохранение при выходе из другой вкладки.
            cause = error.__context__
            if isinstance(cause, UpdateError):
                cause = cause.__context__
            if isinstance(cause, (OperationalError, InterfaceError)):
                return database_unavailable()
            raise
