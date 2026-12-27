import base64
import json
from collections.abc import Callable
from datetime import date
from pathlib import Path

import psycopg
import pytest

from kirani_server.pantry import Change, create_draft
from kirani_server.receipt_drafts import UNREADABLE, handle_receipt
from kirani_server.users import add_user

SENT = date(2026, 12, 3)


def line(raw_text: str, price: float, discount: float = 0) -> dict:
    return {
        "raw_text": raw_text,
        "quantity": 1,
        "pack_size": None,
        "pack_unit": None,
        "line_price": price,
        "discount": discount,
    }


# 7.99 + 9.99 + (5.00 − 1.25) = 21.73
RECEIPT = {
    "store": "Costco",
    "date": "2026-11-29",
    "subtotal": None,
    "tax": None,
    "total": 21.73,
    "lines": [line("KS ORG EGGS 24CT", 7.99), line("FRESH ROSES", 9.99), line("SW CHEDDAR", 5.00, 1.25)],
}
MATCHES = json.dumps(
    {
        "lines": [
            {"line": 1, "item": "eggs", "pantry_item": True},
            {"line": 2, "item": "roses", "pantry_item": False},
            {"line": 3, "item": "cheddar", "pantry_item": True},
        ]
    }
)


@pytest.fixture
def me(db: psycopg.Connection) -> int:
    return add_user(db, telegram_id=111, name="User 1")


@pytest.fixture
def photo(tmp_path: Path) -> str:
    path = tmp_path / "1.jpg"
    path.write_bytes(b"jpeg bytes")
    return str(path)


def replies(*answers: str) -> Callable:
    """A fake model for either call (photos or text): hands out the saved answers in order."""
    queue = list(answers)
    return lambda *args: queue.pop(0)


def run(db: psycopg.Connection, me: int, photo: str, receipt: dict = RECEIPT, matches: str = MATCHES) -> dict:
    return handle_receipt(db, me, [photo], SENT, replies(json.dumps(receipt)), replies(matches))


def test_receipt_becomes_a_pending_draft(db: psycopg.Connection, me: int, photo: str) -> None:
    db.execute("INSERT INTO items (name, state) VALUES ('eggs', 'out')")

    got = run(db, me, photo)

    assert got["text"] == (
        "Costco, 29 Nov 2026 (new store)\n"
        "1. KS ORG EGGS 24CT → eggs: $7.99\n"
        "2. FRESH ROSES → skipped: $9.99\n"
        "3. SW CHEDDAR → cheddar (new item): $5.00 − $1.25\n"
        "Total $21.73"
    )
    kind, status, source, proposed = db.execute(
        "SELECT kind, status, source, proposed FROM drafts"
    ).fetchone()
    assert (kind, status, source) == ("receipt", "pending", {"photo_paths": [photo]})
    assert [(line["item"], line["skipped"]) for line in proposed["lines"]] == [
        ("eggs", False),
        (None, True),
        ("cheddar", False),
    ]
    assert proposed["lines"][2]["discount"] == "1.25"  # money as text, so JSON keeps it exact
    assert got["buttons"] == [
        {"label": "Save", "action": f"/drafts/{proposed_id(db)}/confirm"},
        {"label": "Fix", "action": f"/drafts/{proposed_id(db)}/fix"},
        {"label": "Cancel", "action": f"/drafts/{proposed_id(db)}/cancel"},
    ]


def proposed_id(db: psycopg.Connection) -> int:
    return db.execute("SELECT id FROM drafts").fetchone()[0]


def test_known_store_is_not_marked_new(db: psycopg.Connection, me: int, photo: str) -> None:
    db.execute("INSERT INTO stores (name) VALUES ('COSTCO')")

    # The store's own name is shown, not the printed one (ADR 0025).
    assert run(db, me, photo)["text"].startswith("COSTCO, 29 Nov 2026\n")


def test_same_store_date_and_total_warns_of_a_duplicate(db: psycopg.Connection, me: int, photo: str) -> None:
    store = db.execute("INSERT INTO stores (name) VALUES ('Costco') RETURNING id").fetchone()[0]
    draft = create_draft(db, me, "old", [])[0]
    db.execute(
        "INSERT INTO receipts (store_id, purchased_on, total, photo_paths, draft_id, created_by)"
        " VALUES (%s, '2026-11-29', 21.73, '{}', %s, %s)",
        (store, draft, me),
    )

    assert "Looks like a receipt you already saved." in run(db, me, photo)["text"]


def test_receipt_replaces_an_open_draft(db: psycopg.Connection, me: int, photo: str) -> None:
    create_draft(db, me, "out of milk", [Change("milk", "out")])

    assert run(db, me, photo)["text"].startswith("Previous draft cancelled.\n\nCostco")


def test_warnings_for_an_unclear_date_and_a_total_that_doesnt_add_up(
    db: psycopg.Connection, me: int, photo: str
) -> None:
    text = run(db, me, photo, RECEIPT | {"date": "2027-01-01", "total": 99.00})["text"]

    assert "Costco, 3 Dec 2026" in text
    assert "Date unclear" in text and "don't add up" in text


def test_photos_are_sent_to_the_model(db: psycopg.Connection, me: int, photo: str) -> None:
    seen = []

    def vision(prompt: str, schema: dict, images: list[str]) -> str:
        seen.extend(images)
        return json.dumps(RECEIPT)

    handle_receipt(db, me, [photo], SENT, vision, replies(MATCHES))

    assert seen == [base64.b64encode(b"jpeg bytes").decode()]


def test_unreadable_receipt_makes_no_draft(db: psycopg.Connection, me: int, photo: str) -> None:
    got = handle_receipt(db, me, [photo], SENT, replies("garbage", "garbage"), replies())

    assert got["text"] == UNREADABLE
    assert db.execute("SELECT count(*) FROM drafts").fetchone() == (0,)


def test_unmatched_names_still_make_a_draft(db: psycopg.Connection, me: int, photo: str) -> None:
    # Matching failed twice: the lines show as printed, without items; Fix (5d) can name them.
    got = handle_receipt(db, me, [photo], SENT, replies(json.dumps(RECEIPT)), replies("x", "y"))

    assert "1. KS ORG EGGS 24CT → ?: $7.99" in got["text"]
