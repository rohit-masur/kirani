import os
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from kirani_server.migrate import apply_migrations

TEST_DB_URL = os.environ.get("KIRANI_TEST_DATABASE_URL", "postgresql://localhost/kirani_test")
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"


@pytest.fixture
def empty_db() -> Iterator[psycopg.Connection]:
    """A connection to the test database with every table dropped."""
    conn = psycopg.connect(TEST_DB_URL, autocommit=True)
    # Guard: tests wipe the schema, so never let them touch a real database.
    db_name = conn.info.dbname
    if not db_name.endswith("_test"):
        conn.close()
        pytest.exit(f"Refusing to run tests against '{db_name}': name must end in _test")
    conn.execute("DROP SCHEMA public CASCADE")
    conn.execute("CREATE SCHEMA public")
    yield conn
    conn.close()


@pytest.fixture
def db(empty_db: psycopg.Connection) -> psycopg.Connection:
    """A test database with all migrations applied."""
    apply_migrations(empty_db, MIGRATIONS_DIR)
    return empty_db
