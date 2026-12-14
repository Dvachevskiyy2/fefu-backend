#!/usr/bin/env bash
set -euo pipefail

BASE_URL=${BASE_URL:-http://localhost:8000}
python_cmd=python
if ! command -v python >/dev/null; then
  python_cmd=python3
fi

# После каждого запроса проверяем HTTP-код и показываем ответ.
check() {
  local expected=$1 method=$2 path=$3 output status
  shift 3

  output=$(curl --silent --show-error --max-time 5 --request "$method" \
    --write-out $'\n%{http_code}' "$@" "$BASE_URL$path")
  status=${output##*$'\n'}
  if [[ "$status" != "$expected" ]]; then
    printf '%s %s: ожидался %s, получен %s\n%s\n' "$method" "$path" "$expected" "$status" "$output" >&2
    exit 1
  fi
  response=${output%$'\n'*}
  printf '%s %s -> %s\n%s\n\n' "$method" "$path" "$status" "$response"
}

created_id() {
  "$python_cmd" -c '
import json, sys
item_id = json.load(sys.stdin)["id"]
if type(item_id) is not int or item_id <= 0:
    sys.exit("Некорректный ID в ответе")
sys.stdout.write(str(item_id))
' <<< "$response"
}

json=(-H 'Content-Type: application/json')

book() {
  local expected=$1 computer=$2 customer=$3 hours=$4
  check "$expected" POST /bookings "${json[@]}" \
    --data "{\"computer_id\":$computer,\"customer_name\":\"$customer\",\"hours\":$hours}"
}

# Компьютеры. Кириллица экранирована для Git Bash на Windows.
check 201 POST /computers "${json[@]}" --data '{"name":"PC-1","type":"\u0421\u0442\u0430\u043d\u0434\u0430\u0440\u0442"}'
standard=$(created_id)
check 201 POST /computers "${json[@]}" --data '{"name":"PC-2","type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
gaming=$(created_id)
check 400 DELETE "/computers/0_$standard"
check 400 GET '/bookings?computer_id=1_0'
check 415 POST /computers -H 'Content-Type: text/plain' --data '{"name":"PC-1","type":"\u0421\u0442\u0430\u043d\u0434\u0430\u0440\u0442"}'
check 415 PATCH "/computers/$standard" -H 'Content-Type: text/plain' --data '{"name":"Wrong"}'
check 200 GET /computers
check 200 GET "/computers/$standard"
check 405 PUT "/computers/$standard"
check 200 GET '/computers?type=%D0%98%D0%B3%D1%80%D0%BE%D0%B2%D0%BE%D0%B9'
check 200 GET '/computers?status=%D0%94%D0%BE%D1%81%D1%82%D1%83%D0%BF%D0%B5%D0%BD'
check 200 PATCH "/computers/$standard" "${json[@]}" --data '{"name":"PC-1-new"}'
check 400 POST /computers "${json[@]}" --data '{"name":"PC-3","type":"\u041d\u0435\u0438\u0437\u0432\u0435\u0441\u0442\u043d\u044b\u0439"}'
check 400 POST /computers "${json[@]}" --data '{"name":null,"type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
check 400 POST /computers "${json[@]}" --data '{"name":"PC-3"}'
check 400 POST /computers "${json[@]}" --data '{"name":'
check 400 POST /computers "${json[@]}" --data '[]'
check 411 POST /computers
check 413 POST /computers -H 'Content-Length: 65537'
check 400 PATCH "/computers/$standard" "${json[@]}" --data '{"status":"\u0417\u0430\u043d\u044f\u0442"}'
check 400 GET '/computers?status=unknown'

# Бронирования, лимиты и фильтры.
book 400 "$standard" Ivan 7
book 201 "$standard" Ivan 3
first=$(created_id)
book 201 "$gaming" Petr 7
second=$(created_id)
check 200 GET /bookings
check 200 GET "/bookings/$first"
check 200 GET '/bookings?status=%D0%90%D0%BA%D1%82%D0%B8%D0%B2%D0%BD%D0%BE'
check 200 GET "/bookings?computer_id=$standard"
check 200 PATCH "/bookings/$first" "${json[@]}" --data '{"customer_name":"Ivan Petrov","hours":5}'
check 400 PATCH "/bookings/$first" "${json[@]}" --data '{"customer_name":"Other","hours":7}'
book 400 "$standard" Other 1
check 400 PATCH "/computers/$standard" "${json[@]}" --data '{"type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
check 400 DELETE "/computers/$standard"
check 400 GET '/bookings?computer_id=abc'

# Завершение, отмена, повторное бронирование и удаление.
check 405 GET "/bookings/$first/complete"
check 400 POST "/bookings/$first/complete" "${json[@]}" --data '{'
check 415 POST "/bookings/$second/cancel" -H 'Content-Type: text/plain' --data 'text'
check 200 POST "/bookings/$first/complete"
check 400 POST "/bookings/$first/complete"
check 400 PATCH "/bookings/$first" "${json[@]}" --data '{"hours":1}'
check 400 DELETE "/computers/$standard"
check 200 POST "/bookings/$second/cancel"
check 400 POST "/bookings/$second/cancel"
book 201 "$gaming" Other 1
third=$(created_id)
check 200 DELETE "/bookings/$third"
check 200 DELETE "/bookings/$first"
check 200 DELETE "/bookings/$second"
check 200 PATCH "/computers/$standard" "${json[@]}" --data '{"type":"\u0418\u0433\u0440\u043e\u0432\u043e\u0439"}'
check 200 DELETE "/computers/$standard"
check 200 DELETE "/computers/$gaming"

# Для проверки 404 используем ID только что удалённых записей.
check 404 GET "/computers/$standard"
check 404 PATCH "/computers/$standard" "${json[@]}" --data '{"name":"PC-3"}'
check 404 DELETE "/computers/$standard"
check 404 GET "/bookings/$first"
check 404 PATCH "/bookings/$first" "${json[@]}" --data '{"hours":2}'
check 404 DELETE "/bookings/$first"
book 404 "$standard" Other 1
check 404 POST "/bookings/$first/complete"
check 404 POST "/bookings/$first/cancel"
check 200 GET /computers
check 200 GET /bookings
check 404 GET /unknown
