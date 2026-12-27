import psycopg
import pytest

from kirani_server.pantry import (
    Change,
    DraftClosedError,
    DraftExpiredError,
    DraftNotFoundError,
    answer_have,
    answer_list,
    cancel_draft,
    cancel_open_draft,
    confirm_draft,
    create_draft,
    find_item,
)
from kirani_server.users import add_user


@pytest.fixture
def user_id(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=111, name="User 1")


def add_item(db: psycopg.Connection, name: str, state: str) -> int:
    row = db.execute("INSERT INTO items (name, state) VALUES (%s, %s) RETURNING id", (name, state)).fetchone()
    assert row is not None
    return row[0]


def test_draft_is_pending_and_changes_nothing(db: psycopg.Connection, user_id: int) -> None:
    add_item(db, "milk", "have")

    _, replaced = create_draft(db, user_id, "out of milk", [Change("milk", "out")])

    assert replaced is False
    assert db.execute("SELECT status FROM drafts").fetchone() == ("pending",)
    assert db.execute("SELECT state FROM items WHERE name = 'milk'").fetchone() == ("have",)


def test_confirm_updates_item_and_logs_before_and_after(db: psycopg.Connection, user_id: int) -> None:
    item_id = add_item(db, "milk", "have")
    draft_id, _ = create_draft(db, user_id, "out of milk", [Change("milk", "out")])

    applied = confirm_draft(db, draft_id, user_id)

    assert applied == [("milk", "have", "out")]
    assert db.execute("SELECT state, updated_by FROM items WHERE id = %s", (item_id,)).fetchone() == (
        "out",
        user_id,
    )
    assert db.execute("SELECT status FROM drafts").fetchone() == ("confirmed",)
    log = db.execute(
        "SELECT user_id, draft_id, action, table_name, row_id, before, after FROM change_log"
    ).fetchall()
    assert log == [(user_id, draft_id, "update", "items", item_id, {"state": "have"}, {"state": "out"})]


def test_confirm_creates_new_item_without_unit(db: psycopg.Connection, user_id: int) -> None:
    draft_id, _ = create_draft(db, user_id, "bought paneer", [Change("paneer", "have")])

    applied = confirm_draft(db, draft_id, user_id)

    assert applied == [("paneer", None, "have")]
    assert db.execute("SELECT state, unit FROM items WHERE name = 'paneer'").fetchone() == ("have", None)
    assert db.execute("SELECT action, before FROM change_log").fetchone() == ("create", None)


def test_unchanged_state_is_not_logged(db: psycopg.Connection, user_id: int) -> None:
    add_item(db, "rice", "have")
    draft_id, _ = create_draft(db, user_id, "we have rice", [Change("rice", "have")])

    assert confirm_draft(db, draft_id, user_id) == []
    assert db.execute("SELECT count(*) FROM change_log").fetchone() == (0,)


def test_draft_cannot_be_confirmed_twice(db: psycopg.Connection, user_id: int) -> None:
    draft_id, _ = create_draft(db, user_id, "out of milk", [Change("milk", "out")])
    confirm_draft(db, draft_id, user_id)

    with pytest.raises(DraftClosedError):
        confirm_draft(db, draft_id, user_id)


def test_cancel_discards_draft(db: psycopg.Connection, user_id: int) -> None:
    add_item(db, "milk", "have")
    draft_id, _ = create_draft(db, user_id, "out of milk", [Change("milk", "out")])

    cancel_draft(db, draft_id, user_id)

    assert db.execute("SELECT status FROM drafts").fetchone() == ("cancelled",)
    assert db.execute("SELECT state FROM items WHERE name = 'milk'").fetchone() == ("have",)
    with pytest.raises(DraftClosedError):
        confirm_draft(db, draft_id, user_id)


def test_only_the_creator_can_confirm_or_cancel(db: psycopg.Connection, user_id: int) -> None:
    other_id = add_user(db, telegram_id=222, name="User 2")
    draft_id, _ = create_draft(db, user_id, "out of milk", [Change("milk", "out")])

    with pytest.raises(DraftNotFoundError):
        confirm_draft(db, draft_id, other_id)
    with pytest.raises(DraftNotFoundError):
        cancel_draft(db, draft_id, other_id)


def test_find_item_ignores_case_and_spaces(db: psycopg.Connection) -> None:
    add_item(db, "basmati rice", "have")

    item = find_item(db, "  Basmati   Rice ")

    assert item is not None and item.name == "basmati rice"


@pytest.mark.parametrize(
    ("state", "expected"),
    [("have", "Yes, we have rice."), ("low", "We're low on rice."), ("out", "No, we're out of rice.")],
)
def test_answer_have_for_known_item(db: psycopg.Connection, state: str, expected: str) -> None:
    add_item(db, "rice", state)

    assert answer_have(db, "rice") == expected


def test_answer_have_for_unknown_item(db: psycopg.Connection) -> None:
    assert answer_have(db, "rice") == "I don't know about rice yet."


# --- "what do we have?" (ADR 0029)


def stock(db: psycopg.Connection) -> None:
    for name, state in [
        ("rice", "have"),
        ("ghee", "low"),
        ("atta", "low"),
        ("milk", "out"),
        ("basmati rice", "have"),
    ]:
        add_item(db, name, state)


def test_list_groups_everything_low_first(db: psycopg.Connection) -> None:
    stock(db)

    assert answer_list(db) == (
        "Running low (2): atta, ghee\nFinished (1): milk\nIn stock (2): basmati rice, rice"
    )


def test_list_leaves_out_empty_groups(db: psycopg.Connection) -> None:
    add_item(db, "rice", "have")

    assert answer_list(db) == "In stock (1): rice"


def test_list_of_an_empty_pantry(db: psycopg.Connection) -> None:
    assert answer_list(db) == "The pantry is empty so far."


@pytest.mark.parametrize(
    ("state", "expected"),
    [("low", "Running low (2): atta, ghee"), ("out", "Finished (1): milk")],
)
def test_list_one_group(db: psycopg.Connection, state: str, expected: str) -> None:
    stock(db)

    assert answer_list(db, state) == expected


@pytest.mark.parametrize(
    ("state", "expected"), [("low", "Nothing is running low."), ("out", "Nothing is finished.")]
)
def test_list_one_group_with_nothing_in_it(db: psycopg.Connection, state: str, expected: str) -> None:
    add_item(db, "rice", "have")

    assert answer_list(db, state) == expected


def age_draft(db: psycopg.Connection, draft_id: int, hours: int) -> None:
    db.execute(
        "UPDATE drafts SET created_at = now() - make_interval(hours => %s) WHERE id = %s", (hours, draft_id)
    )


def test_new_draft_replaces_my_open_draft(db: psycopg.Connection, user_id: int) -> None:
    first, _ = create_draft(db, user_id, "out of milk", [Change("milk", "out")])

    second, replaced = create_draft(db, user_id, "out of eggs", [Change("eggs", "out")])

    assert replaced is True
    statuses = dict(db.execute("SELECT id, status FROM drafts").fetchall())
    assert statuses == {first: "cancelled", second: "pending"}


def test_other_users_draft_is_left_alone(db: psycopg.Connection, user_id: int) -> None:
    other_id = add_user(db, telegram_id=222, name="User 2")
    mine, _ = create_draft(db, user_id, "out of milk", [Change("milk", "out")])

    _, replaced = create_draft(db, other_id, "out of eggs", [Change("eggs", "out")])

    assert replaced is False
    assert db.execute("SELECT status FROM drafts WHERE id = %s", (mine,)).fetchone() == ("pending",)


def test_database_allows_one_open_draft_per_person(db: psycopg.Connection, user_id: int) -> None:
    create_draft(db, user_id, "out of milk", [Change("milk", "out")])

    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute(
            "INSERT INTO drafts (user_id, kind, source, proposed) VALUES (%s, 'text', '{}', '{}')", (user_id,)
        )


def test_draft_older_than_24_hours_expires(db: psycopg.Connection, user_id: int) -> None:
    add_item(db, "milk", "have")
    draft_id, _ = create_draft(db, user_id, "out of milk", [Change("milk", "out")])
    age_draft(db, draft_id, hours=25)

    with pytest.raises(DraftExpiredError):
        confirm_draft(db, draft_id, user_id)

    assert db.execute("SELECT status FROM drafts").fetchone() == ("expired",)
    assert db.execute("SELECT state FROM items WHERE name = 'milk'").fetchone() == ("have",)


def test_draft_at_23_hours_still_works(db: psycopg.Connection, user_id: int) -> None:
    draft_id, _ = create_draft(db, user_id, "out of milk", [Change("milk", "out")])
    age_draft(db, draft_id, hours=23)

    assert confirm_draft(db, draft_id, user_id) == [("milk", None, "out")]


def test_expired_draft_is_not_counted_as_replaced(db: psycopg.Connection, user_id: int) -> None:
    old, _ = create_draft(db, user_id, "out of milk", [Change("milk", "out")])
    age_draft(db, old, hours=25)

    _, replaced = create_draft(db, user_id, "out of eggs", [Change("eggs", "out")])

    assert replaced is False
    assert db.execute("SELECT status FROM drafts WHERE id = %s", (old,)).fetchone() == ("expired",)


def test_cancel_open_draft(db: psycopg.Connection, user_id: int) -> None:
    assert cancel_open_draft(db, user_id) is False

    create_draft(db, user_id, "out of milk", [Change("milk", "out")])

    assert cancel_open_draft(db, user_id) is True
    assert db.execute("SELECT status FROM drafts").fetchone() == ("cancelled",)
