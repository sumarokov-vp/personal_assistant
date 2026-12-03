# tg_gateway — шлюз Telegram ↔ RabbitMQ на Mac mini

Отдельный uv-проект: в образ бота, его mypy и import-linter не входит. Единственный читатель
`getUpdates` ботов из `gateway.yaml`; апдейты — в RabbitMQ, ответы получателей — из `tg.out` в Telegram.
Устройство и место в системе — раздел «Шлюз Telegram» в `CLAUDE.md` репы.

## Запуск

```
tg-gateway --config gateway.yaml [--state-dir DIR] [--initial-offset-file [BOT=]PATH ...]
```

| Аргумент | Умолчание | Что |
|---|---|---|
| `--config` | — | yaml: `bots: [{name, token_pass_entry}]`, `amqp: {host, port, vhost, user, password_pass_entry, inbound_exchange, outbound_queue, failed_exchange}` |
| `--state-dir` | `~/docker/personal_assistant/tg-gateway/state` | `<бот>/offset` — следующий offset getUpdates |
| `--initial-offset-file` | — | стартовый offset, пока своего файла нет; без `BOT=` — для единственного бота |

Секреты — только путями в pass (первая строка записи), читаются при старте.

## Контракт

- Входящие: exchange `tg`, routing key `<бот>.<chat_id>` (без чата — `<бот>.none`), тело — сырой
  update JSON, `delivery_mode` 2. Повтор возможен после обрыва — различать по `update_id`.
- Исходящие: в fanout `tg.out` — `{"bot": "<username>", "chat_id": <id>, "text": "...", "reply_to_message_id": <id>?}`.
- Отказы: fanout `tg.out.failed` — `{"message": <исходное>, "error": {"kind": "telegram|bad_message|unknown_bot", "status"?, "description"}, "failed_at": "<UTC ISO>"}`.

## Проверки

```
uv run pytest && uv run ruff check . && uv run mypy src tests && bash -n install.sh
```

`install.sh` запускает шлюз — только в порядке переключения (см. шапку скрипта).
