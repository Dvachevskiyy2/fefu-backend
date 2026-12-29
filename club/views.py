import json
import re
from functools import wraps

from django.conf import settings
from django.db import IntegrityError, InterfaceError, OperationalError
from django.http import JsonResponse, UnreadablePostError

from models import Booking, Computer, ValidationError
from service import ForbiddenError, NotFoundError


class RequestError(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def database_unavailable():
    return JsonResponse({"error": "База данных временно недоступна"}, status=503)


def endpoint(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except RequestError as error:
            return JsonResponse({"error": str(error)}, status=error.status)
        except ForbiddenError as error:
            return JsonResponse({"error": str(error)}, status=403)
        except NotFoundError as error:
            return JsonResponse({"error": str(error)}, status=404)
        except ValidationError as error:
            return JsonResponse({"error": str(error)}, status=400)
        except IntegrityError:
            return JsonResponse({"error": "Изменение нарушает целостность данных"}, status=409)
        except (OperationalError, InterfaceError):
            return database_unavailable()

    return wrapped


def method_not_allowed(*methods):
    return JsonResponse(
        {"error": "Метод не поддерживается"},
        status=405,
        headers={"Allow": ", ".join(methods)},
    )


def parse_id(value):
    if not re.fullmatch(r"[0-9]+", value):
        raise RequestError(400, "ID должен содержать только цифры")
    try:
        item_id = int(value)
    except ValueError:
        item_id = 0

    if item_id <= 0:
        raise RequestError(400, "ID должен быть положительным целым числом")
    return item_id


def reject_json_constant(value):
    raise ValueError(f"Недопустимое значение JSON: {value}")


def unique_json_object(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Повторяющиеся поля JSON")
    return data


def require_no_query(request):
    if request.GET:
        raise RequestError(400, "Для этого запроса параметры URL не поддерживаются")


def get_body_size(request):
    if request.headers.get("Transfer-Encoding") is not None:
        raise RequestError(400, "Transfer-Encoding не поддерживается")

    length = request.META.get("CONTENT_LENGTH")
    if not length:
        return None
    if not re.fullmatch(r"[0-9]+", length):
        raise RequestError(400, "Некорректный Content-Length")

    size = length.lstrip("0") or "0"
    max_size = settings.DATA_UPLOAD_MAX_MEMORY_SIZE
    if len(size) > len(str(max_size)) or int(size) > max_size:
        raise RequestError(413, "Тело запроса слишком большое")
    return int(size)


def require_json_type(request):
    if (request.content_type or "").lower() != "application/json":
        raise RequestError(415, "Ожидается Content-Type: application/json")


def require_empty_body(request, *, allow_query=False):
    if not allow_query:
        require_no_query(request)
    if get_body_size(request):
        require_json_type(request)
        raise RequestError(400, "Для этого действия тело запроса должно быть пустым")


def read_json(request):
    body_size = get_body_size(request)
    if body_size is None:
        raise RequestError(411, "Требуется Content-Length")
    require_json_type(request)

    try:
        body = request.read(body_size)
    except UnreadablePostError as error:
        if isinstance(error.__cause__, TimeoutError):
            raise RequestError(408, "Не удалось вовремя получить тело запроса")
        raise RequestError(400, "Не удалось прочитать тело запроса")

    if len(body) != body_size:
        raise RequestError(400, "Тело запроса получено не полностью")
    try:
        data = json.loads(
            body.decode("utf-8"),
            parse_constant=reject_json_constant,
            object_pairs_hook=unique_json_object,
        )
    except (ValueError, RecursionError):
        raise RequestError(400, "Некорректный JSON")
    if not isinstance(data, dict):
        raise RequestError(400, "Тело запроса должно быть JSON-объектом")
    return data


def read_fields(request, fields):
    require_no_query(request)
    data = read_json(request)
    unknown = data.keys() - fields
    if unknown:
        raise RequestError(400, "Неизвестные поля: " + ", ".join(sorted(unknown)))
    if request.method == "POST":
        missing = fields - data.keys()
        if missing:
            raise RequestError(400, "Отсутствуют поля: " + ", ".join(sorted(missing)))
    elif not data:
        raise RequestError(400, "Укажите хотя бы одно поле для изменения")
    if any(value is None for value in data.values()):
        raise RequestError(400, "Значения полей не могут быть null")
    return data


def read_filters(request, allowed):
    require_empty_body(request, allow_query=True)
    params = request.GET
    if params.keys() - allowed or any(len(values) != 1 for _, values in params.lists()):
        raise RequestError(400, "Некорректные параметры фильтрации")
    return params


def serialize_resource(resource):
    if isinstance(resource, Computer):
        return {
            "id": resource.id,
            "name": resource.name,
            "type": resource.type,
            "status": resource.status,
            "hourly_price": resource.hourly_price,
            "max_hours": resource.max_hours,
        }
    if isinstance(resource, Booking):
        return {
            "id": resource.id,
            "computer_id": resource.computer_id,
            "owner_id": resource.owner_id,
            "needs_assignment": resource.needs_assignment,
            "customer_name": resource.customer_name,
            "hours": resource.hours,
            "total_price": resource.total_price,
            "tariff": {
                "type": resource.tariff.type,
                "hourly_price": resource.tariff.hourly_price,
                "max_hours": resource.tariff.max_hours,
            },
            "transfer_count": resource.transfer_count,
            "status": resource.status,
        }
    raise TypeError("Неизвестный тип ресурса")


class GameClubViews:
    def __init__(self, service_for):
        self.service_for = service_for

    def respond(self, operation, *args, status=200, message=None):
        data = operation(*args)
        if message is not None:
            data = {"message": message}
        return JsonResponse(
            data, safe=False, status=status, json_dumps_params={"default": serialize_resource}
        )

    @endpoint
    def computers(self, request):
        service = self.service_for(request.user)
        if request.method == "GET":
            params = read_filters(request, {"type", "status"})
            return self.respond(service.filter_computers, params.get("type"), params.get("status"))
        if request.method == "POST":
            data = read_fields(request, {"name", "type"})
            return self.respond(service.create_computer, data["name"], data["type"], status=201)
        return method_not_allowed("GET", "POST")

    @endpoint
    def computer(self, request, item_id):
        service = self.service_for(request.user)
        computer_id = parse_id(item_id)
        if request.method == "GET":
            require_empty_body(request)
            return self.respond(service.get_computer, computer_id)
        if request.method == "PATCH":
            data = read_fields(request, {"name", "type"})
            return self.respond(
                service.update_computer, computer_id, data.get("name"), data.get("type")
            )
        if request.method == "DELETE":
            require_empty_body(request)
            return self.respond(service.delete_computer, computer_id, message="Компьютер удален")
        return method_not_allowed("GET", "PATCH", "DELETE")

    @endpoint
    def bookings(self, request):
        service = self.service_for(request.user)
        if request.method == "GET":
            params = read_filters(request, {"status", "computer_id", "include"})
            computer_id = parse_id(params["computer_id"]) if "computer_id" in params else None
            include = params.get("include")
            if include not in (None, "computer"):
                raise RequestError(400, "Допустимое значение include: computer")
            status = params.get("status")
            if include == "computer":
                pairs = service.filter_bookings(status, computer_id, include_computer=True)
                return JsonResponse([
                    {**serialize_resource(booking), "computer": serialize_resource(computer)}
                    for booking, computer in pairs
                ], safe=False)
            return self.respond(service.filter_bookings, status, computer_id)
        if request.method == "POST":
            data = read_fields(request, {"computer_id", "customer_name", "hours"})
            return self.respond(
                service.create_booking,
                data["computer_id"],
                data["customer_name"],
                data["hours"],
                status=201,
            )
        return method_not_allowed("GET", "POST")

    @endpoint
    def booking(self, request, item_id):
        service = self.service_for(request.user)
        booking_id = parse_id(item_id)
        if request.method == "GET":
            require_empty_body(request)
            return self.respond(service.get_booking, booking_id)
        if request.method == "PATCH":
            data = read_fields(request, {"customer_name", "hours"})
            return self.respond(
                service.update_booking, booking_id, data.get("customer_name"), data.get("hours")
            )
        if request.method == "DELETE":
            require_empty_body(request)
            return self.respond(service.delete_booking, booking_id, message="Бронирование удалено")
        return method_not_allowed("GET", "PATCH", "DELETE")

    @endpoint
    def assign_booking(self, request, item_id):
        service = self.service_for(request.user)
        if request.method != "POST":
            return method_not_allowed("POST")
        booking_id = parse_id(item_id)
        data = read_fields(request, {"user_id"})
        return self.respond(service.assign_booking, booking_id, data["user_id"])

    @endpoint
    def move_booking(self, request, item_id):
        service = self.service_for(request.user)
        if request.method != "POST":
            return method_not_allowed("POST")
        booking_id = parse_id(item_id)
        data = read_fields(request, {"computer_id"})
        return self.respond(service.move_booking, booking_id, data["computer_id"])

    @endpoint
    def booking_action(self, request, item_id, action):
        service = self.service_for(request.user)
        if request.method != "POST":
            return method_not_allowed("POST")
        booking_id = parse_id(item_id)
        require_empty_body(request)
        operation = service.complete_booking if action == "complete" else service.cancel_booking
        return self.respond(operation, booking_id)


def bad_request(request, exception):
    return JsonResponse({"error": "Некорректный запрос"}, status=400)


def route_not_found(request, exception):
    return JsonResponse({"error": "Маршрут не найден"}, status=404)


def server_error(request):
    return JsonResponse({"error": "Внутренняя ошибка сервера"}, status=500)
