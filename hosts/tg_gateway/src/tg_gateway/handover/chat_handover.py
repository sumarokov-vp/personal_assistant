import logging
from collections.abc import Callable, Mapping

from tg_gateway.handover.bot_presence import ADMIN_STATUSES, BotPresence
from tg_gateway.handover.chat_state import ChatState
from tg_gateway.handover.handover_outcome import HandoverOutcome
from tg_gateway.handover.message_fingerprint import message_fingerprint
from tg_gateway.handover.protocols.i_bot_rights import IBotRights
from tg_gateway.handover.seen_message import SeenMessage
from tg_gateway.settings.chat_settings import ChatSettings
from tg_gateway.updates.telegram_update import MY_CHAT_MEMBER, TelegramUpdate

logger = logging.getLogger("tg_gateway")

MEMBER = "member"
REMEMBER_SECONDS = 48 * 3600


class ChatHandover:
    """Передача одного чата от бота к боту: кто действующий и какие апдейты публиковать.

    Действующий публикует всё, чего ещё не публиковали. Недействующий — только сообщения не
    позже перехода: действующий мог их не видеть. Потокобезопасность — на HandoverBoard.
    """

    def __init__(
        self,
        chat: ChatSettings,
        state: ChatState | None,
        rights: Mapping[str, IBotRights],
        clock: Callable[[], float],
    ) -> None:
        self._chat = chat
        self._rights = rights
        self._clock = clock
        self.state = state or ChatState(active=chat.bots[0])
        if self.state.active not in chat.bots:
            self._switch(chat.bots[0], int(clock()), "прежнего нет в bots")

    def senders(self) -> list[str]:
        """Боты чата в порядке, в котором ими стоит отправлять: первый — действующий."""
        return [self.state.active, *self._others(self.state.active)]

    def decide(self, bot: str, update: TelegramUpdate) -> HandoverOutcome:
        if update.kind == MY_CHAT_MEMBER:
            self._membership_changed(bot, update)
            return HandoverOutcome.MEMBERSHIP
        if update.is_message:
            self._other_bot_left(bot, update)
            self._message_seen(bot, update)
        seen = self.state.messages.get(message_fingerprint(update))
        if seen and seen.published >= seen.ordinal(bot, update.update_id):
            return HandoverOutcome.DUPLICATE
        if (
            bot != self.state.active
            and update.date is not None
            and update.date > self.state.since
        ):
            return HandoverOutcome.NOT_ACTIVE
        return HandoverOutcome.PUBLISHED

    def record(
        self, bot: str, update: TelegramUpdate, outcome: HandoverOutcome
    ) -> None:
        """Запомнить решение; для PUBLISHED — только после подтверждения брокера."""
        now = int(self._clock())
        self.state.messages = {
            key: seen
            for key, seen in self.state.messages.items()
            if seen.at > now - REMEMBER_SECONDS
        }
        if outcome is HandoverOutcome.MEMBERSHIP:
            return
        seen = self.state.messages.setdefault(
            message_fingerprint(update), SeenMessage(at=now)
        )
        seen.at = now
        seen.note(bot, update.update_id)
        if outcome is HandoverOutcome.PUBLISHED:
            seen.published += 1

    def _membership_changed(self, bot: str, update: TelegramUpdate) -> None:
        status = self._member_status(update, "new_chat_member")
        presence = BotPresence(status, update.date or 0, update.update_id)
        if not presence.newer_than(self.state.presence.get(bot)):
            return
        if not presence.present:
            self._left(bot, presence)
            return
        joined = not BotPresence(
            self._member_status(update, "old_chat_member"), 0
        ).present
        # Права спрашиваем до записи: сбой Telegram вернёт этот же апдейт ещё раз
        takes_over = self._takes_over(bot, update, status, joined)
        self.state.presence[bot] = presence
        if takes_over:
            self._switch(bot, presence.date, "бот добавлен в чат")

    def _other_bot_left(self, bot: str, update: TelegramUpdate) -> None:
        """Оставшийся бот видит уход другого в своей ленте — раньше сообщений после ухода."""
        user = update.payload.get("left_chat_member") or {}
        username = str(user.get("username") or "").casefold()
        for other in self._chat.bots:
            presence = BotPresence("left", update.date or 0)
            if (
                other != bot
                and other.casefold() == username
                and presence.newer_than(self.state.presence.get(other))
            ):
                self._left(other, presence)

    def _message_seen(self, bot: str, update: TelegramUpdate) -> None:
        """Сообщение от бота — он в чате, даже если my_chat_member о нём не пришёл."""
        known = self.state.presence.get(bot)
        date = update.event_date
        if date is None or (known and not known.present and date <= known.date):
            return
        if bot == self.state.active:
            if known is None or not known.present:
                self.state.presence[bot] = BotPresence(MEMBER, date, update.update_id)
            return
        # Сообщение до последнего перехода (повтор, отставшая очередь) чат обратно не переводит
        if date <= self.state.since or not (
            self._is_successor(bot) or self._active_is_gone()
        ):
            return
        status = self._rights[bot].status_in(self._chat.chat_id) or MEMBER
        presence = BotPresence(status, date, update.update_id)
        if not presence.present:
            return
        takes_over = self._takes_over(bot, update, status, joined=False)
        if known is None or known.status != status:
            self.state.presence[bot] = presence
        if takes_over:
            self._switch(bot, date, "пришло сообщение от преемника")

    def _left(self, bot: str, presence: BotPresence) -> None:
        self.state.presence[bot] = presence
        self.state.blind.discard(bot)
        if bot != self.state.active:
            return
        for other in self._others(bot):
            known = self.state.presence.get(other)
            if known is None or known.present:
                if other in self.state.blind:
                    self._warn_blind(other, "но больше в чате никого — действующий он")
                self._switch(other, presence.date, "прежний вышел из чата")
                return

    def _takes_over(
        self, bot: str, update: TelegramUpdate, status: str, joined: bool
    ) -> bool:
        if bot == self.state.active:
            return False
        if self._active_is_gone():
            if not self._sees_all(bot, update, status, joined):
                self._warn_blind(bot, "но больше в чате никого — действующий он")
            return True
        if self._is_successor(bot):
            if self._sees_all(bot, update, status, joined):
                return True
            self._warn_blind(bot, f"действующий прежний, {self.state.active}")
            return False
        # Старшего вернули в чат, а был ли в нём нынешний действующий — неизвестно
        return joined and self.state.active not in self.state.presence

    def _sees_all(
        self, bot: str, update: TelegramUpdate, status: str, joined: bool
    ) -> bool:
        if update.is_channel or status in ADMIN_STATUSES:
            sees = True
        elif bot in self.state.blind and not joined:
            # privacy mode мог уже выключиться, но в этом чате он действует до повторного входа
            sees = False
        else:
            sees = self._rights[bot].can_read_all_messages()
        if sees:
            self.state.blind.discard(bot)
        else:
            self.state.blind.add(bot)
        return sees

    def _switch(self, bot: str, date: int, reason: str) -> None:
        self.state.since = max(self.state.since, date)
        logger.info(
            "чат %s: действующий бот %s → %s (%s), переход %s",
            self._chat.chat_id,
            self.state.active,
            bot,
            reason,
            self.state.since,
        )
        self.state.active = bot

    def _warn_blind(self, bot: str, consequence: str) -> None:
        logger.error(
            "чат %s: %s видит не все сообщения, %s. privacy mode включён: BotFather "
            "/setprivacy → Disable, затем удалить и добавить бота в чат",
            self._chat.chat_id,
            bot,
            consequence,
        )

    def _active_is_gone(self) -> bool:
        known = self.state.presence.get(self.state.active)
        return known is not None and not known.present

    def _is_successor(self, bot: str) -> bool:
        return self._chat.bots.index(bot) > self._chat.bots.index(self.state.active)

    def _others(self, bot: str) -> list[str]:
        """Остальные боты чата: точно присутствующие, неизвестные, вышедшие; внутри — старшинство."""

        def rank(other: str) -> int:
            known = self.state.presence.get(other)
            if known is None:
                return 1
            return 0 if known.present else 2

        return sorted((other for other in self._chat.bots if other != bot), key=rank)

    @staticmethod
    def _member_status(update: TelegramUpdate, key: str) -> str:
        member = update.payload.get(key) or {}
        status = str(member.get("status") or "left")
        # restricted бывает и у того, кто уже вышел
        if status == "restricted" and not member.get("is_member"):
            return "left"
        return status
