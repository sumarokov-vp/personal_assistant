import json
from pathlib import Path

import pytest

from tg_gateway.__main__ import initial_offsets
from tg_gateway.settings.chat_settings import ChatSettings
from tg_gateway.settings.gateway_settings import GatewaySettings
from tg_gateway.settings.settings_error import SettingsError
from tg_gateway.settings.settings_loader import SettingsLoader

REPO_CONFIG = Path(__file__).resolve().parents[1] / "gateway.yaml"
DEFINITIONS = (
    Path(__file__).resolve().parents[3] / "deploy" / "rabbitmq" / "tg-definitions.json"
)
OLD = "most_a_sumarokov_bot"
NEW = "sumarokov_personal_assistant_bot"
BOTS = "bots: [{name: a, token_pass_entry: x}, {name: b, token_pass_entry: y}]\n"


def test_repo_config_loads():
    settings = SettingsLoader().load(REPO_CONFIG)

    assert [bot.name for bot in settings.bots] == [OLD, NEW]
    assert (
        settings.bots[0].token_pass_entry
        == "work/projects/most/agents/telegram/bot-sumarokov"
    )
    assert settings.bots[1].token_pass_entry == "assistant/personal_assistant/bot-token"
    assert {chat.chat_id: chat.accounts for chat in settings.chats} == {
        -5522484542: ("tg-most",),
        -5291453333: ("tg-kontainer",),
        -5432118725: ("tg-lorsau",),
        -1005646432879: (),
        -1005907955188: (),
    }
    assert {chat.bots for chat in settings.chats} == {(OLD, NEW)}
    assert not settings.publish_private_chats
    assert settings.amqp.vhost == "tg"
    assert settings.amqp.password_pass_entry == "work/local/rabbitmq/tg/tg-gateway"
    assert (
        settings.amqp.inbound_exchange,
        settings.amqp.outbound_queue,
        settings.amqp.failed_exchange,
    ) == (
        "tg",
        "tg.out",
        "tg.out.failed",
    )


def test_bot_name_with_dot_rejected(tmp_path: Path):
    config = tmp_path / "gateway.yaml"
    config.write_text("bots:\n  - name: a.b\n    token_pass_entry: x\n")

    with pytest.raises(SettingsError):
        SettingsLoader().load(config)


def test_initial_offset_without_bot_for_single_bot():
    assert initial_offsets(["~/x"], ["b"]) == {"b": Path("~/x").expanduser()}


def test_initial_offset_without_bot_ambiguous_for_two():
    with pytest.raises(SettingsError):
        initial_offsets(["/x"], ["a", "b"])


def test_every_bot_of_chat_is_bound_to_queue():
    bindings = json.loads(DEFINITIONS.read_text())["bindings"]
    keys = {item["routing_key"] for item in bindings if item["source"] == "tg"}

    assert keys == {
        f"{bot}.{chat.chat_id}"
        for chat in SettingsLoader().load(REPO_CONFIG).chats
        for bot in chat.bots
    }


def load(tmp_path: Path, text: str) -> GatewaySettings:
    config = tmp_path / "gateway.yaml"
    config.write_text(BOTS + text)
    return SettingsLoader().load(config)


def test_chat_loaded(tmp_path: Path):
    settings = load(
        tmp_path,
        "chats: [{chat_id: -5, accounts: [], bots: [b, a]}]\nprivate_chats: publish\n",
    )

    assert settings.chats == (ChatSettings(chat_id=-5, accounts=(), bots=("b", "a")),)
    assert settings.publish_private_chats


@pytest.mark.parametrize(
    "text",
    [
        "chats: [{chat_id: 5, accounts: [], bots: [a]}]",
        "chats: [{chat_id: 0, accounts: [], bots: [a]}]",
        "chats: [{chat_id: '-5', accounts: [], bots: [a]}]",
        "chats: [{accounts: [], bots: [a]}]",
        "chats: [{chat_id: -5, accounts: [], bots: []}]",
        "chats: [{chat_id: -5, accounts: []}]",
        "chats: [{chat_id: -5, accounts: [], bots: [c]}]",
        "chats: [{chat_id: -5, accounts: [], bots: [a, a]}]",
        "chats: [{chat_id: -5, bots: [a]}]",
        "chats: [{chat_id: -5, accounts: tg-most, bots: [a]}]",
        "chats: [{chat_id: -5, accounts: [1], bots: [a]}]",
        "chats: [{chat_id: -5, accounts: [], bots: [a]}, {chat_id: -5, accounts: [], bots: [b]}]",
        "chats: {}",
        "private_chats: maybe",
    ],
)
def test_bad_chats_rejected(tmp_path: Path, text: str):
    with pytest.raises(SettingsError):
        load(tmp_path, text + "\n")
