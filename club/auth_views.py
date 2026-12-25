from django.contrib import auth
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache

from .views import (
    RequestError, endpoint, method_not_allowed, read_fields, require_empty_body, require_no_query,
)

User = auth.get_user_model()


class ApiLoginRequiredMiddleware(LoginRequiredMiddleware):
    def handle_no_permission(self, request, view_func):
        return JsonResponse({"error": "Требуется вход в систему"}, status=401)


def csrf_failure(request, reason=""):
    return JsonResponse({"error": "Не пройдена проверка CSRF"}, status=403)


def user_data(user):
    return {
        "id": user.pk,
        "username": user.username,
        "role": "admin" if user.is_superuser else "user",
    }


def credentials(request):
    data = read_fields(request, {"username", "password"})
    for value in data.values():
        if not isinstance(value, str) or not value.strip() or "\x00" in value:
            raise RequestError(400, "Введите логин и пароль")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as error:
            raise RequestError(400, "Недопустимые символы в логине или пароле") from error

    field = User._meta.get_field("username")
    if len(data["username"]) > field.max_length:
        raise RequestError(400, "Слишком длинный логин")
    username = User.normalize_username(data["username"])
    try:
        field.clean(username, None)
    except ValidationError as error:
        raise RequestError(400, "Некорректный логин") from error
    return username, data["password"]


@login_not_required
@never_cache
@endpoint
def csrf(request):
    if request.method != "GET":
        return method_not_allowed("GET")
    require_no_query(request)
    return JsonResponse({"csrfToken": get_token(request)})


@login_not_required
@endpoint
def register(request):
    if request.method != "POST":
        return method_not_allowed("POST")
    username, password = credentials(request)
    try:
        validate_password(password, user=User(username=username))
    except ValidationError as error:
        raise RequestError(400, " ".join(error.messages)) from error

    try:
        with transaction.atomic():
            user = User.objects.create_user(username=username, password=password)
    except IntegrityError as error:
        if User.objects.filter(username=username).exists():
            raise RequestError(409, "Логин уже занят") from error
        raise
    return JsonResponse(user_data(user), status=201)


@login_not_required
@never_cache
@endpoint
def login(request):
    if request.method != "POST":
        return method_not_allowed("POST")
    username, password = credentials(request)
    user = auth.authenticate(request, username=username, password=password)
    if user is None:
        raise RequestError(401, "Неверный логин или пароль")
    auth.login(request, user)
    return JsonResponse(user_data(user))


@endpoint
def logout(request):
    if request.method != "POST":
        return method_not_allowed("POST")
    require_empty_body(request)
    auth.logout(request)
    return JsonResponse({"message": "Вы вышли из системы"})


@never_cache
@endpoint
def me(request):
    if request.method != "GET":
        return method_not_allowed("GET")
    require_no_query(request)
    return JsonResponse(user_data(request.user))
