from tg_gateway.inbound.update_routing import UpdateRouting
from tg_gateway.updates.telegram_update import TelegramUpdate

BOT = "most_a_sumarokov_bot"


def test_edited_message_routed_by_chat():
    update = {"update_id": 1, "edited_message": {"chat": {"id": 42}}}

    assert UpdateRouting().routing_key(BOT, TelegramUpdate.parse(update)) == f"{BOT}.42"


def test_callback_query_routed_by_message_chat():
    update = {
        "update_id": 1,
        "callback_query": {"from": {"id": 7}, "message": {"chat": {"id": -100}}},
    }

    assert (
        UpdateRouting().routing_key(BOT, TelegramUpdate.parse(update)) == f"{BOT}.-100"
    )


def test_my_chat_member_routed_by_chat():
    update = {"update_id": 1, "my_chat_member": {"chat": {"id": -5}, "from": {"id": 1}}}

    assert UpdateRouting().routing_key(BOT, TelegramUpdate.parse(update)) == f"{BOT}.-5"


def test_update_without_chat_goes_to_none():
    update = {"update_id": 1, "inline_query": {"from": {"id": 7}, "query": "q"}}

    assert (
        UpdateRouting().routing_key(BOT, TelegramUpdate.parse(update)) == f"{BOT}.none"
    )
