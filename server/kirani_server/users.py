"""The allowed Telegram users.

Add one on the server:  python -m kirani_server.users add <telegram_id> <name>
(Telegram ids are kept out of the repo, so users are added by command, not migration.)
"""

import sys
from dataclasses import dataclass

import psycopg

from kirani_server.db import connect


class UserExistsError(Exception):
    pass


@dataclass(frozen=True)
class User:
    id: int
    telegram_id: int
    name: str


def add_user(conn: psycopg.Connection, telegram_id: int, name: str) -> int:
    """Create a user and return its id."""
    try:
        row = conn.execute(
            "INSERT INTO users (telegram_id, name) VALUES (%s, %s) RETURNING id",
            (telegram_id, name),
        ).fetchone()
    except psycopg.errors.UniqueViolation as exc:
        raise UserExistsError(f"Telegram id {telegram_id} is already a user") from exc
    assert row is not None
    return row[0]


def find_user(conn: psycopg.Connection, telegram_id: int) -> User | None:
    row = conn.execute(
        "SELECT id, telegram_id, name FROM users WHERE telegram_id = %s", (telegram_id,)
    ).fetchone()
    return User(*row) if row else None


def main(argv: list[str]) -> None:
    if len(argv) != 3 or argv[0] != "add" or not argv[1].isdigit():
        sys.exit("Usage: python -m kirani_server.users add <telegram_id> <name>")
    with connect() as conn:
        user_id = add_user(conn, telegram_id=int(argv[1]), name=argv[2])
    print(f"Added user {argv[2]} (id {user_id})")


if __name__ == "__main__":
    main(sys.argv[1:])
