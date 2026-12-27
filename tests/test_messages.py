import psycopg
import pytest

from kirani_server import messages
from kirani_server.messages import handle_message
from kirani_server.pantry import Change, DraftNotFoundError, create_draft
from kirani_server.parsing import CouldNotParseError, ParsedMessage, Question
from kirani_server.users import add_user


@pytest.fixture
def user_id(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=111, name="User 1")


def model_says(monkeypatch: pytest.MonkeyPatch, parsed: ParsedMessage | Exception) -> list[list[str]]:
    """Replace the real parser for this test; records the known-items list it was given."""
    seen: list[list[str]] = []

    def fake_parse(message: str, known_items: list[str]) -> ParsedMessage:
        seen.append(known_items)
        if isinstance(parsed, Exception):
            raise parsed
        return parsed

    monkeypatch.setattr(messages, "parse_message", fake_parse)
    return seen


def update(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch, text: str, *changes: Change
) -> dict:
    model_says(monkeypatch, ParsedMessage("update", list(changes), None))
    return handle_message(db, user_id, text)


def latest_draft(db: psycopg.Connection) -> int:
    return db.execute("SELECT max(id) FROM drafts").fetchone()[0]


def state(db: psycopg.Connection, name: str) -> str | None:
    row = db.execute("SELECT state FROM items WHERE name = %s", (name,)).fetchone()
    return row[0] if row else None


# --- updates save at once (ADR 0019)


def test_update_saves_at_once_with_an_undo_button(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('milk', 'have')")
    seen = model_says(
        monkeypatch, ParsedMessage("update", [Change("milk", "out"), Change("paneer", "have")], None)
    )

    reply = handle_message(db, user_id, "out of milk, bought paneer")

    draft_id = latest_draft(db)
    assert reply == {
        "text": "Saved:\n• Milk: finished (was in stock)\n• Paneer: in stock (new item)",
        "buttons": [
            {"label": "Undo", "action": f"/drafts/{draft_id}/undo"},
            {"label": "Fix", "action": f"/drafts/{draft_id}/fix"},
        ],
    }
    assert seen == [["milk"]]  # the model was told which items we already track
    assert (state(db, "milk"), state(db, "paneer")) == ("out", "have")
    assert db.execute("SELECT status, source FROM drafts").fetchone() == (
        "confirmed",
        {"text": "out of milk, bought paneer"},
    )


def test_update_that_changes_nothing(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('milk', 'have')")

    reply = update(db, user_id, monkeypatch, "we have milk", Change("milk", "have"))

    assert reply == {"text": "Nothing to change: that's already how the pantry is.", "buttons": []}
    assert db.execute("SELECT count(*) FROM change_log").fetchone() == (0,)


def test_update_leaves_a_pending_draft_alone(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    pending_id, _ = create_draft(
        db, user_id, "a receipt", [Change("rice", "have")]
    )  # stands in for a slice 5 receipt

    update(db, user_id, monkeypatch, "out of milk", Change("milk", "out"))

    assert db.execute("SELECT status FROM drafts WHERE id = %s", (pending_id,)).fetchone() == ("pending",)


# --- questions and other messages


def test_have_question_is_answered_without_saving(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('rice', 'low')")
    model_says(monkeypatch, ParsedMessage("question", [], Question("have", "rice")))

    reply = handle_message(db, user_id, "do we have rice?")

    assert reply == {"text": "We're low on rice.", "buttons": []}
    assert db.execute("SELECT count(*) FROM drafts").fetchone() == (0,)


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("list_all", "Running low (1): rice\nIn stock (1): salt"),
        ("list_low", "Running low (1): rice"),
        ("list_out", "Nothing is finished."),
    ],
)
def test_list_question_lists_the_pantry(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch, kind: str, expected: str
) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('rice', 'low'), ('salt', 'have')")
    model_says(monkeypatch, ParsedMessage("question", [], Question(kind, "")))

    assert handle_message(db, user_id, "what do we have?") == {"text": expected, "buttons": []}


def test_unknown_message_gets_help(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_says(monkeypatch, ParsedMessage("unknown", [], None))

    assert handle_message(db, user_id, "thanks!") == {"text": messages.HELP, "buttons": []}


def test_unreadable_message_asks_to_rephrase(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_says(monkeypatch, CouldNotParseError("bad reply twice"))

    assert handle_message(db, user_id, "???") == {"text": messages.REPHRASE, "buttons": []}
    assert db.execute("SELECT count(*) FROM drafts").fetchone() == (0,)


# --- Undo: the button or /undo, acting at once, latest change only (ADR 0019)


def test_undo_button_undoes_that_change(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('milk', 'have')")
    update(
        db,
        user_id,
        monkeypatch,
        "out of milk, bought paneer",
        Change("milk", "out"),
        Change("paneer", "have"),
    )

    reply = messages.undo_button(db, latest_draft(db), user_id)

    assert reply == {
        "text": "Undone:\n• Milk: back to in stock\n• Paneer: removed from the pantry",
        "buttons": [],
    }
    assert (state(db, "milk"), state(db, "paneer")) == ("have", None)


def test_undo_command_undoes_my_latest_change(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    update(db, user_id, monkeypatch, "bought atta", Change("atta", "have"))
    update(db, user_id, monkeypatch, "atta is low", Change("atta", "low"))

    assert messages.undo_command(db, user_id)["text"] == "Undone:\n• Atta: back to in stock"


def test_undo_button_on_an_older_change(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    update(db, user_id, monkeypatch, "bought atta", Change("atta", "have"))
    older = latest_draft(db)
    update(db, user_id, monkeypatch, "bought ghee", Change("ghee", "have"))

    assert messages.undo_button(db, older, user_id) == {"text": messages.NOT_LATEST, "buttons": []}
    assert state(db, "atta") == "have"


def test_undo_button_tapped_twice(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    update(db, user_id, monkeypatch, "bought atta", Change("atta", "have"))
    saved = latest_draft(db)
    messages.undo_button(db, saved, user_id)

    assert messages.undo_button(db, saved, user_id) == {
        "text": "That change was already undone.",
        "buttons": [],
    }


def test_undo_again_brings_it_back(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    update(db, user_id, monkeypatch, "bought poha", Change("poha", "have"))
    messages.undo_command(db, user_id)

    assert messages.undo_command(db, user_id)["text"] == "Undone:\n• Poha: back in the pantry, in stock"
    assert state(db, "poha") == "have"


def test_undo_leaves_items_changed_since(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    update(db, user_id, monkeypatch, "out of milk and eggs", Change("milk", "out"), Change("eggs", "out"))
    db.execute("UPDATE items SET state = 'have' WHERE name = 'milk'")  # someone restocked since

    reply = messages.undo_command(db, user_id)

    assert (
        reply["text"]
        == "Undone:\n• Eggs: removed from the pantry\n\n• Milk: left as is (changed since, now in stock)"
    )
    assert state(db, "milk") == "have"


def test_undo_when_everything_changed_since(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    update(db, user_id, monkeypatch, "out of milk", Change("milk", "out"))
    db.execute("UPDATE items SET state = 'have' WHERE name = 'milk'")

    assert messages.undo_command(db, user_id)["text"] == (
        "Your last change can't be undone: everything in it was changed since."
    )


def test_undo_with_nothing_saved(db: psycopg.Connection, user_id: int) -> None:
    assert messages.undo_command(db, user_id) == {
        "text": "Nothing to undo: you haven't changed anything yet.",
        "buttons": [],
    }


def test_undo_button_on_someone_elses_change(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    other_id = add_user(db, telegram_id=222, name="User 2")
    update(db, user_id, monkeypatch, "bought atta", Change("atta", "have"))

    with pytest.raises(DraftNotFoundError):
        messages.undo_button(db, latest_draft(db), other_id)


# --- pending drafts (receipts will use these in slice 5)


def pending(db: psycopg.Connection, user_id: int) -> int:
    db.execute("INSERT INTO items (name, state) VALUES ('milk', 'have')")
    draft_id, _ = create_draft(
        db, user_id, "out of milk, bought paneer", [Change("milk", "out"), Change("paneer", "have")]
    )
    return draft_id


def test_saving_a_pending_draft(db: psycopg.Connection, user_id: int) -> None:
    assert messages.save(db, pending(db, user_id), user_id) == {
        "text": "Saved:\n• Milk: finished (was in stock)\n• Paneer: in stock (new item)",
        "buttons": [],
    }


def test_cancelling_a_pending_draft(db: psycopg.Connection, user_id: int) -> None:
    assert messages.cancel(db, pending(db, user_id), user_id) == {
        "text": "Cancelled. Nothing was changed.",
        "buttons": [],
    }


def test_tapping_an_expired_draft_says_so(db: psycopg.Connection, user_id: int) -> None:
    draft_id = pending(db, user_id)
    db.execute("UPDATE drafts SET created_at = now() - interval '25 hours'")

    assert messages.save(db, draft_id, user_id) == {"text": messages.EXPIRED, "buttons": []}
    assert messages.cancel(db, draft_id, user_id) == {"text": messages.EXPIRED, "buttons": []}


def test_cancel_command(db: psycopg.Connection, user_id: int) -> None:
    assert messages.cancel_open(db, user_id) == {"text": "Nothing to cancel.", "buttons": []}

    pending(db, user_id)

    assert messages.cancel_open(db, user_id) == {"text": "Cancelled. Nothing was changed.", "buttons": []}


# --- Fix: on the latest change, correction within 10 minutes (ADR 0019)


def fix_says(monkeypatch: pytest.MonkeyPatch, result: list[Change] | Exception) -> list[tuple]:
    """Replace the real fix parser; records (correction, current changes) it was given."""
    seen: list[tuple] = []

    def fake_fix(correction: str, current: list[Change], known_items: list[str]) -> list[Change]:
        seen.append((correction, current))
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(messages, "parse_fix", fake_fix)
    return seen


def saved_then_fix(db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch) -> tuple[int, dict]:
    """Milk was in stock; "out of milk, bought paneer" is saved; then Fix is tapped."""
    db.execute("INSERT INTO items (name, state) VALUES ('milk', 'have')")
    update(
        db,
        user_id,
        monkeypatch,
        "out of milk, bought paneer",
        Change("milk", "out"),
        Change("paneer", "have"),
    )
    saved = latest_draft(db)
    return saved, messages.fix_button(db, saved, user_id)


def test_tapping_fix_asks_what_to_change(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, reply = saved_then_fix(db, user_id, monkeypatch)

    assert reply == {
        "text": "• Milk: finished\n• Paneer: in stock\n\n" + messages.FIX_PROMPT,
        "buttons": [{"label": "Cancel", "action": "/cancel"}],
    }


def test_next_message_corrects_the_change(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    _saved, _ = saved_then_fix(db, user_id, monkeypatch)
    seen = fix_says(monkeypatch, [Change("milk", "low"), Change("paneer", "have")])

    reply = handle_message(db, user_id, "milk is low, not out")

    new = latest_draft(db)
    assert seen == [("milk is low, not out", [Change("milk", "out"), Change("paneer", "have")])]
    assert reply == {
        "text": "Fixed:\n• Milk: running low (was in stock)\n• Paneer: in stock (new item)",
        "buttons": [
            {"label": "Undo", "action": f"/drafts/{new}/undo"},
            {"label": "Fix", "action": f"/drafts/{new}/fix"},
        ],
    }
    assert (state(db, "milk"), state(db, "paneer")) == ("low", "have")
    assert db.execute("SELECT source FROM drafts WHERE id = %s", (new,)).fetchone() == (
        {"text": "out of milk, bought paneer", "fix": "milk is low, not out"},
    )


def test_fix_that_removes_an_item(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved_then_fix(db, user_id, monkeypatch)
    fix_says(monkeypatch, [Change("milk", "out")])

    reply = handle_message(db, user_id, "no paneer")

    assert reply["text"] == "Fixed:\n• Milk: finished (was in stock)\n• Paneer: removed from the pantry"
    assert state(db, "paneer") is None


def test_fix_that_removes_everything(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved_then_fix(db, user_id, monkeypatch)
    fix_says(monkeypatch, [])

    reply = handle_message(db, user_id, "ignore that, wrong chat")

    assert reply == {
        "text": "Fixed:\n• Milk: back to in stock\n• Paneer: removed from the pantry",
        "buttons": [],
    }
    assert (state(db, "milk"), state(db, "paneer")) == ("have", None)


def test_undo_after_a_fix_takes_back_the_whole_thing(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved_then_fix(db, user_id, monkeypatch)
    fix_says(monkeypatch, [Change("milk", "low"), Change("paneer", "have")])
    handle_message(db, user_id, "milk is low, not out")

    messages.undo_command(db, user_id)

    assert (state(db, "milk"), state(db, "paneer")) == ("have", None)


def test_after_ten_minutes_a_message_is_a_normal_update(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved_then_fix(db, user_id, monkeypatch)
    db.execute("UPDATE drafts SET fixing_since = now() - interval '11 minutes'")

    reply = update(db, user_id, monkeypatch, "bought eggs", Change("eggs", "have"))

    assert reply["text"] == "Saved:\n• Eggs: in stock (new item)"


def test_cancel_ends_the_fix(db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch) -> None:
    saved, _ = saved_then_fix(db, user_id, monkeypatch)

    reply = messages.cancel_open(db, user_id)

    assert reply == {
        "text": "Fix cancelled. Your change stays as it was:\n• Milk: finished\n• Paneer: in stock",
        "buttons": [
            {"label": "Undo", "action": f"/drafts/{saved}/undo"},
            {"label": "Fix", "action": f"/drafts/{saved}/fix"},
        ],
    }
    assert update(db, user_id, monkeypatch, "bought eggs", Change("eggs", "have"))["text"].startswith(
        "Saved:"
    )


def test_undo_ends_the_fix(db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch) -> None:
    saved_then_fix(db, user_id, monkeypatch)
    messages.undo_command(db, user_id)

    assert update(db, user_id, monkeypatch, "bought eggs", Change("eggs", "have"))["text"].startswith(
        "Saved:"
    )


def test_unreadable_fix_keeps_waiting(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved_then_fix(db, user_id, monkeypatch)
    fix_says(monkeypatch, CouldNotParseError("bad twice"))

    reply = handle_message(db, user_id, "???")

    assert reply == {"text": messages.FIX_REPHRASE, "buttons": [{"label": "Cancel", "action": "/cancel"}]}
    seen = fix_says(monkeypatch, [Change("milk", "low"), Change("paneer", "have")])
    handle_message(db, user_id, "milk is low")
    assert len(seen) == 1  # still treated as the fix


def test_fix_on_an_older_change(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    update(db, user_id, monkeypatch, "bought atta", Change("atta", "have"))
    older = latest_draft(db)
    update(db, user_id, monkeypatch, "bought ghee", Change("ghee", "have"))

    assert messages.fix_button(db, older, user_id) == {"text": messages.NOT_LATEST, "buttons": []}


def test_fix_on_an_undone_change(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    update(db, user_id, monkeypatch, "bought atta", Change("atta", "have"))
    saved = latest_draft(db)
    messages.undo_button(db, saved, user_id)

    assert messages.fix_button(db, saved, user_id) == {
        "text": "That change was already undone.",
        "buttons": [],
    }


def test_fix_on_someone_elses_change(
    db: psycopg.Connection, user_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    other_id = add_user(db, telegram_id=222, name="User 2")
    update(db, user_id, monkeypatch, "bought atta", Change("atta", "have"))

    with pytest.raises(DraftNotFoundError):
        messages.fix_button(db, latest_draft(db), other_id)
