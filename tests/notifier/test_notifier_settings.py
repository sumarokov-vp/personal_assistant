from pathlib import Path

import pytest

from src.files.work_folder.work_folder import DEFAULT_WORK_DIR
from workers.notifier.notifier_settings import NotifierSettings

ENV = {
    "BOT_TOKEN": "1:test",
    "OWNER_TELEGRAM_ID": "42",
    "BOT_DB_URL": "postgres://unused",
    "RABBITMQ_URL": "amqp://unused",
}


def test_required_variables_are_enough() -> None:
    settings = NotifierSettings.from_env(ENV)

    assert settings.owner_telegram_id == 42
    assert settings.dropbox_root is None
    assert settings.work_dir == DEFAULT_WORK_DIR


def test_dropbox_root_and_work_dir_are_read() -> None:
    settings = NotifierSettings.from_env(
        ENV | {"DROPBOX_ROOT": "/dropbox", "PA_WORK_DIR": "/work"}
    )

    assert settings.dropbox_root == Path("/dropbox")
    assert settings.work_dir == Path("/work")


@pytest.mark.parametrize("name", list(ENV))
@pytest.mark.parametrize("value", [None, ""])
def test_missing_variable_stops_the_start(name: str, value: str | None) -> None:
    env = {key: item for key, item in ENV.items() if key != name}
    if value is not None:
        env[name] = value

    with pytest.raises(ValueError, match=name):
        NotifierSettings.from_env(env)


@pytest.mark.parametrize("value", ["owner", "12a", "-5", " "])
def test_non_numeric_owner_id_stops_the_start(value: str) -> None:
    with pytest.raises(ValueError, match="OWNER_TELEGRAM_ID"):
        NotifierSettings.from_env(ENV | {"OWNER_TELEGRAM_ID": value})
