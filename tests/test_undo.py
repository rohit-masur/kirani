import psycopg
import pytest
from conftest import TEST_DB_URL

from kirani_server.pantry import Change, save_now
from kirani_server.undo import AlreadyUndoneError, NotLatestError, latest_save, plan_undo, undo_save
from kirani_server.users import add_user


@pytest.fixture
def me(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=111, name="User 1")


@pytest.fixture
def other(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=222, name="User 2")


def save(db: psycopg.Connection, user_id: int, *changes: Change) -> int:
    draft_id, _ = save_now(db, user_id, "msg", list(changes))
    return draft_id


def state(db: psycopg.Connection, name: str) -> str | None:
    row = db.execute("SELECT state FROM items WHERE name = %s", (name,)).fetchone()
    return row[0] if row else None


def test_save_now_applies_and_logs(db: psycopg.Connection, me: int) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('milk', 'have')")

    draft_id, applied = save_now(
        db, me, "out of milk, bought paneer", [Change("milk", "out"), Change("paneer", "have")]
    )

    assert applied == [("milk", "have", "out"), ("paneer", None, "have")]
    assert db.execute("SELECT status FROM drafts WHERE id = %s", (draft_id,)).fetchone() == ("confirmed",)
    assert db.execute("SELECT action FROM change_log ORDER BY id").fetchall() == [("update",), ("create",)]


def test_nothing_to_undo(db: psycopg.Connection, me: int) -> None:
    assert latest_save(db, me) is None
    assert undo_save(db, me) is None


def test_undo_an_update(db: psycopg.Connection, me: int) -> None:
    save(db, me, Change("milk", "have"))
    save(db, me, Change("milk", "out"))

    undo_save(db, me)

    assert state(db, "milk") == "have"


def test_undo_deletes_an_item_the_save_created(db: psycopg.Connection, me: int) -> None:
    save(db, me, Change("paneer", "have"))

    undo_save(db, me)

    assert state(db, "paneer") is None
    assert db.execute("SELECT action, before, after FROM change_log ORDER BY id DESC LIMIT 1").fetchone() == (
        "delete",
        {"name": "paneer", "state": "have"},
        None,
    )


def test_undo_is_recorded_as_its_own_confirmed_draft(db: psycopg.Connection, me: int) -> None:
    saved = save(db, me, Change("milk", "out"))

    undo_save(db, me)

    assert db.execute("SELECT kind, status, source FROM drafts ORDER BY id DESC LIMIT 1").fetchone() == (
        "undo",
        "confirmed",
        {"undo_of": saved},
    )
    original, reversal = db.execute("SELECT id, undone_by FROM change_log ORDER BY id").fetchall()
    assert original[1] == reversal[0]


def test_undo_twice_brings_the_change_back(db: psycopg.Connection, me: int) -> None:
    save(db, me, Change("paneer", "have"))
    item_id = db.execute("SELECT id FROM items").fetchone()[0]

    undo_save(db, me)
    undo_save(db, me)

    assert db.execute("SELECT id, state FROM items WHERE name = 'paneer'").fetchone() == (item_id, "have")


def test_undo_covers_the_whole_save(db: psycopg.Connection, me: int) -> None:
    save(db, me, Change("atta", "have"), Change("toor dal", "have"))

    steps = undo_save(db, me)

    assert steps is not None and [s.name for s in steps if s.can_undo] == ["atta", "toor dal"]
    assert db.execute("SELECT count(*) FROM items").fetchone() == (0,)


def test_item_changed_since_is_skipped(db: psycopg.Connection, me: int, other: int) -> None:
    save(db, me, Change("toor dal", "have"), Change("atta", "have"))
    save(db, me, Change("toor dal", "low"), Change("atta", "low"))
    save(db, other, Change("toor dal", "out"))  # the other user changed it since

    steps = undo_save(db, me)

    assert steps is not None and [(s.name, s.can_undo) for s in steps] == [
        ("toor dal", False),
        ("atta", True),
    ]
    assert state(db, "toor dal") == "out"  # their newer change is kept
    assert state(db, "atta") == "have"


def test_nothing_is_recorded_when_nothing_can_be_undone(db: psycopg.Connection, me: int, other: int) -> None:
    save(db, me, Change("milk", "out"))
    save(db, other, Change("milk", "low"))

    steps = undo_save(db, me)

    assert steps is not None and [s.can_undo for s in steps] == [False]
    assert db.execute("SELECT count(*) FROM drafts WHERE kind = 'undo'").fetchone() == (0,)


def test_only_my_own_saves_are_undone(db: psycopg.Connection, me: int, other: int) -> None:
    mine = save(db, me, Change("milk", "out"))
    save(db, other, Change("eggs", "have"))

    assert latest_save(db, me) == mine


def test_a_named_save_must_be_my_latest(db: psycopg.Connection, me: int) -> None:
    older = save(db, me, Change("atta", "have"))
    save(db, me, Change("ghee", "have"))

    with pytest.raises(NotLatestError):
        undo_save(db, me, older)


def test_a_named_save_already_undone(db: psycopg.Connection, me: int) -> None:
    saved = save(db, me, Change("atta", "have"))
    undo_save(db, me, saved)

    with pytest.raises(AlreadyUndoneError):
        undo_save(db, me, saved)


def test_plan_names_items_even_after_they_were_removed(db: psycopg.Connection, me: int) -> None:
    save(db, me, Change("paneer", "have"))
    undo_save(db, me)

    draft_id = latest_save(db, me)
    assert draft_id is not None
    steps = plan_undo(db, draft_id)

    assert [(s.name, s.now, s.back_to, s.can_undo) for s in steps] == [("paneer", None, "have", True)]


def test_planning_an_undo_locks_its_items(db: psycopg.Connection, me: int) -> None:
    """Finding 6: while an undo is being applied, the other person's save on the same item waits
    for it instead of being overwritten."""
    save(db, me, Change("milk", "out"))
    other_conn = psycopg.connect(TEST_DB_URL, autocommit=True)  # db.info.dsn drops the password
    try:
        with db.transaction():
            plan_undo(db, latest_save(db, me))
            other_conn.execute("SET lock_timeout = '200ms'")
            with pytest.raises(psycopg.errors.LockNotAvailable):
                other_conn.execute("UPDATE items SET state = 'have' WHERE name = 'milk'")
    finally:
        other_conn.close()
