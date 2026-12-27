import psycopg
from conftest import MIGRATIONS_DIR

from kirani_server.migrate import apply_migrations


def table_names(conn: psycopg.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
    ).fetchall()
    return {row[0] for row in rows}


def test_applies_migrations_to_empty_database(empty_db: psycopg.Connection) -> None:
    every_file = sorted(path.name for path in MIGRATIONS_DIR.glob("*.sql"))

    applied = apply_migrations(empty_db, MIGRATIONS_DIR)

    assert applied == every_file
    assert {"users", "jobs", "items", "drafts", "change_log", "schema_migrations"} <= table_names(empty_db)
    recorded = empty_db.execute("SELECT name FROM schema_migrations ORDER BY name").fetchall()
    assert recorded == [(name,) for name in every_file]


def test_running_again_applies_nothing(empty_db: psycopg.Connection) -> None:
    apply_migrations(empty_db, MIGRATIONS_DIR)

    assert apply_migrations(empty_db, MIGRATIONS_DIR) == []
