"""Apply numbered SQL migrations that haven't run yet.

Run on the server by deploy.sh:  python -m kirani_server.migrate
"""

from pathlib import Path

import psycopg

from kirani_server.db import connect

DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


def apply_migrations(conn: psycopg.Connection, migrations_dir: Path) -> list[str]:
    """Run each not-yet-applied .sql file in name order. Returns the names applied."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " name text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
    )
    done = {row[0] for row in conn.execute("SELECT name FROM schema_migrations")}
    applied = []
    for path in sorted(migrations_dir.glob("*.sql")):
        if path.name in done:
            continue
        # One transaction per file: a failing migration leaves no half-made tables.
        with conn.transaction():
            conn.execute(path.read_text())
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
        applied.append(path.name)
    return applied


def main() -> None:
    with connect() as conn:
        applied = apply_migrations(conn, DEFAULT_MIGRATIONS_DIR)
    print("Applied: " + ", ".join(applied) if applied else "Nothing to apply")


if __name__ == "__main__":
    main()
