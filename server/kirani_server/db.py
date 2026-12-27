import os

import psycopg


def database_url() -> str:
    """The database to use, from the systemd env file (or the shell when developing)."""
    url = os.environ.get("KIRANI_DATABASE_URL")
    if not url:
        raise RuntimeError("KIRANI_DATABASE_URL is not set")
    return url


def connect(url: str | None = None) -> psycopg.Connection:
    # Autocommit: each statement commits on its own; multi-step changes use
    # an explicit `with conn.transaction():` block so they're all-or-nothing.
    return psycopg.connect(url or database_url(), autocommit=True)
