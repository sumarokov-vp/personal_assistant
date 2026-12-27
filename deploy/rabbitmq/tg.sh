#!/usr/bin/env bash
# Шлюз Telegram: vhost tg в общем брокере rabbitmq на Mac mini (~/docker/rabbitmq, сеть infra,
# с хоста 127.0.0.1:5672). Идемпотентен: повторный запуск ничего не меняет и печатает
# «без изменений».
#
#   deploy/rabbitmq/tg.sh      топология из tg-definitions.json, учётки и права шлюза и получателей
#
# Топология (всё durable, очереди classic) — tg-definitions.json рядом со скриптом:
#   входящие   exchange tg (topic), ключ маршрута <бот>.<chat_id>, бот — его username;
#              alternate-exchange tg.unrouted (fanout) → очередь tg.unrouted: апдейт чата,
#              к которому не привязана ни одна очередь, не теряется
#              Чат привязан к очереди двумя ключами — по одному на бота: прежнего
#              most_a_sumarokov_bot и преемника sumarokov_personal_assistant_bot. Дважды сообщение
#              не придёт: чьи апдейты чата публиковать, решает шлюз (chats в gateway.yaml)
#              очередь tg.most ← <бот>.-5522484542 (чат «Most development»)
#              очередь tg.kontainer ← <бот>.-5291453333 (чат Kontainer)
#              очередь tg.maehongson ← <бот>.-1005646432879 (канал «Mae Hong Son loop 2027»)
#              и <бот>.-1005907955188 (его группа обсуждения)
#              очередь tg.lorsau ← <бот>.-5432118725 (чат Lorsau)
#   исходящие  exchange tg.out (fanout) → очередь tg.out: шлюз отправляет в Telegram
#              exchange tg.out.failed (fanout) → очередь tg.out.failed: отказы Telegram без шансов
#              и сообщения учёток, которым писать в этот чат нельзя (accounts в gateway.yaml)
# Исходящие идут через fanout-exchange, а не default exchange: право на запись в него не
# открывает запись в любую очередь.
#
# Учётки (configure ^$ — топологию держит только этот скрипт):
#   tg-gateway    write ^(tg|tg\.out\.failed)$  read ^tg\.out$        шлюз: публикует апдейты и
#                                                                    отказы, читает исходящие
#   tg-most       write ^tg\.out$               read ^tg\.most$       agent-chat Моста: читает
#                                                                    свой ящик, шлёт ответы
#   tg-kontainer  write ^tg\.out$               read ^tg\.kontainer$  agent-chat чата Kontainer:
#                                                                    то же для своего ящика
#   tg-maehongson write ^$                     read ^tg\.maehongson$ скилл telegram-channel проекта
#                                                                    Mae Hong Son loop 2027: только
#                                                                    читает (отправка — Bot API напрямую)
#   tg-lorsau     write ^tg\.out$               read ^tg\.lorsau$    agent-chat чата Lorsau:
#                                                                    читает свой ящик, шлёт ответы
#
# Пароли живут только в pass и уходят в rabbitmqctl через stdin — не в аргументы процессов,
# не в файлы, не в вывод:
#   work/local/rabbitmq/tg/<учётка>   первая строка — пароль, ниже user=, vhost=
# Нет записи — заводится с новым паролем; есть — учётка брокера сверяется с ней. Потребители
# нативные (launchd), брокер у них 127.0.0.1:5672, поэтому URL в записи не нужен.
#
# Vhost /, assistant (setup.sh) и assistants.* (assistants.sh) скрипт не трогает.
set -euo pipefail

CONTAINER="${RABBITMQ_CONTAINER:-rabbitmq}"
VHOST="tg"
DEFINITIONS="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/tg-definitions.json"
PASS_ROOT="work/local/rabbitmq/tg"
STORE="${PASSWORD_STORE_DIR:-$HOME/.password-store}"
CHANGED=0

# timeout внутри контейнера — страховка от зависшего rabbitmqctl
rmq() {
    docker exec -i "$CONTAINER" timeout 60 rabbitmqctl --quiet "$@"
}

# Команды с паролем на stdin: с --quiet rabbitmqctl 4.3 stdin не читает и висит, поэтому без
# него, а вывод (строка «Password:», без самого пароля) глушится вызывающим
rmq_stdin() {
    docker exec -i "$CONTAINER" timeout 60 rabbitmqctl "$@"
}

say() {
    echo "tg.sh: $*"
}

changed() {
    CHANGED=1
    say "$*"
}

pass_has() {
    [ -f "$STORE/$1.gpg" ]
}

new_password() {
    # hex — без символов, которые пришлось бы экранировать в AMQP URL
    openssl rand -hex 24
}

check_broker() {
    if ! rmq status >/dev/null 2>&1; then
        say "брокер $CONTAINER не отвечает (docker exec $CONTAINER rabbitmqctl status)" >&2
        exit 1
    fi
}

vhost_exists() {
    rmq list_vhosts --silent --no-table-headers | grep -qx -- "$VHOST"
}

# Снимок топологии vhost: exchanges с аргументами, очереди, привязки — по нему видно,
# изменил ли импорт хоть что-то
topology_snapshot() {
    vhost_exists || return 0
    rmq list_exchanges -p "$VHOST" --silent --no-table-headers name type durable arguments | sort
    rmq list_queues -p "$VHOST" --silent --no-table-headers name durable arguments | sort
    rmq list_bindings -p "$VHOST" --silent --no-table-headers \
        source_name destination_name destination_kind routing_key | sort
}

# import_definitions со stdin в rabbitmqctl 4.3 висит — JSON кладётся во временный файл внутри
# контейнера (секретов в нём нет) и удаляется. Импорт декларативный: существующее не меняется
import_definitions() {
    docker exec -i "$CONTAINER" sh -c '
        f="$(mktemp)" && cat >"$f" &&
        timeout 60 rabbitmqctl --quiet import_definitions --format json "$f"; rc=$?; rm -f "$f"; exit $rc
    ' >/dev/null
}

setup_topology() {
    local before after
    before="$(topology_snapshot)"
    import_definitions <"$DEFINITIONS"
    after="$(topology_snapshot)"
    if [ "$before" = "$after" ]; then
        say "топология $VHOST без изменений"
    else
        changed "топология $VHOST приведена к $(basename "$DEFINITIONS")"
    fi
}

user_exists() {
    rmq list_users --silent --no-table-headers | awk '{print $1}' | grep -qx -- "$1"
}

# Пароль учётки — первая строка её записи pass
user_password() {
    pass show "$PASS_ROOT/$USER_NAME" | head -n 1
}

# Учётка брокера по паролю из pass: нет — заводится, есть, но пароль разошёлся с pass —
# пароль приводится к pass
sync_user() {
    if ! user_exists "$USER_NAME"; then
        user_password | rmq_stdin add_user "$USER_NAME" >/dev/null
        changed "учётка $USER_NAME заведена"
    elif ! user_password | rmq_stdin authenticate_user "$USER_NAME" >/dev/null 2>&1; then
        user_password | rmq_stdin change_password "$USER_NAME" >/dev/null
        changed "учётка $USER_NAME: пароль приведён к pass"
    else
        say "учётка $USER_NAME без изменений"
    fi
}

# set_permissions только при расхождении — повторный запуск не шлёт брокеру ничего
sync_permissions() {
    local user="$1" configure="$2" write="$3" read="$4" want current
    want="$(printf '%s\t%s\t%s\t%s' "$user" "$configure" "$write" "$read")"
    current="$(rmq list_permissions -p "$VHOST" --silent --no-table-headers | awk -F '\t' -v u="$user" '$1 == u')"
    if [ "$current" = "$want" ]; then
        say "права $user в $VHOST без изменений"
    else
        rmq set_permissions -p "$VHOST" "$user" "$configure" "$write" "$read" >/dev/null
        changed "права $user в $VHOST выставлены: configure $configure, write $write, read $read"
    fi
}

# Запись pass учётки: нет — заводится с новым паролем, есть — не трогается
ensure_entry() {
    local user="$1" entry="$PASS_ROOT/$1" password
    if pass_has "$entry"; then
        return 0
    fi
    password="$(new_password)"
    printf '%s\nuser=%s\nvhost=%s\n' "$password" "$user" "$VHOST" \
        | pass insert --multiline "$entry" >/dev/null
    unset password
    changed "pass $entry создана"
}

setup_account() {
    local user="$1" write="$2" read="$3"
    ensure_entry "$user"
    USER_NAME="$user"
    sync_user
    sync_permissions "$user" '^$' "$write" "$read"
}

main() {
    if [ $# -ne 0 ]; then
        say "использование: tg.sh (без аргументов)" >&2
        exit 2
    fi
    check_broker
    setup_topology
    setup_account tg-gateway '^(tg|tg\.out\.failed)$' '^tg\.out$'
    setup_account tg-most '^tg\.out$' '^tg\.most$'
    setup_account tg-kontainer '^tg\.out$' '^tg\.kontainer$'
    setup_account tg-maehongson '^$' '^tg\.maehongson$'
    setup_account tg-lorsau '^tg\.out$' '^tg\.lorsau$'
    if [ "$CHANGED" -eq 0 ]; then
        say "без изменений"
    else
        say "готово"
    fi
}

main "$@"
