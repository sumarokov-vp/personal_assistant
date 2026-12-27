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
| `--config` | — | yaml: `bots: [{name, token_pass_entry}]`, `chats: [{chat_id, accounts, bots}]`, `private_chats: drop\|publish`, `amqp: {host, port, vhost, user, password_pass_entry, inbound_exchange, outbound_queue, failed_exchange}` |
| `--state-dir` | `~/docker/personal_assistant/tg-gateway/state` | `<бот>/offset` — следующий offset getUpdates; `chats/<chat_id>.json` — передача чата; `gateway.lock` — замок: второй шлюз не стартует |
| `--initial-offset-file` | — | стартовый offset, пока своего файла нет; без `BOT=` — для единственного бота |

Секреты — только путями в pass (первая строка записи), читаются при старте.

## Контракт

- Входящие: exchange `tg`, routing key `<бот>.<chat_id>` (без чата — `<бот>.none`), тело — сырой
  update JSON, `delivery_mode` 2. Повтор возможен после обрыва — различать по `update_id`.
- Исходящие: в fanout `tg.out` — `{"bot": "<username>", "chat_id": <id>, "text": "...", "reply_to_message_id": <id>?, "reply_to_bot": "<username>"?}`,
  свойство AMQP `user_id` = учётка отправителя (обязательно). `reply_to_bot` — бот, в чьей нумерации
  дан `reply_to_message_id`; нет — это `bot`.
- Отказы: fanout `tg.out.failed` — `{"message": <исходное>, "error": {"kind": "telegram|bad_message|forbidden", "status"?, "description"}, "failed_at": "<UTC ISO>"}`.

## Чаты

`chats` в `gateway.yaml`: `accounts` — учётки брокера, которым можно писать в чат, `bots` — боты чата по
старшинству, последний — преемник. Учётки нет в `accounts`, чата нет в `chats`, нет `user_id` — отказ
`forbidden` в `tg.out.failed` (без текста сообщения), в Telegram ничего не уходит. `chat_id` только
отрицательный: личку открыть нельзя, шлюз не стартует. Личные сообщения ботам и апдейты без чата не
публикуются (`private_chats: drop`), в логе — только вид апдейта и бот.

**Передача чата преемнику** — сама, у каждого чата отдельно:

- действующий бот — первый из `bots`; преемника добавили в чат — действующий он, с момента добавления.
  Прежний после этого публикует только сообщения не позже перехода, если их ещё не было;
- одно сообщение от двух ботов узнаётся по отпечатку (автор, время, текст, вложения): `message_id` в
  обычной группе у каждого бота свой. Отпечатки живут 48 часов, текста в состоянии нет;
- преемник обязан видеть все сообщения. ERROR `privacy mode включён` в логе — BotFather `/setprivacy` →
  Disable, затем удалить и снова добавить бота в чат; до этого действующий — прежний;
- отправляет всегда действующий, что бы ни стояло в `bot`; его в чате нет — другой бот чата. `@прежний` в
  тексте меняется на `@действующий`, цитата по чужому номеру в обычной группе снимается.

**Откат:** удалить преемника из чата — действующим станет прежний. Или убрать преемника из `bots` чата в
`gateway.yaml` и прогнать `install.sh`. Прежнего из чата до этого не удалять.

**Добавить чат:** элемент в `chats`; привязки `<бот>.<chat_id>` для каждого бота чата в
`deploy/rabbitmq/tg-definitions.json` (новая очередь — и учётка в `tg.sh`) → `tg.sh` → `install.sh`.

## Проверки

```
uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run mypy src tests && bash -n install.sh
```

`install.sh` запускает шлюз — только в порядке переключения (см. шапку скрипта).
