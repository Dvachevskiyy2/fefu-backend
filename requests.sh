#!/usr/bin/env bash
set -euo pipefail

BASE_URL=${BASE_URL:-http://localhost:8000}

# Из корня проекта в Bash с установленными uv, curl и Docker Compose
#   docker compose up -d --wait db
#   uv run --locked python manage.py test club.test_http.CurlTests
# Django сам запустит сервер и удалит тестовую базу вместе с аккаунтами.
#
# Для ручной проверки на своей базе после запуска PostgreSQL
#   uv run --locked python manage.py migrate
#   uv run --locked python manage.py createsuperuser --username admin
#   bash start.sh
# В другом терминале Bash
#   read -rsp 'Пароль администратора ' ADMIN_PASSWORD
#   ADMIN_USERNAME=admin ADMIN_PASSWORD="$ADMIN_PASSWORD" bash requests.sh
#   unset ADMIN_PASSWORD
# При ручном запуске в базе останутся два тестовых пользователя.
# Только для разового назначения старой брони укажите LEGACY_BOOKING_ID
# и LEGACY_USER_ID. Назначение владельца сохранится в базе.
if [[ -n ${LEGACY_BOOKING_ID:-} || -n ${LEGACY_USER_ID:-} ]]; then
  if [[ ! ${LEGACY_BOOKING_ID:-} =~ ^[1-9][0-9]*$ || ! ${LEGACY_USER_ID:-} =~ ^[1-9][0-9]*$ ]]; then
    echo "Укажите два положительных числа в LEGACY_BOOKING_ID и LEGACY_USER_ID" >&2
    exit 1
  fi
fi

if command -v python >/dev/null; then
  py=(python)
elif command -v python3 >/dev/null; then
  py=(python3)
else
  py=(uv run --locked python)
fi

: "${ADMIN_USERNAME:?Укажите логин администратора в ADMIN_USERNAME}"
: "${ADMIN_PASSWORD:?Укажите пароль администратора в ADMIN_PASSWORD}"
sessions=$(mktemp -d)
trap 'rm -f -- "$sessions/admin" "$sessions/ivan" "$sessions/petr"; rmdir "$sessions"' EXIT

get_csrf() {
  curl --silent --show-error --fail --max-time 5 -b "$cookies" -c "$cookies" "$BASE_URL/auth/csrf" |
    "${py[@]}" -c 'import json, sys; sys.stdout.write(json.load(sys.stdin)["csrfToken"])'
}

use_session() {
  cookies="$sessions/$1"
  touch "$cookies"
  csrf=$(get_csrf)
  printf '\n--- %s ---\n' "$1"
}

# После каждого запроса проверяем HTTP-код и показываем ответ.
check() {
  local expected=$1 method=$2 path=$3 output status
  shift 3

  output=$(curl --silent --show-error --max-time 5 --request "$method" \
    -b "$cookies" -c "$cookies" -H "X-CSRFToken: $csrf" \
    --write-out $'\n%{http_code}' "$@" "$BASE_URL$path")
  status=${output##*$'\n'}
  response=${output%$'\n'*}
  if [[ "$status" != "$expected" ]]; then
    printf '%s %s: ожидался %s, получен %s\n%s\n' "$method" "$path" "$expected" "$status" "$output" >&2
    exit 1
  fi
  printf '%s %s -> %s\n%s\n\n' "$method" "$path" "$status" "$response"
}

# Экранируем кириллицу в JSON и URL для совместимости с Git Bash на Windows.
json=(-H 'Content-Type: application/json')

created_id() {
  "${py[@]}" -c '
import json, sys

item_id = json.load(sys.stdin)["id"]
if type(item_id) is not int or item_id <= 0:
    sys.exit("Некорректный ID в ответе")
sys.stdout.write(str(item_id))
' <<< "$response"
}

sign_in() {
  check 200 POST /auth/login "${json[@]}" --data-binary @- <<< "$1"
  local profile=$response
  csrf=$(get_csrf)
  check 200 GET /auth/me
  expect_response "$profile"
  "${py[@]}" -c '
import json, sys
if json.load(sys.stdin)["role"] != sys.argv[1]:
    sys.exit("Неверная роль пользователя")
' "$2" <<< "$response"
}

expect_response() {
  "${py[@]}" -c '
import json, sys
expected, actual = json.load(sys.stdin)
if expected != actual:
    sys.exit(f"Ожидался ответ {expected}, получен {actual}")
' <<< "[$1,$response]"
}

register_player() {
  local credentials
  use_session "$1"
  credentials=$("${py[@]}" -c '
import json, secrets, sys
username = sys.argv[1] + "_" + secrets.token_hex(8)
sys.stdout.write(json.dumps({"username": username, "password": secrets.token_urlsafe(24)}))
' "$1")
  check 401 POST /auth/login "${json[@]}" --data-binary @- <<< "$credentials"
  check 201 POST /auth/register "${json[@]}" --data-binary @- <<< "$credentials"
  local profile=$response
  check 409 POST /auth/register "${json[@]}" --data-binary @- <<< "$credentials"
  check 401 GET /auth/me
  sign_in "$credentials" user
  expect_response "$profile"
}

end_session() {
  check 200 POST /auth/logout
  check 401 GET /auth/me
  check 401 GET /bookings
}

# Сверяем поля ответа с ожидаемыми значениями. Для списка проверяем единственную запись.
check_booking() {
  "${py[@]}" -c '
import json, sys

booking = json.load(sys.stdin)
booking_id, computer_id, price, transfers, owner_id = map(int, sys.argv[1:6])
if isinstance(booking, list):
    if len(booking) != 1:
        sys.exit("Ожидалась только своя бронь")
    booking = booking[0]
    if booking["computer"]["id"] != computer_id:
        sys.exit("Неверная связь с компьютером")
expected = dict(id=booking_id, computer_id=computer_id, total_price=price,
                transfer_count=transfers, owner_id=owner_id, needs_assignment=False,
                customer_name=sys.argv[6])
for field, value in expected.items():
    if booking[field] != value:
        sys.exit(f"Неверное поле {field}, ожидалось {value}, получено {booking[field]}")
' "$@" <<< "$response"
}

# Гость, вход администратора и проверка CSRF.
use_session admin
check 400 GET /auth/csrf "${json[@]}" --data '{}'
check 400 GET '/auth/csrf?wrong=1'
check 401 GET /computers
check 401 GET /bookings
check 401 POST /bookings
check 400 POST /auth/register "${json[@]}" --data '{"username":"test","password":"Example!9519","role":"admin"}'
credentials=$("${py[@]}" -c '
import json, os
print(json.dumps({"username": os.environ["ADMIN_USERNAME"], "password": os.environ["ADMIN_PASSWORD"]}))
')
sign_in "$credentials" admin
unset credentials
csrf='' check 403 POST /auth/logout
check 400 POST '/auth/logout?wrong=1'
check 400 GET '/auth/me?wrong=1'
check 200 GET /auth/me

# Компьютеры: создание, чтение, фильтры, изменение и ошибки.
check 201 POST /computers "${json[@]}" --data '{"name":"PC-1","type":"\u0421\u0442\u0430\u043d\u0434\u0430\u0440\u0442"}'
standard=$(created_id)
original_pc=$response
check 400 DELETE "/computers/$standard" "${json[@]}" --data '{'
check 400 DELETE "/computers/$standard?wrong=1"
check 400 PATCH "/computers/$standard" "${json[@]}" --data '{"name":"X","name":"Y"}'
check 400 GET "/computers/$standard?type=unknown"
check 200 GET "/computers/$standard"
expect_response "$original_pc"
check 400 DELETE "/computers/0_$standard"
check 400 GET '/bookings?computer_id=1_0'
check 415 POST /computers -H 'Content-Type: text/plain' --data '{"name":"Wrong","type":"\u0421\u0442\u0430\u043d\u0434\u0430\u0440\u0442"}'
check 415 PATCH "/computers/$standard" -H 'Content-Type: text/plain' --data '{"name":"Wrong"}'
check 201 POST /computers "${json[@]}" --data '{"name":"PC-2","type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
gaming=$(created_id)

# Удалённые тестовые записи дают безопасные ID для проверок 404.
check 201 POST /computers "${json[@]}" --data '{"name":"PC-temp","type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
missing_pc=$(created_id)
check 201 POST /bookings "${json[@]}" --data '{"computer_id":'"$missing_pc"',"customer_name":"Temp","hours":1}'
missing_booking=$(created_id)
check 200 DELETE "/bookings/$missing_booking"
check 200 DELETE "/computers/$missing_pc"
check 201 POST /computers "${json[@]}" --data '{"name":"PC-3","type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
spare=$(created_id)
check 200 GET /computers
check 200 GET "/computers/$standard"
check 405 PUT "/computers/$standard"
check 200 GET '/computers?type=%D0%98%D0%B3%D1%80%D0%BE%D0%B2%D0%BE%D0%B9'
check 200 GET '/computers?status=%D0%94%D0%BE%D1%81%D1%82%D1%83%D0%BF%D0%B5%D0%BD'
check 200 PATCH "/computers/$standard" "${json[@]}" --data '{"name":"PC-1-new"}'
check 404 GET "/computers/$missing_pc"
check 404 PATCH "/computers/$missing_pc" "${json[@]}" --data '{"name":"PC-3"}'
check 404 DELETE "/computers/$missing_pc"
check 400 POST /computers "${json[@]}" --data '{"name":"PC-3","type":"\u041d\u0435\u0438\u0437\u0432\u0435\u0441\u0442\u043d\u044b\u0439"}'
check 400 POST /computers "${json[@]}" --data '{"name":null,"type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
check 400 POST /computers "${json[@]}" --data '{"name":"PC-3"}'
check 400 POST /computers "${json[@]}" --data '{"name":'
check 400 POST /computers "${json[@]}" --data '[]'
check 411 POST /computers
check 413 POST /computers -H 'Content-Length: 65537'
check 400 PATCH "/computers/$standard" "${json[@]}" --data '{"status":"\u0417\u0430\u043d\u044f\u0442"}'
check 400 GET '/computers?status=unknown'

# Пользователь видит компьютеры, но управляет только своими бронями.
register_player ivan
ivan=$(created_id)
check 200 GET /computers
check 200 GET "/computers/$standard"
before_pc=$response
check 403 POST /computers "${json[@]}" --data '{"name":"PC","type":"\u0421\u0442\u0430\u043d\u0434\u0430\u0440\u0442"}'
check 403 PATCH "/computers/$standard" "${json[@]}" --data '{"name":"Wrong"}'
check 403 DELETE "/computers/$standard"
check 200 GET "/computers/$standard"
expect_response "$before_pc"
check 400 POST /bookings "${json[@]}" --data '{"computer_id":'"$standard"',"customer_name":"Ivan","hours":1,"owner_id":'"$ivan"'}'
check 400 POST /bookings "${json[@]}" --data '{"computer_id":'"$standard"',"customer_name":"Ivan","hours":7}'
check 201 POST /bookings "${json[@]}" --data '{"computer_id":'"$standard"',"customer_name":"Ivan","hours":3}'
first=$(created_id)
check_booking "$first" "$standard" 300 0 "$ivan" "Ivan"
before_booking=$response
check 400 DELETE "/bookings/$first" "${json[@]}" --data '{'
check 415 DELETE "/bookings/$first" -H 'Content-Type: text/plain' --data 'text'
check 400 DELETE "/bookings/$first?unknown=1"
check 400 PATCH "/bookings/$first" "${json[@]}" --data '{"hours":0,"hours":5}'
check 400 PATCH "/bookings/$first?wrong=1" "${json[@]}" --data '{"hours":5}'
check 400 POST "/bookings/$first/cancel?wrong=1"
check 400 POST "/bookings/$first/complete?wrong=1"
check 400 POST "/bookings/$first/move?wrong=1" "${json[@]}" --data '{"computer_id":'"$spare"'}'
check 400 GET "/bookings/$first?include=computer"
check 400 GET '/bookings?include=computer&include=computer'
check 200 GET "/bookings/$first"
expect_response "$before_booking"
check 200 GET "/computers/$standard"
busy_pc=$response
check 200 GET "/computers/$spare"
free_pc=$response

# Другая сессия. Чужая бронь скрыта в списках и при обращении по ID.
register_player petr
petr=$(created_id)
check 201 POST /bookings "${json[@]}" --data '{"computer_id":'"$gaming"',"customer_name":"Petr","hours":7}'
second=$(created_id)
check_booking "$second" "$gaming" 1400 0 "$petr" "Petr"
own_booking=$response
check 200 GET /bookings
expect_response "[$own_booking]"
check 200 GET '/bookings?include=computer'
check_booking "$second" "$gaming" 1400 0 "$petr" "Petr"
check 200 GET "/bookings?computer_id=$standard&include=computer"
expect_response '[]'
check 400 GET "/bookings?owner_id=$ivan"
check 404 GET "/bookings/$missing_booking"
missing_response=$response
check 404 GET "/bookings/$first"
expect_response "$missing_response"
check 404 PATCH "/bookings/$first" "${json[@]}" --data '{"hours":2}'
check 404 DELETE "/bookings/$first"
check 404 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$spare"'}'
check 404 POST "/bookings/$first/complete"
check 404 POST "/bookings/$first/cancel"
check 403 POST "/bookings/$first/assign" "${json[@]}" --data '{"user_id":'"$petr"'}'
check 400 PATCH "/bookings/$second" "${json[@]}" --data '{"owner_id":'"$ivan"'}'

# Администратор видит обе брони. После отказов состояние не изменилось.
use_session admin
check 200 GET "/computers/$standard"
expect_response "$busy_pc"
check 200 GET "/computers/$spare"
expect_response "$free_pc"

# Занятый компьютер можно переименовать, сохранив прежний тип.
check 200 PATCH "/computers/$gaming" "${json[@]}" --data '{"name":"PC-2-new","type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
expect_response '{"id":'"$gaming"',"name":"PC-2-new","type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439","status":"\u0417\u0430\u043d\u044f\u0442","hourly_price":200,"max_hours":12}'
renamed=$response
check 400 PATCH "/computers/$gaming" "${json[@]}" --data '{"name":"Wrong","type":"\u0421\u0442\u0430\u043d\u0434\u0430\u0440\u0442"}'
check 200 GET "/computers/$gaming"
expect_response "$renamed"
check 200 GET "/bookings/$second"
expect_response "$own_booking"
check 400 GET "/bookings?include=computer" "${json[@]}" --data '{"hours":2}'
check 415 GET "/computers/$gaming" -H 'Content-Type: text/plain' --data 'name'
check 400 POST "/bookings/$first/assign" "${json[@]}" --data '{"user_id":'"$petr"'}'
check 404 POST "/bookings/$missing_booking/assign" "${json[@]}" --data '{"user_id":'"$ivan"'}'
check 200 GET "/bookings/$first"
expect_response "$before_booking"
use_session ivan
check 200 GET '/bookings?status=%D0%90%D0%BA%D1%82%D0%B8%D0%B2%D0%BD%D0%BE'
expect_response "[$before_booking]"
check 200 GET "/bookings?computer_id=$standard"
expect_response "[$before_booking]"
check 200 PATCH "/bookings/$first" "${json[@]}" --data '{"customer_name":"Ivan Petrov","hours":5}'
check_booking "$first" "$standard" 500 0 "$ivan" "Ivan Petrov"
check 400 PATCH "/bookings/$first" "${json[@]}" --data '{"customer_name":"Other","hours":7}'
check 200 GET "/bookings/$first"
check_booking "$first" "$standard" 500 0 "$ivan" "Ivan Petrov"
check 400 POST /bookings "${json[@]}" --data '{"computer_id":'"$standard"',"customer_name":"Other","hours":1}'
use_session admin
check 400 PATCH "/computers/$standard" "${json[@]}" --data '{"type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
check 400 DELETE "/computers/$standard"
check 400 GET '/bookings?computer_id=abc'
check 404 GET "/bookings/$missing_booking"
check 404 PATCH "/bookings/$missing_booking" "${json[@]}" --data '{"hours":2}'
check 404 DELETE "/bookings/$missing_booking"
check 404 POST /bookings "${json[@]}" --data '{"computer_id":'"$missing_pc"',"customer_name":"Other","hours":1}'
check 404 POST "/bookings/$missing_booking/complete"
check 404 POST "/bookings/$missing_booking/cancel"

# Перенос, повторный перенос, ошибки и связанные данные.
use_session ivan
check 405 GET "/bookings/$first/move"
check 415 POST "/bookings/$first/move" -H 'Content-Type: text/plain' --data '{"computer_id":'"$spare"'}'
check 400 POST "/bookings/0_$first/move" "${json[@]}" --data '{"computer_id":'"$spare"'}'
check 400 POST "/bookings/$first/move" "${json[@]}" --data '{}'
check 400 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$standard"'}'
check 400 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$gaming"'}'
check 404 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$missing_pc"'}'
check 404 POST "/bookings/$missing_booking/move" "${json[@]}" --data '{"computer_id":'"$spare"'}'
check 200 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$spare"'}'
check_booking "$first" "$spare" 1000 1 "$ivan" "Ivan Petrov"
check 200 GET "/bookings?include=computer&computer_id=$spare"
check_booking "$first" "$spare" 1000 1 "$ivan" "Ivan Petrov"
check 400 GET '/bookings?include=invalid'
use_session petr
check 400 POST "/bookings/$second/move" "${json[@]}" --data '{"computer_id":'"$standard"'}'
use_session ivan
check 200 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$standard"'}'
check_booking "$first" "$standard" 500 2 "$ivan" "Ivan Petrov"

# Завершение, отмена, повторное бронирование и удаление.
check 400 POST "/bookings/$first/complete" "${json[@]}" --data '{'
check 200 POST "/bookings/$first/complete"
check 400 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$spare"'}'
check 400 POST "/bookings/$first/complete"
check 400 PATCH "/bookings/$first" "${json[@]}" --data '{"hours":1}'
end_session
use_session petr
check 415 POST "/bookings/$second/cancel" -H 'Content-Type: text/plain' --data 'text'
check 200 POST "/bookings/$second/cancel"
check 400 POST "/bookings/$second/cancel"
check 201 POST /bookings "${json[@]}" --data '{"computer_id":'"$gaming"',"customer_name":"Other","hours":1}'
third=$(created_id)
check 200 DELETE "/bookings/$third"

# Тариф завершённой брони сохраняется, даже если компьютер стал стандартным.
check 201 POST /bookings "${json[@]}" --data '{"computer_id":'"$gaming"',"customer_name":"Petr","hours":12}'
history=$(created_id)
check 200 POST "/bookings/$history/complete"
finished=$response
end_session
use_session admin
check 200 PATCH "/computers/$gaming" "${json[@]}" --data '{"type":"\u0421\u0442\u0430\u043d\u0434\u0430\u0440\u0442"}'
check 200 GET "/bookings/$history"
expect_response "$finished"
check 200 GET "/bookings?computer_id=$gaming&include=computer&status=%D0%97%D0%B0%D0%B2%D0%B5%D1%80%D1%88%D0%B5%D0%BD%D0%BE"
"${py[@]}" -c '
import json, sys

[booking] = json.load(sys.stdin)
if booking["tariff"] != dict(type="Игровой", hourly_price=200, max_hours=12) or booking["total_price"] != 2400:
    sys.exit("Изменился тариф завершённой брони")
if booking["computer"]["type"] != "Стандарт":
    sys.exit("Не обновился тип компьютера")
' <<< "$response"
check 200 DELETE "/bookings/$history"
check 400 DELETE "/computers/$standard"
check 200 DELETE "/bookings/$first"
check 200 DELETE "/bookings/$second"
check 200 PATCH "/computers/$standard" "${json[@]}" --data '{"type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
check 200 DELETE "/computers/$standard"
check 200 DELETE "/computers/$gaming"
check 200 DELETE "/computers/$spare"
check 200 GET /computers
check 200 GET /bookings
check 405 GET "/bookings/$first/complete"
check 404 GET /unknown

# Назначение владельца меняет данные навсегда, поэтому выполняется только по указанным ID.
if [[ -n ${LEGACY_BOOKING_ID:-} ]]; then
  path="/bookings/$LEGACY_BOOKING_ID"
  check 200 GET "$path"
  assigned=$("${py[@]}" -c '
import json, sys
booking = json.load(sys.stdin)
if booking["needs_assignment"] is not True:
    sys.exit("У брони уже есть владелец")
booking.update(owner_id=int(sys.argv[1]), needs_assignment=False)
sys.stdout.write(json.dumps(booking))
' "$LEGACY_USER_ID" <<< "$response")
  check 200 POST "$path/assign" "${json[@]}" --data '{"user_id":'"$LEGACY_USER_ID"'}'
  expect_response "$assigned"
  check 400 POST "$path/assign" "${json[@]}" --data '{"user_id":'"$LEGACY_USER_ID"'}'
  check 200 GET "$path"
  expect_response "$assigned"
fi
end_session
