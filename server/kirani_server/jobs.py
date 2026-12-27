"""Jobs: work tickets the Pi submits and then checks back on (design §7, §10; ADR 0005, 0011, 0028).

A job that fails is tried once more by itself; after that its reply gives the reason in plain
words and a Retry button, which tries once more.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from kirani_server.messages import handle_message
from kirani_server.model import ModelError
from kirani_server.receipt_drafts import handle_receipt

TRIES = 2  # the first try and one automatic retry (design §10)


class JobNotFoundError(Exception):
    """No such job, or someone else's (it looks the same, as for GET /jobs)."""


class JobNotRetryableError(Exception):
    """Only a failed job can be retried."""


@dataclass(frozen=True)
class Job:
    id: int
    user_id: int
    status: str
    attempts: int
    result: dict[str, Any] | None


def create_message_job(conn: psycopg.Connection, user_id: int, telegram_message_id: int, text: str) -> int:
    """Create a job for a text message, or return the existing one if it was already sent."""
    return _create_job(conn, user_id, telegram_message_id, "message", {"text": text})


def create_receipt_job(
    conn: psycopg.Connection, user_id: int, telegram_message_id: int, photo_paths: list[str], sent_on: date
) -> int:
    """A job to read a receipt's saved photos. `sent_on` is for the date check (ADR 0020)."""
    job_input = {"photo_paths": photo_paths, "sent_on": sent_on.isoformat()}
    return _create_job(conn, user_id, telegram_message_id, "receipt", job_input)


def _create_job(
    conn: psycopg.Connection, user_id: int, telegram_message_id: int, kind: str, job_input: dict[str, Any]
) -> int:
    row = conn.execute(
        "INSERT INTO jobs (user_id, telegram_message_id, kind, input)"
        " VALUES (%s, %s, %s, %s)"
        " ON CONFLICT (user_id, telegram_message_id) DO NOTHING RETURNING id",
        (user_id, telegram_message_id, kind, Jsonb(job_input)),
    ).fetchone()
    if row is None:  # Already seen this message: hand back the original job.
        row = conn.execute(
            "SELECT id FROM jobs WHERE user_id = %s AND telegram_message_id = %s",
            (user_id, telegram_message_id),
        ).fetchone()
    assert row is not None
    return row[0]


def get_job(conn: psycopg.Connection, job_id: int) -> Job | None:
    row = conn.execute(
        "SELECT id, user_id, status, attempts, result FROM jobs WHERE id = %s", (job_id,)
    ).fetchone()
    return Job(*row) if row else None


def run_pending(conn: psycopg.Connection) -> None:
    """One worker pass on a fresh connection: first put back jobs a lost connection or a restart cut
    off (there is one worker, so a job still "running" now is nobody's), then run until none are
    left (ADR 0028, 0035)."""
    requeue_interrupted(conn)
    while run_next_job(conn):
        pass


def run_next_job(conn: psycopg.Connection) -> bool:
    """Run the next pending job: text messages before receipts, each oldest first, so a quick
    message never waits behind receipts still in the queue (ADR 0035). Returns False if there was
    nothing to do."""
    # Claim it in one statement: SKIP LOCKED means two workers could never grab the same job.
    # (kind = 'receipt') is false for text and true for receipts, and false sorts first.
    row = conn.execute(
        "UPDATE jobs SET status = 'running', attempts = attempts + 1"
        " WHERE id = (SELECT id FROM jobs WHERE status = 'pending'"
        "             ORDER BY kind = 'receipt', created_at LIMIT 1 FOR UPDATE SKIP LOCKED)"
        " RETURNING id, user_id, kind, input"
    ).fetchone()
    if row is None:
        return False
    job_id, user_id, kind, job_input = row
    try:
        result = process(conn, user_id, kind, job_input)
        status = "done"
    except Exception as exc:  # noqa: BLE001 - a bad job must not stop the worker; record why it failed.
        result, status = _failed(conn, job_id, exc)
    conn.execute("UPDATE jobs SET status = %s, result = %s WHERE id = %s", (status, Jsonb(result), job_id))
    return True


def _failed(conn: psycopg.Connection, job_id: int, exc: Exception) -> tuple[dict[str, Any], str]:
    """Back to "pending" for its automatic retry, or "failed" with the reply the Pi shows."""
    attempts = conn.execute("SELECT attempts FROM jobs WHERE id = %s", (job_id,)).fetchone()[0]
    if attempts < TRIES:
        return {"error": str(exc)}, "pending"
    return failed_reply(job_id, _reason(exc), str(exc)), "failed"


def _reason(exc: Exception) -> str:
    if isinstance(exc, ModelError):
        return "the model didn't answer (it may be busy or not running)"
    return "something went wrong on the server"


def failed_reply(job_id: int, reason: str, error: str) -> dict[str, Any]:
    """A normal reply (ADR 0016) plus the technical error, kept for the logs and never shown."""
    return {
        "text": f"Sorry, that didn't work: {reason}.",
        "buttons": [{"label": "Retry", "action": f"/jobs/{job_id}/retry"}],
        "error": error,
    }


def retry_job(conn: psycopg.Connection, job_id: int, user_id: int) -> dict[str, Any]:
    """The Retry button: one more try. The reply's `job_id` tells the Pi to wait for it (ADR 0028)."""
    # One statement that only succeeds while the job is still failed, so of two quick taps only one
    # wins (ADR 0035). attempts stays as it is (at least TRIES), so a failure now goes straight
    # back to "failed".
    retried = conn.execute(
        "UPDATE jobs SET status = 'pending', result = NULL"
        " WHERE id = %s AND user_id = %s AND status = 'failed' RETURNING id",
        (job_id, user_id),
    ).fetchone()
    if retried is None:
        owner = conn.execute("SELECT user_id FROM jobs WHERE id = %s", (job_id,)).fetchone()
        if owner is None or owner[0] != user_id:
            raise JobNotFoundError(job_id)
        raise JobNotRetryableError(job_id)  # e.g. Retry tapped twice
    return {"text": "Trying again…", "buttons": [], "job_id": job_id}


def requeue_interrupted(conn: psycopg.Connection) -> int:
    """At each worker pass: jobs left "running" were cut off by a restart or a lost connection. Run them again, unless they
    were already on their last try (the job itself may be what stopped the service). Returns how
    many were found."""
    rows = conn.execute("SELECT id, attempts FROM jobs WHERE status = 'running'").fetchall()
    for job_id, attempts in rows:
        if attempts < TRIES:
            conn.execute("UPDATE jobs SET status = 'pending' WHERE id = %s", (job_id,))
        else:
            reply = failed_reply(job_id, "it was interrupted (a restart or a lost connection)", "interrupted")
            conn.execute(
                "UPDATE jobs SET status = 'failed', result = %s WHERE id = %s", (Jsonb(reply), job_id)
            )
    return len(rows)


def process(conn: psycopg.Connection, user_id: int, kind: str, job_input: dict[str, Any]) -> dict[str, Any]:
    if kind == "message":
        return handle_message(conn, user_id, job_input["text"])
    if kind == "receipt":
        return handle_receipt(
            conn, user_id, job_input["photo_paths"], date.fromisoformat(job_input["sent_on"])
        )
    raise ValueError(f"Unknown job kind: {kind}")
