# tg-notifier — уведомления finanalysthub.ru в Telegram

Отдельный сервис: сайт присылает события HTTP-запросом, сервис публикует их в канале.
Вынесен из основного приложения, потому что с прод-сервера `api.telegram.org` недоступен
(TCP-таймаут), а этот сервис можно запустить на любом хосте, где Telegram доступен.

## Что умеет

- `POST /event` — принять событие (`order_paid`, `product_new`, `service_request`, `test`)
  и сразу отправить в канал.
- Если Telegram недоступен — сообщение остаётся в SQLite-очереди и уходит позже
  (фоновый поток, до 12 попыток).
- `GET /healthz` — состояние: размер очереди, задан ли токен, канал.
- Подпись запросов HMAC-SHA256 (`X-Signature`) — без секрета события не принимаются.

## Контракт события

```
POST /event
X-Signature: <hex hmac-sha256 от сырого тела запроса>
Content-Type: application/json

{"type": "order_paid", "title": "Новый заказ", "text": "Юнит-экономика WB + Ozon — 1 990 ₽", "url": "https://finanalysthub.ru/store"}
```

Ответы: `200` — отправлено, `202` — поставлено в очередь, `401` — плохая подпись, `400` — ошибка данных.

## Запуск на вхоте

```bash
git clone <repo> /opt/tg-notifier
cd /opt/tg-notifier
cp .env.example .env && nano .env      # TOKEN, CHANNEL, WEBHOOK_SECRET
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
sudo cp deploy/tg-notifier.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now tg-notifier
curl -s localhost:8091/healthz
```

Обязательно один процесс: фоновый поток очереди не должен дублироваться.
Gunicorn: `-w 1 --threads 4` (так и прописано в unit-файле).

## Проверка отправки

```bash
BODY='{"type":"test","title":"Проверка","text":"Сервис уведомлений подключён"}'
SIG=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$WEBHOOK_SECRET" | awk '{print $2}')
curl -s -X POST localhost:8091/event -H "Content-Type: application/json" -H "X-Signature: $SIG" -d "$BODY"
```

Если бот не админ канала — Telegram вернёт `403`, сообщение останется в очереди.

## Docker

```bash
docker build -t tg-notifier .
docker run -d --name tg-notifier --restart unless-stopped \
  --env-file .env -v tg-outbox:/app/data -p 127.0.0.1:8091:8091 tg-notifier
```

## Подключение сайта

В окружении сайта задать `TELEGRAM_NOTIFY_URL` и `TELEGRAM_NOTIFY_SECRET`,
дальше отправлять события из точек: оплата заказа, новый товар на модерации, заявка на услугу.

## Публикация на GitHub

```bash
cd telegram-bot
git init && git add . && git commit -m "tg-notifier: уведомления сайта в Telegram"
git remote add origin git@github.com:<user>/tg-notifier.git
git push -u origin main
```

`.env` в `.gitignore` и в репозиторий не попадает — токен живёт только на хосте.

## Ограничения

- С прод-сервера `finanalysthub.ru` Telegram API недоступен, поэтому сервис
  разворачивается отдельно; обход блокировки не настраивается.
- Очередь локальная (SQLite): при переезде хоста файл `outbox.sqlite3` переносится вместе с сервисом.
