#!/usr/bin/env bash
# Установка launchd-агента шлюза Telegram ↔ RabbitMQ (идемпотентно).
#
# Шлюз — единственный читатель getUpdates ботов из gateway.yaml: апдейт → exchange `tg` vhost `tg`
# ключом `<бот>.<chat_id>` (publisher confirms, offset — после подтверждения), обратно — очередь
# `tg.out` → sendMessage. Топологию и учётку tg-gateway заводит deploy/rabbitmq/tg.sh — его
# прогнать раньше. launchd-агент com.sumarokov.personal-assistant.tg-gateway — RunAtLoad, KeepAlive.
# Лог — ~/Library/Logs/personal_assistant/tg_gateway.log.
#
# ВНИМАНИЕ: запуск = шлюз сразу начинает getUpdates. Пока бота читает кто-то ещё (agent-chat-poll),
# два читателя съедают сообщения друг друга — ставить только в порядке переключения
# (стоп agent-chat-poll → install.sh → agent-chat на source: rabbitmq). То же с преемником
# sumarokov_personal_assistant_bot: сначала остановить контейнер personal_assistant_bot — он
# читает getUpdates тем же токеном.
#
# Никто не вошёл в macOS (домена gui/<uid> нет) — рантайм и plist ставятся, агент не грузится:
# launchd поднимет его сам при входе.
#
# Рантайм — не в checkout: SOURCE_DIR rsync'ом копируется в постоянный APP_DIR
# ~/docker/personal_assistant/tg-gateway/app (переживает удаление worktree), там же .venv
# (uv sync --locked --no-dev). rsync --checksum: тот же код из другой копии ничего не меняет;
# kickstart -k — только если рантайм реально изменился.
#
# Секретов на диске нет: токены ботов и пароль брокера шлюз читает из pass при старте
# (pass show, связка оператора ~/.config/gnupg — как у agent-chat-poll под launchd).
#
# Стартовый offset: пока своего файла состояния у бота нет, шлюз берёт offset agent-chat
# (~/.local/state/most-agent-chat/<бот>/offset) — переключение без потери и без повтора.
set -euo pipefail

LABEL="com.sumarokov.personal-assistant.tg-gateway"
SOURCE_DIR="$(cd "$(dirname "$0")" && pwd)"
PLIST_TEMPLATE="$SOURCE_DIR/launchd/$LABEL.plist"

PA_DATA_DIR="$HOME/docker/personal_assistant"
APP_DIR="$PA_DATA_DIR/tg-gateway/app"
STATE_DIR="$PA_DATA_DIR/tg-gateway/state"
PROGRAM="$APP_DIR/.venv/bin/tg-gateway"
CONFIG="$APP_DIR/gateway.yaml"
BOT="most_a_sumarokov_bot"
INITIAL_OFFSET="$BOT=$HOME/.local/state/most-agent-chat/$BOT/offset"
OPERATOR_GNUPGHOME="$HOME/.config/gnupg"
LOG_DIR="$HOME/Library/Logs/personal_assistant"
LOG_FILE="$LOG_DIR/tg_gateway.log"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

PASS_ENTRIES=(
    "work/local/rabbitmq/tg/tg-gateway"
    "work/projects/most/agents/telegram/bot-sumarokov"
    "assistant/personal_assistant/bot-token"
)

say() {
    echo "install.sh (tg-gateway): $*"
}

# --- записи pass, без которых шлюз не стартует (значения не печатаются) ---
for entry in "${PASS_ENTRIES[@]}"; do
    if ! GNUPGHOME="$OPERATOR_GNUPGHOME" pass show "$entry" > /dev/null 2>&1; then
        say "pass $entry не читается — сначала deploy/rabbitmq/tg.sh / запись токена" >&2
        exit 1
    fi
done

( umask 077 && mkdir -p "$STATE_DIR" )
chmod 700 "$STATE_DIR"
mkdir -p "$LOG_DIR" "$(dirname "$PLIST")" "$APP_DIR"

# --- рантайм: копия проекта в постоянный APP_DIR ---
rsync_diff="$(rsync -a --delete --checksum -i \
    --exclude='.venv/' \
    --exclude='__pycache__/' \
    --exclude='.pytest_cache/' \
    --exclude='.mypy_cache/' \
    --exclude='.ruff_cache/' \
    --exclude='*.pyc' \
    --exclude='.git/' \
    --exclude='tests/' \
    --exclude='conftest.py' \
    --exclude='install.sh' \
    --exclude='launchd/' \
    "$SOURCE_DIR/" "$APP_DIR/")"
runtime_changed=0
if [ -n "$rsync_diff" ] || [ ! -x "$PROGRAM" ]; then
    runtime_changed=1
fi

( cd "$APP_DIR" && uv sync --locked --no-dev --quiet )
if [ "$runtime_changed" = 1 ]; then
    say "рантайм обновлён: $APP_DIR"
else
    say "рантайм без изменений: $APP_DIR"
fi

# --- launchd ---
plist_content="$(sed \
    -e "s#@PROGRAM@#$PROGRAM#g" \
    -e "s#@CONFIG@#$CONFIG#g" \
    -e "s#@STATE_DIR@#$STATE_DIR#g" \
    -e "s#@INITIAL_OFFSET@#$INITIAL_OFFSET#g" \
    -e "s#@HOME@#$HOME#g" \
    -e "s#@GNUPGHOME@#$OPERATOR_GNUPGHOME#g" \
    -e "s#@LOG_FILE@#$LOG_FILE#g" \
    "$PLIST_TEMPLATE")"
plist_changed=0
if [ ! -f "$PLIST" ] || [ "$(cat "$PLIST")" != "$plist_content" ]; then
    printf '%s\n' "$plist_content" > "$PLIST.tmp"
    plutil -lint "$PLIST.tmp" > /dev/null
    mv -f "$PLIST.tmp" "$PLIST"
    plist_changed=1
fi

# launchd сразу после bootout иногда отвечает на bootstrap транзиентным "Input/output error" (5)
bootstrap_with_retry() {
    local attempt
    for attempt in 1 2 3 4 5; do
        if launchctl bootstrap "$DOMAIN" "$PLIST" 2>/dev/null; then
            return 0
        fi
        sleep 1
    done
    launchctl bootstrap "$DOMAIN" "$PLIST"
}

if ! launchctl print "$DOMAIN" > /dev/null 2>&1; then
    say "в macOS никто не вошёл (домена $DOMAIN нет) — агент не загружен, поднимется сам при входе в macOS"
    exit 0
fi

if launchctl print "$DOMAIN/$LABEL" > /dev/null 2>&1; then
    if [ "$plist_changed" = 1 ]; then
        launchctl bootout "$DOMAIN/$LABEL"
        bootstrap_with_retry
        say "агент перезагружен (plist изменился)"
    elif [ "$runtime_changed" = 1 ]; then
        launchctl kickstart -k "$DOMAIN/$LABEL"
        say "агент перезапущен (рантайм изменился)"
    else
        say "агент без изменений"
    fi
else
    bootstrap_with_retry
    say "агент загружен"
fi
