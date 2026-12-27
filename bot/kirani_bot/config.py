"""Settings for the Pi bot, read from environment variables (set in /etc/kirani/kirani.env)."""

import os
from dataclasses import dataclass
from pathlib import Path

# systemd's StateDirectory=kirani-bot creates this folder for the bot's user (deploy/kirani-bot.service).
DEFAULT_BACKLOG = "/var/lib/kirani-bot/backlog.sqlite3"

REQUIRED = (
    "KIRANI_TELEGRAM_TOKEN",
    "KIRANI_API_URL",
    "KIRANI_API_TOKEN",
    "KIRANI_ALLOWED_USER_IDS",
)


@dataclass(frozen=True)
class BotSettings:
    telegram_token: str
    api_url: str
    api_token: str
    allowed_user_ids: frozenset[int]
    backlog_path: Path


def load_settings() -> BotSettings:
    missing = [name for name in REQUIRED if not os.environ.get(name)]
    if missing:
        raise RuntimeError(f"Missing settings: {', '.join(missing)}")
    return BotSettings(
        telegram_token=os.environ["KIRANI_TELEGRAM_TOKEN"],
        api_url=os.environ["KIRANI_API_URL"],
        api_token=os.environ["KIRANI_API_TOKEN"],
        # "111,222" -> {111, 222}
        allowed_user_ids=frozenset(int(part) for part in os.environ["KIRANI_ALLOWED_USER_IDS"].split(",")),
        backlog_path=Path(os.environ.get("KIRANI_BACKLOG_PATH", DEFAULT_BACKLOG)),
    )
