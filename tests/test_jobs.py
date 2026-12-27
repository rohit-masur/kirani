from datetime import date

import psycopg
import pytest

from kirani_server import jobs
from kirani_server.jobs import (
    JobNotFoundError,
    JobNotRetryableError,
    create_message_job,
    create_receipt_job,
    get_job,
    requeue_interrupted,
    retry_job,
    run_next_job,
    run_pending,
)
from kirani_server.model import ModelError
from kirani_server.users import add_user


def test_same_message_twice_gives_same_job(db: psycopg.Connection) -> None:
    user_id = add_user(db, telegram_id=111, name="User 1")

    first = create_message_job(db, user_id, telegram_message_id=5, text="hello")
    second = create_message_job(db, user_id, telegram_message_id=5, text="hello")

    assert first == second
    assert db.execute("SELECT count(*) FROM jobs").fetchone() == (1,)


def test_worker_stores_the_reply(db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    user_id = add_user(db, telegram_id=111, name="User 1")
    job_id = create_message_job(db, user_id, telegram_message_id=5, text="hello")
    calls = []

    def fake_handle(conn: psycopg.Connection, uid: int, text: str) -> dict:
        calls.append((uid, text))
        return {"text": "reply", "buttons": []}

    monkeypatch.setattr(jobs, "handle_message", fake_handle)

    assert run_next_job(db) is True

    job = get_job(db, job_id)
    assert job is not None
    assert (job.status, job.attempts, job.result) == ("done", 1, {"text": "reply", "buttons": []})
    assert calls == [(user_id, "hello")]


def failing(monkeypatch: pytest.MonkeyPatch, *errors: Exception) -> None:
    """The handler raises these in turn, then answers normally."""
    queue = list(errors)

    def handle(conn: psycopg.Connection, uid: int, text: str) -> dict:
        if queue:
            raise queue.pop(0)
        return {"text": "reply", "buttons": []}

    monkeypatch.setattr(jobs, "handle_message", handle)


def retry_button(job_id: int) -> list[dict[str, str]]:
    return [{"label": "Retry", "action": f"/jobs/{job_id}/retry"}]


def new_job(db: psycopg.Connection) -> tuple[int, int]:
    user_id = add_user(db, telegram_id=111, name="User 1")
    return user_id, create_message_job(db, user_id, telegram_message_id=5, text="hello")


def test_a_failed_job_is_tried_once_more_by_itself(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, job_id = new_job(db)
    failing(monkeypatch, RuntimeError("blip"))

    run_next_job(db)
    job = get_job(db, job_id)
    assert job is not None and (job.status, job.attempts) == ("pending", 1)  # waiting for its second try

    run_next_job(db)
    job = get_job(db, job_id)
    assert job is not None and (job.status, job.attempts, job.result) == (
        "done",
        2,
        {"text": "reply", "buttons": []},
    )


def test_after_two_failures_the_reply_gives_the_reason_and_retry(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, job_id = new_job(db)
    failing(monkeypatch, RuntimeError("bug"), RuntimeError("bug"))

    run_next_job(db)
    run_next_job(db)

    job = get_job(db, job_id)
    assert job is not None and job.status == "failed"
    assert job.result == {
        "text": "Sorry, that didn't work: something went wrong on the server.",
        "buttons": retry_button(job_id),
        "error": "bug",
    }


def test_a_model_failure_says_so(db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    _, job_id = new_job(db)
    failing(monkeypatch, ModelError("timed out"), ModelError("timed out"))

    run_next_job(db)
    run_next_job(db)

    job = get_job(db, job_id)
    assert job is not None and job.result is not None
    assert (
        job.result["text"]
        == "Sorry, that didn't work: the model didn't answer (it may be busy or not running)."
    )


def test_retry_tries_once_more(db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    user_id, job_id = new_job(db)
    failing(monkeypatch, RuntimeError("bug"), RuntimeError("bug"), RuntimeError("bug"))
    run_next_job(db)
    run_next_job(db)

    assert retry_job(db, job_id, user_id) == {"text": "Trying again…", "buttons": [], "job_id": job_id}
    run_next_job(db)

    job = get_job(db, job_id)
    assert job is not None and job.status == "failed"  # one more try only, then the Retry button again


def test_only_a_failed_job_can_be_retried(db: psycopg.Connection) -> None:
    user_id, job_id = new_job(db)

    with pytest.raises(JobNotRetryableError):
        retry_job(db, job_id, user_id)


def test_someone_elses_job_cant_be_retried(db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    _, job_id = new_job(db)
    other = add_user(db, telegram_id=222, name="User 2")

    with pytest.raises(JobNotFoundError):
        retry_job(db, job_id, other)


def test_jobs_interrupted_by_a_restart_run_again(db: psycopg.Connection) -> None:
    user_id, first = new_job(db)
    second = create_message_job(db, user_id, telegram_message_id=6, text="again")
    db.execute("UPDATE jobs SET status = 'running', attempts = 1 WHERE id = %s", (first,))
    db.execute("UPDATE jobs SET status = 'running', attempts = 2 WHERE id = %s", (second,))

    assert requeue_interrupted(db) == 2

    one, two = get_job(db, first), get_job(db, second)
    assert one is not None and one.status == "pending"
    # Already tried twice (it may be what stopped the service): failed, with Retry.
    assert two is not None and two.status == "failed" and two.result is not None
    assert two.result["buttons"] == retry_button(second)


def test_worker_with_nothing_pending_does_nothing(db: psycopg.Connection) -> None:
    assert run_next_job(db) is False


def test_worker_reads_a_receipt(db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    user_id = add_user(db, telegram_id=111, name="User 1")
    job_id = create_receipt_job(db, user_id, 9, ["/photos/a.jpg", "/photos/b.jpg"], date(2026, 12, 3))
    calls = []

    def fake_handle(conn: psycopg.Connection, uid: int, paths: list[str], sent_on: date) -> dict:
        calls.append((uid, paths, sent_on))
        return {"text": "Costco", "buttons": []}

    monkeypatch.setattr(jobs, "handle_receipt", fake_handle)
    run_next_job(db)

    job = get_job(db, job_id)
    assert job is not None and (job.status, job.result) == ("done", {"text": "Costco", "buttons": []})
    assert calls == [(user_id, ["/photos/a.jpg", "/photos/b.jpg"], date(2026, 12, 3))]


# --- review fixes (ADR 0035)


def test_text_messages_run_before_waiting_receipts(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 2: "out of milk" mustn't wait behind a slow receipt that's still waiting its turn."""
    user_id = add_user(db, telegram_id=111, name="User 1")
    create_receipt_job(db, user_id, telegram_message_id=5, photo_paths=["p.jpg"], sent_on=date(2026, 12, 1))
    create_message_job(db, user_id, telegram_message_id=6, text="first text")
    create_message_job(db, user_id, telegram_message_id=7, text="second text")
    order: list[str] = []
    monkeypatch.setattr(
        jobs, "handle_message", lambda conn, uid, text: order.append(text) or {"text": "ok", "buttons": []}
    )
    monkeypatch.setattr(
        jobs,
        "handle_receipt",
        lambda conn, uid, paths, sent_on: order.append("receipt") or {"text": "ok", "buttons": []},
    )

    while run_next_job(db):
        pass

    assert order == ["first text", "second text", "receipt"]


def test_each_pass_picks_up_jobs_cut_off_by_a_lost_connection(
    db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 1: a job left "running" when the database connection dropped runs again on the
    worker's next pass, not only after a service restart."""
    _, job_id = new_job(db)
    db.execute("UPDATE jobs SET status = 'running', attempts = 1 WHERE id = %s", (job_id,))
    failing(monkeypatch)

    run_pending(db)

    job = get_job(db, job_id)
    assert job is not None and (job.status, job.attempts) == ("done", 2)


def test_a_second_retry_tap_is_refused(db: psycopg.Connection) -> None:
    """Finding 5: two quick taps must not both put the job back."""
    user_id, job_id = new_job(db)
    db.execute("UPDATE jobs SET status = 'failed', attempts = 2 WHERE id = %s", (job_id,))

    retry_job(db, job_id, user_id)
    with pytest.raises(JobNotRetryableError):
        retry_job(db, job_id, user_id)
