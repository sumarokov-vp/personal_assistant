from pathlib import Path

import pytest

from tg_gateway.__main__ import main
from tg_gateway.gateway_lock import GatewayLock, GatewayLockedError


def test_second_gateway_refused_until_first_released(tmp_path: Path):
    first = GatewayLock(tmp_path / "state" / "gateway.lock")
    second = GatewayLock(tmp_path / "state" / "gateway.lock")
    first.acquire()

    with pytest.raises(GatewayLockedError, match="уже запущен"):
        second.acquire()

    first.release()
    second.acquire()
    second.release()


def test_main_exits_with_clear_error_when_locked(tmp_path: Path):
    lock = GatewayLock(tmp_path / "gateway.lock")
    lock.acquire()

    with pytest.raises(SystemExit, match="шлюз уже запущен"):
        main(["--config", "/nonexistent.yaml", "--state-dir", str(tmp_path)])

    lock.release()
