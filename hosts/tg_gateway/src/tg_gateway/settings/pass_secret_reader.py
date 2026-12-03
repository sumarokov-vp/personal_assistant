import shutil
import subprocess

from tg_gateway.settings.settings_error import SettingsError


class PassSecretReader:
    """Первая строка записи pass. Секрет идёт через stdout, в argv и в лог не попадает.

    Под launchd связку задаёт plist (GNUPGHOME=~/.config/gnupg) — как у agent-chat-poll.
    """

    def read(self, entry: str) -> str:
        executable = shutil.which("pass")
        if executable is None:
            raise SettingsError("команды pass нет в PATH")
        completed = subprocess.run(  # noqa: S603 — путь к pass и имя записи, без shell
            [executable, "show", entry],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise SettingsError(f"pass show {entry}: код {completed.returncode}")
        lines = completed.stdout.splitlines()
        secret = lines[0].strip() if lines else ""
        if not secret:
            raise SettingsError(f"pass {entry}: первая строка пустая")
        return secret
