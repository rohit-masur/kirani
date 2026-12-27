"""The Pi's backlog (design §10; ADR 0002, 0028): what waits on the Pi while the server is down,
and which jobs the bot is waiting on, so a Pi restart loses nothing."""

from pathlib import Path

import pytest

from kirani_bot.backlog import Backlog, Queued, Waiting


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "backlog.sqlite3"


def test_queued_items_come_out_oldest_first(path: Path) -> None:
    backlog = Backlog(path)
    first = backlog.queue_message(111, chat_id=9, message_id=5, text="out of milk")
    second = backlog.queue_receipt(111, chat_id=9, message_id=6, photos=["cGhvdG8x", "cGhvdG8y"])

    assert backlog.queued() == [
        Queued(first, 111, 9, 5, "message", "out of milk", []),
        Queued(second, 111, 9, 6, "receipt", None, ["cGhvdG8x", "cGhvdG8y"]),
    ]


def test_a_sent_item_leaves_the_queue(path: Path) -> None:
    backlog = Backlog(path)
    first = backlog.queue_message(111, 9, 5, "out of milk")
    backlog.queue_message(111, 9, 6, "bought eggs")

    backlog.remove(first)

    assert [q.text for q in backlog.queued()] == ["bought eggs"]
    assert backlog.has_queued()


def test_an_empty_backlog(path: Path) -> None:
    backlog = Backlog(path)

    assert backlog.queued() == [] and not backlog.has_queued() and backlog.waiting() == []


def test_jobs_being_waited_on(path: Path) -> None:
    backlog = Backlog(path)
    backlog.wait_on(41, 111, chat_id=9, message_id=5, kind="message")
    backlog.wait_on(42, 222, chat_id=8, message_id=7, kind="receipt")

    backlog.done_waiting(41)

    assert backlog.waiting() == [Waiting(42, 222, 8, 7, "receipt")]


def test_waiting_on_the_same_job_twice_is_one_entry(path: Path) -> None:
    backlog = Backlog(path)
    backlog.wait_on(41, 111, 9, 5, "message")
    backlog.wait_on(41, 111, 9, 5, "message")

    assert len(backlog.waiting()) == 1


def test_everything_survives_a_restart(path: Path) -> None:
    backlog = Backlog(path)
    backlog.queue_message(111, 9, 5, "out of milk")
    backlog.wait_on(41, 111, 9, 4, "message")
    backlog.close()

    reopened = Backlog(path)

    assert [q.text for q in reopened.queued()] == ["out of milk"]
    assert reopened.waiting() == [Waiting(41, 111, 9, 4, "message")]
