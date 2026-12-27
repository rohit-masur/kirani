"""Fix on a receipt draft: which item a line is (5d-1), the store and the date (5d-2) (ADR 0020, 0025)."""

import json
from datetime import date

import psycopg
import pytest
from test_receipt_save import EGGS, ROSES, draft, line, proposed

from kirani_server import messages, receipt_fix
from kirani_server.matching import find_store
from kirani_server.parsing import CouldNotParseError
from kirani_server.receipt_drafts import DUPLICATE, draft_text
from kirani_server.receipt_fix import parse_receipt_fix
from kirani_server.receipt_save import save_receipt
from kirani_server.users import add_user

SALAD = line("ORG MEDITERR", None, "6.99")  # the model couldn't name it: "?"
DRAFT = proposed(EGGS, SALAD, ROSES)


def edits(*items: dict) -> str:
    return json.dumps({"edits": list(items)})


def answers(*replies: str) -> tuple[list[str], object]:
    """A stand-in model that gives these replies in turn, and the prompts it was sent."""
    prompts: list[str] = []
    queue = list(replies)

    def ask(prompt: str, _schema: dict) -> str:
        prompts.append(prompt)
        return queue.pop(0)

    return prompts, ask


def fix(correction: str, *replies: str, known: list[str] | None = None) -> dict:
    _, ask = answers(*replies)
    return parse_receipt_fix(correction, DRAFT, known or ["eggs"], ask)


def targets(got: dict) -> list[tuple]:
    return [(line["item"], line["skipped"], line["new_item"]) for line in got["lines"]]


# --- the edits, applied by Python (no database)


def test_a_line_becomes_a_new_item() -> None:
    got = fix("2 is salad kit", edits({"action": "item", "line": 2, "item": "Salad Kit"}))

    assert targets(got) == [("eggs", False, False), ("salad kit", False, True), (None, True, False)]
    assert got["lines"][1]["line_price"] == "6.99"  # everything else on the line is kept


def test_a_line_becomes_an_item_we_track() -> None:
    got = fix("2 is eggs", edits({"action": "item", "line": 2, "item": "eggs"}))

    assert targets(got)[1] == ("eggs", False, False)


def test_skip_and_unknown() -> None:
    got = fix(
        "skip 1, not sure what 2 is", edits({"action": "skip", "line": 1}, {"action": "unknown", "line": 2})
    )

    assert targets(got) == [(None, True, False), (None, False, False), (None, True, False)]


def test_naming_a_skipped_line_unskips_it() -> None:
    got = fix("3 is roses", edits({"action": "item", "line": 3, "item": "roses"}))

    assert targets(got)[2] == ("roses", False, True)


def test_the_draft_itself_is_not_changed() -> None:
    fix("skip 1", edits({"action": "skip", "line": 1}))

    assert DRAFT["lines"][0]["item"] == "eggs"


@pytest.mark.parametrize(
    "bad",
    [
        edits({"action": "skip", "line": 9}),  # no line 9
        edits({"action": "item", "line": 2, "item": "low"}),  # a state, not an item
        edits({"action": "item", "line": 2}),  # no item named
        edits({"action": "rename", "line": 2, "item": "salad kit"}),  # not a receipt edit
        edits(),  # nothing to change
        edits({"action": "date", "date": "2099-01-01"}),  # in the future
        edits({"action": "date", "date": "29 Nov"}),  # not a date
        edits({"action": "store", "name": "  "}),  # no store named
    ],
)
def test_a_bad_reply_is_asked_again_then_given_up(bad: str) -> None:
    prompts, ask = answers(bad, bad)

    with pytest.raises(CouldNotParseError):
        parse_receipt_fix("fix it", DRAFT, [], ask)
    assert "Your previous reply was rejected" in prompts[1]


def test_the_prompt_numbers_the_lines() -> None:
    prompts, ask = answers(edits({"action": "skip", "line": 1}))

    parse_receipt_fix("skip the eggs", DRAFT, ["eggs", "milk"], ask)

    assert "1. KS ORG EGGS 24CT -> eggs" in prompts[0]
    assert "2. ORG MEDITERR -> ?" in prompts[0]
    assert "3. FRESH ROSES -> skipped" in prompts[0]
    assert "eggs, milk" in prompts[0] and '"skip the eggs"' in prompts[0]


def test_the_store_and_the_date() -> None:
    got = fix(
        "store is safeway, bought on the 28th",
        edits({"action": "store", "name": " Safeway "}, {"action": "date", "date": "2026-11-28"}),
    )

    assert (got["store"], got["date"], got["date_unclear"]) == ("Safeway", "2026-11-28", False)
    assert got["lines"] == DRAFT["lines"]


def test_the_prompt_shows_the_store_and_date() -> None:
    prompts, ask = answers(edits({"action": "skip", "line": 1}))

    parse_receipt_fix("skip 1", DRAFT, [], ask, known_stores=["Costco", "Safeway"], today=date(2026, 12, 8))

    assert "Store: Costco (new store)" in prompts[0] and "Date: 2026-11-29" in prompts[0]
    assert "Stores we know: Costco, Safeway" in prompts[0] and "Today: 2026-12-08" in prompts[0]


# --- the flow: Fix button, the next message, /cancel, Save


@pytest.fixture
def me(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=111, name="User 1")


def model_fixes(monkeypatch: pytest.MonkeyPatch, *replies: str) -> None:
    _, ask = answers(*replies)
    monkeypatch.setattr(
        messages,
        "parse_receipt_fix",
        lambda correction, current, known, **kw: parse_receipt_fix(correction, current, known, ask, **kw),
    )


def buttons(draft_id: int) -> list[dict[str, str]]:
    return [
        {"label": "Save", "action": f"/drafts/{draft_id}/confirm"},
        {"label": "Fix", "action": f"/drafts/{draft_id}/fix"},
        {"label": "Cancel", "action": f"/drafts/{draft_id}/cancel"},
    ]


def stored(db: psycopg.Connection, draft_id: int) -> tuple:
    return db.execute(
        "SELECT status, proposed, fixing_since IS NOT NULL FROM drafts WHERE id = %s", (draft_id,)
    ).fetchone()


def test_fix_shows_the_draft_and_asks_for_the_correction(db: psycopg.Connection, me: int) -> None:
    draft_id = draft(db, me, DRAFT)

    got = messages.fix_button(db, draft_id, me)

    assert got == messages.reply(
        draft_text(DRAFT) + "\n\n" + messages.RECEIPT_FIX_PROMPT, [messages.CANCEL_FIX]
    )
    assert stored(db, draft_id)[2]  # waiting for the correction


def test_the_next_message_corrects_the_draft(
    db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    draft_id = draft(db, me, DRAFT)
    messages.fix_button(db, draft_id, me)
    model_fixes(monkeypatch, edits({"action": "item", "line": 2, "item": "salad kit"}))

    got = messages.handle_message(db, me, "2 is salad kit")

    status, saved, fixing = stored(db, draft_id)
    assert (status, fixing) == ("pending", False)
    assert saved["lines"][1]["item"] == "salad kit"
    assert got == messages.reply(draft_text(saved), buttons(draft_id))
    assert "2. ORG MEDITERR → salad kit (new item): $6.99" in got["text"]


def test_a_fix_that_cant_be_followed_stays_open(
    db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    draft_id = draft(db, me, DRAFT)
    messages.fix_button(db, draft_id, me)
    model_fixes(monkeypatch, edits(), edits())

    got = messages.handle_message(db, me, "hmm")

    assert got == messages.reply(messages.RECEIPT_FIX_REPHRASE, [messages.CANCEL_FIX])
    assert stored(db, draft_id)[1:] == (DRAFT, True)


def test_after_ten_minutes_a_message_is_not_a_fix(
    db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    draft_id = draft(db, me, DRAFT)
    messages.fix_button(db, draft_id, me)
    db.execute("UPDATE drafts SET fixing_since = now() - interval '11 minutes'")
    monkeypatch.setattr(
        messages, "parse_message", lambda text, items: (_ for _ in ()).throw(CouldNotParseError("x"))
    )

    assert messages.handle_message(db, me, "skip 3") == messages.reply(messages.REPHRASE)
    assert stored(db, draft_id)[1] == DRAFT


def test_cancel_during_a_fix_keeps_the_draft(db: psycopg.Connection, me: int) -> None:
    draft_id = draft(db, me, DRAFT)
    messages.fix_button(db, draft_id, me)

    got = messages.cancel_open(db, me)

    assert got == messages.reply(
        "Fix cancelled. The draft is as it was:\n\n" + draft_text(DRAFT), buttons(draft_id)
    )
    assert stored(db, draft_id) == ("pending", DRAFT, False)


def test_fix_on_a_saved_draft_is_refused(db: psycopg.Connection, me: int) -> None:
    draft_id = draft(db, me, DRAFT)
    save_receipt(db, draft_id, me)

    with pytest.raises(receipt_fix.pantry.DraftClosedError):
        messages.fix_button(db, draft_id, me)


def test_fix_on_an_expired_draft(db: psycopg.Connection, me: int) -> None:
    draft_id = draft(db, me, DRAFT)
    db.execute("UPDATE drafts SET created_at = now() - interval '25 hours'")

    assert messages.fix_button(db, draft_id, me) == messages.reply(messages.EXPIRED)


def test_fix_on_someone_elses_draft_is_not_found(db: psycopg.Connection, me: int) -> None:
    other = add_user(db, telegram_id=222, name="User 2")

    with pytest.raises(receipt_fix.pantry.DraftNotFoundError):
        messages.fix_button(db, draft(db, me, DRAFT), other)


def test_save_after_a_fix_saves_and_learns_the_correction(
    db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    draft_id = draft(db, me, DRAFT)
    messages.fix_button(db, draft_id, me)
    model_fixes(monkeypatch, edits({"action": "item", "line": 2, "item": "salad kit"}))
    messages.handle_message(db, me, "2 is salad kit")

    messages.save(db, draft_id, me)

    assert db.execute(
        "SELECT i.name FROM receipt_lines l JOIN items i ON i.id = l.item_id WHERE l.line_no = 2"
    ).fetchone() == ("salad kit",)
    assert db.execute(
        "SELECT i.name FROM store_aliases a JOIN items i ON i.id = a.item_id WHERE a.raw_key = 'ORG MEDITERR'"
    ).fetchone() == ("salad kit",)


# --- store names (finding 7): fix the store once, recognized from then on

WHOLESALE = {**DRAFT, "store": "COSTCO WHOLESALE", "printed_store": "COSTCO WHOLESALE"}


def fix_draft(
    db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch, body: dict, *replies: str
) -> int:
    draft_id = draft(db, me, body)
    messages.fix_button(db, draft_id, me)
    model_fixes(monkeypatch, *replies)
    messages.handle_message(db, me, "a correction")
    return draft_id


def test_fixing_the_store_to_one_we_know(
    db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.execute("INSERT INTO stores (name) VALUES ('Costco')")

    draft_id = fix_draft(db, me, monkeypatch, WHOLESALE, edits({"action": "store", "name": "costco"}))

    saved = stored(db, draft_id)[1]
    assert (saved["store"], saved["new_store"], saved["printed_store"]) == (
        "Costco",
        False,
        "COSTCO WHOLESALE",
    )
    assert draft_text(saved).startswith("Costco, 29 Nov 2026\n")  # no "(new store)"


def test_save_remembers_the_printed_name(
    db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    costco = db.execute("INSERT INTO stores (name) VALUES ('Costco') RETURNING id").fetchone()[0]
    draft_id = fix_draft(db, me, monkeypatch, WHOLESALE, edits({"action": "store", "name": "Costco"}))

    messages.save(db, draft_id, me)

    assert db.execute("SELECT count(*) FROM stores").fetchone()[0] == 1  # no second Costco
    assert db.execute("SELECT raw_key, store_id FROM store_names").fetchall() == [
        ("COSTCO WHOLESALE", costco)
    ]
    assert find_store(db, "Costco  Wholesale") == (costco, "Costco")  # the next receipt finds it


def test_a_store_printed_under_its_own_name_teaches_nothing(db: psycopg.Connection, me: int) -> None:
    save_receipt(db, draft(db, me, {**DRAFT, "store": "Costco", "printed_store": "COSTCO"}), me)

    assert db.execute("SELECT count(*) FROM store_names").fetchone()[0] == 0


def test_undo_keeps_the_store_name(db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch) -> None:
    db.execute("INSERT INTO stores (name) VALUES ('Costco')")
    messages.save(
        db, fix_draft(db, me, monkeypatch, WHOLESALE, edits({"action": "store", "name": "Costco"})), me
    )

    messages.undo_command(db, me)

    assert db.execute("SELECT count(*) FROM store_names").fetchone()[0] == 1


def test_a_date_fix_checks_for_a_duplicate_again(
    db: psycopg.Connection, me: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_receipt(
        db, draft(db, me, {**DRAFT, "date": "2026-11-28"}), me
    )  # same store and total, a day earlier
    body = {**DRAFT, "new_store": False, "date_unclear": True}

    draft_id = fix_draft(db, me, monkeypatch, body, edits({"action": "date", "date": "2026-11-28"}))

    saved = stored(db, draft_id)[1]
    assert (saved["duplicate"], saved["date_unclear"]) == (True, False)
    assert DUPLICATE in draft_text(saved)
