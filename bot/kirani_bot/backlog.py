"""The Pi's backlog (design §10; ADR 0002, 0028). A small SQLite file, so nothing is lost when the
server is down or the Pi restarts.

- queued: messages and receipt photos not sent to the server yet, oldest first.
- waiting: jobs sent and not answered yet, so after a restart the bot keeps waiting for them.

SQLite is part of Python (no new dependency): one file, no server. Each call commits at once.
"""

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS queued (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,  -- AUTOINCREMENT: ids only grow, so id order is arrival order
    telegram_user_id INTEGER NOT NULL,
    chat_id          INTEGER NOT NULL,
    message_id       INTEGER NOT NULL,  -- the message the answer replies to; the server uses it to skip repeats
    kind             TEXT NOT NULL,     -- message / receipt
    text             TEXT,              -- a message's text
    photos           TEXT NOT NULL      -- a receipt's photos: a JSON list of base64 text
);
CREATE TABLE IF NOT EXISTS waiting (
    job_id           INTEGER PRIMARY KEY,
    telegram_user_id INTEGER NOT NULL,
    chat_id          INTEGER NOT NULL,
    message_id       INTEGER NOT NULL,
    kind             TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Queued:
    id: int
    telegram_user_id: int
    chat_id: int
    message_id: int
    kind: str
    text: str | None
    photos: list[str]


@dataclass(frozen=True)
class Waiting:
    job_id: int
    telegram_user_id: int
    chat_id: int
    message_id: int
    kind: str


class Backlog:
    def __init__(self, path: Path) -> None:
        # autocommit (isolation_level=None): every statement is saved the moment it runs.
        self._db = sqlite3.connect(path, isolation_level=None)
        self._db.executescript(SCHEMA)

    def queue_message(self, user_id: int, chat_id: int, message_id: int, text: str) -> int:
        return self._queue(user_id, chat_id, message_id, "message", text, [])

    def queue_receipt(self, user_id: int, chat_id: int, message_id: int, photos: list[str]) -> int:
        return self._queue(user_id, chat_id, message_id, "receipt", None, photos)

    def _queue(
        self, user_id: int, chat_id: int, message_id: int, kind: str, text: str | None, photos: list[str]
    ) -> int:
        cursor = self._db.execute(
            "INSERT INTO queued (telegram_user_id, chat_id, message_id, kind, text, photos) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, chat_id, message_id, kind, text, json.dumps(photos)),
        )
        assert cursor.lastrowid is not None
        return cursor.lastrowid

    def queued(self) -> list[Queued]:
        rows = self._db.execute(
            "SELECT id, telegram_user_id, chat_id, message_id, kind, text, photos FROM queued ORDER BY id"
        ).fetchall()
        return [Queued(*row[:6], json.loads(row[6])) for row in rows]

    def has_queued(self) -> bool:
        return self._db.execute("SELECT EXISTS (SELECT 1 FROM queued)").fetchone()[0] == 1

    def remove(self, queued_id: int) -> None:
        self._db.execute("DELETE FROM queued WHERE id = ?", (queued_id,))

    def wait_on(self, job_id: int, user_id: int, chat_id: int, message_id: int, kind: str) -> None:
        # INSERT OR IGNORE: the same job twice (e.g. a resend the server already had) is one entry.
        self._db.execute(
            "INSERT OR IGNORE INTO waiting (job_id, telegram_user_id, chat_id, message_id, kind) VALUES (?, ?, ?, ?, ?)",
            (job_id, user_id, chat_id, message_id, kind),
        )

    def done_waiting(self, job_id: int) -> None:
        self._db.execute("DELETE FROM waiting WHERE job_id = ?", (job_id,))

    def waiting(self) -> list[Waiting]:
        rows = self._db.execute(
            "SELECT job_id, telegram_user_id, chat_id, message_id, kind FROM waiting ORDER BY job_id"
        ).fetchall()
        return [Waiting(*row) for row in rows]

    def close(self) -> None:
        self._db.close()
