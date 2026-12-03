from pathlib import Path

import pytest

from tg_gateway.__main__ import initial_offsets
from tg_gateway.settings.settings_error import SettingsError
from tg_gateway.settings.settings_loader import SettingsLoader

REPO_CONFIG = Path(__file__).resolve().parents[1] / "gateway.yaml"


def test_repo_config_loads():
    settings = SettingsLoader().load(REPO_CONFIG)

    assert [bot.name for bot in settings.bots] == ["most_a_sumarokov_bot"]
    assert (
        settings.bots[0].token_pass_entry
        == "work/projects/most/agents/telegram/bot-sumarokov"
    )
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
