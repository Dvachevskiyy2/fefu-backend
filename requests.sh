#!/usr/bin/env bash
set -euo pipefail

BASE_URL=${BASE_URL:-http://localhost:8000}

# После каждого запроса проверяем HTTP-код и показываем ответ.
check() {
  local expected=$1 method=$2 path=$3 output status
  shift 3

  output=$(curl --silent --show-error --max-time 5 --request "$method" \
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
  printf '%s' "$response" | python -c 'import json, sys; print(json.load(sys.stdin)["id"])'
}


# Компьютеры: создание, чтение, фильтры, изменение и ошибки.
check 201 POST /computers "${json[@]}" --data '{"name":"PC-1","type":"\u0421\u0442\u0430\u043d\u0434\u0430\u0440\u0442"}'
standard=$(created_id)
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

# Бронирования: два разных лимита, чтение, фильтры и изменение.
check 400 POST /bookings "${json[@]}" --data '{"computer_id":'"$standard"',"customer_name":"Ivan","hours":7}'
check 201 POST /bookings "${json[@]}" --data '{"computer_id":'"$standard"',"customer_name":"Ivan","hours":3}'
first=$(created_id)
check 201 POST /bookings "${json[@]}" --data '{"computer_id":'"$gaming"',"customer_name":"Petr","hours":7}'
second=$(created_id)
check 200 GET /bookings
check 200 GET "/bookings/$first"
check 200 GET '/bookings?status=%D0%90%D0%BA%D1%82%D0%B8%D0%B2%D0%BD%D0%BE'
check 200 GET "/bookings?computer_id=$standard"
check 200 PATCH "/bookings/$first" "${json[@]}" --data '{"customer_name":"Ivan Petrov","hours":5}'
check 400 PATCH "/bookings/$first" "${json[@]}" --data '{"customer_name":"Other","hours":7}'
check 400 POST /bookings "${json[@]}" --data '{"computer_id":'"$standard"',"customer_name":"Other","hours":1}'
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
check 405 GET "/bookings/$first/move"
check 400 POST "/bookings/$first/move" "${json[@]}" --data '{}'
check 400 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$standard"'}'
check 400 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$gaming"'}'
check 404 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$missing_pc"'}'
check 404 POST "/bookings/$missing_booking/move" "${json[@]}" --data '{"computer_id":'"$spare"'}'
check 200 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$spare"'}'
check 200 GET "/bookings?include=computer&computer_id=$spare"
check 400 GET '/bookings?include=invalid'
check 400 POST "/bookings/$second/move" "${json[@]}" --data '{"computer_id":'"$standard"'}'
check 200 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$standard"'}'

# Завершение, отмена, повторное бронирование и удаление.
check 200 POST "/bookings/$first/complete"
check 400 POST "/bookings/$first/move" "${json[@]}" --data '{"computer_id":'"$spare"'}'
check 400 POST "/bookings/$first/complete"
check 400 PATCH "/bookings/$first" "${json[@]}" --data '{"hours":1}'
check 400 DELETE "/computers/$standard"
check 200 POST "/bookings/$second/cancel"
check 400 POST "/bookings/$second/cancel"
check 201 POST /bookings "${json[@]}" --data '{"computer_id":'"$gaming"',"customer_name":"Other","hours":1}'
third=$(created_id)
check 200 DELETE "/bookings/$third"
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
