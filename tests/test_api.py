import base64
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from conftest import TEST_DB_URL
from fastapi.testclient import TestClient

from kirani_server import messages, model
from kirani_server.app import create_app
from kirani_server.config import Settings
from kirani_server.jobs import run_next_job
from kirani_server.pantry import Change, create_draft
from kirani_server.parsing import ParsedMessage
from kirani_server.users import add_user

TOKEN = "test-token"


def headers(telegram_id: int = 111, token: str = TOKEN) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Telegram-User-Id": str(telegram_id)}


@pytest.fixture
def client(db: psycopg.Connection, tmp_path: Path) -> Iterator[TestClient]:
    add_user(db, telegram_id=111, name="User 1")
    add_user(db, telegram_id=222, name="User 2")
    # No background worker in tests: each test runs jobs explicitly when it needs to.
    app = create_app(
        Settings(database_url=TEST_DB_URL, api_token=TOKEN, photo_dir=tmp_path), run_worker=False
    )
    with TestClient(app) as test_client:
        yield test_client


def post_message(client: TestClient, message_id: int = 5, text: str = "hello", **kw) -> object:
    return client.post(
        "/messages", json={"telegram_message_id": message_id, "text": text}, headers=headers(**kw)
    )


def test_health_ok(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(model, "ollama_ok", lambda: True)  # tests never call Ollama
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_counts_ollama(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Design §10: Ollama down means the server can't do the work, so the Pi keeps its backlog."""
    monkeypatch.setattr(model, "ollama_ok", lambda: False)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "ollama unreachable"}


def failed_job(client: TestClient, db: psycopg.Connection) -> int:
    job_id = post_message(client).json()["job_id"]
    db.execute("UPDATE jobs SET status = 'failed', attempts = 2 WHERE id = %s", (job_id,))
    return job_id


def test_retry_a_failed_job(client: TestClient, db: psycopg.Connection) -> None:
    job_id = failed_job(client, db)

    response = client.post(f"/jobs/{job_id}/retry", headers=headers())

    assert response.json() == {"text": "Trying again…", "buttons": [], "job_id": job_id}
    assert client.get(f"/jobs/{job_id}", headers=headers()).json()["status"] == "pending"


def test_retry_refuses_a_job_that_isnt_failed(client: TestClient) -> None:
    job_id = post_message(client).json()["job_id"]

    response = client.post(f"/jobs/{job_id}/retry", headers=headers())

    assert response.status_code == 409


def test_retry_of_someone_elses_job_is_not_found(client: TestClient, db: psycopg.Connection) -> None:
    job_id = failed_job(client, db)

    assert client.post(f"/jobs/{job_id}/retry", headers=headers(telegram_id=222)).status_code == 404


@pytest.mark.parametrize("auth", [{}, {"Authorization": "Bearer wrong"}])
def test_missing_or_wrong_token_is_rejected(client: TestClient, auth: dict[str, str]) -> None:
    response = client.post(
        "/messages",
        json={"telegram_message_id": 5, "text": "hi"},
        headers={"X-Telegram-User-Id": "111", **auth},
    )

    assert response.status_code == 401


def test_unknown_user_is_forbidden(client: TestClient) -> None:
    assert post_message(client, telegram_id=999).status_code == 403


def test_message_creates_pending_job(client: TestClient) -> None:
    response = post_message(client)

    assert response.status_code == 202
    job = client.get(f"/jobs/{response.json()['job_id']}", headers=headers()).json()
    assert job["status"] == "pending"


def test_same_message_id_returns_same_job(client: TestClient) -> None:
    first = post_message(client).json()["job_id"]
    second = post_message(client).json()["job_id"]

    assert first == second


@pytest.mark.parametrize("text", ["", "x" * 4001])
def test_empty_or_too_long_text_is_rejected(client: TestClient, text: str) -> None:
    assert post_message(client, text=text).status_code == 422


def test_unknown_job_is_not_found(client: TestClient) -> None:
    assert client.get("/jobs/12345", headers=headers()).status_code == 404


def test_other_users_job_is_not_found(client: TestClient) -> None:
    job_id = post_message(client, telegram_id=111).json()["job_id"]

    assert client.get(f"/jobs/{job_id}", headers=headers(telegram_id=222)).status_code == 404


def test_done_job_returns_reply(
    client: TestClient, db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(messages, "parse_message", lambda text, known: ParsedMessage("unknown", [], None))
    job_id = post_message(client, text="hello").json()["job_id"]
    run_next_job(db)

    job = client.get(f"/jobs/{job_id}", headers=headers()).json()

    assert job == {"id": job_id, "status": "done", "result": {"text": messages.HELP, "buttons": []}}


@pytest.fixture
def draft_id(client: TestClient, db: psycopg.Connection) -> int:
    """A pending draft for user 1 (slice 5's receipts will make these; text updates save at once)."""
    user_id = db.execute("SELECT id FROM users WHERE telegram_id = 111").fetchone()[0]
    draft_id, _ = create_draft(db, user_id, "out of milk", [Change("milk", "out")])
    return draft_id


@pytest.fixture
def saved_id(client: TestClient, db: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> int:
    """User 1 sends "out of milk": saved at once (ADR 0019)."""
    monkeypatch.setattr(
        messages, "parse_message", lambda text, known: ParsedMessage("update", [Change("milk", "out")], None)
    )
    post_message(client, text="out of milk")
    run_next_job(db)
    return db.execute("SELECT max(id) FROM drafts").fetchone()[0]


def test_confirm_saves_the_draft(client: TestClient, db: psycopg.Connection, draft_id: int) -> None:
    response = client.post(f"/drafts/{draft_id}/confirm", headers=headers())

    assert response.status_code == 200
    assert response.json() == {"text": "Saved:\n• Milk: finished (new item)", "buttons": []}
    assert db.execute("SELECT state FROM items WHERE name = 'milk'").fetchone() == ("out",)


def test_cancel_discards_the_draft(client: TestClient, db: psycopg.Connection, draft_id: int) -> None:
    response = client.post(f"/drafts/{draft_id}/cancel", headers=headers())

    assert response.status_code == 200
    assert db.execute("SELECT count(*) FROM items").fetchone() == (0,)


@pytest.mark.parametrize("action", ["confirm", "cancel"])
def test_other_users_draft_is_not_found(client: TestClient, draft_id: int, action: str) -> None:
    assert client.post(f"/drafts/{draft_id}/{action}", headers=headers(telegram_id=222)).status_code == 404


def test_draft_used_twice_is_a_conflict(client: TestClient, draft_id: int) -> None:
    client.post(f"/drafts/{draft_id}/confirm", headers=headers())

    response = client.post(f"/drafts/{draft_id}/cancel", headers=headers())

    assert response.status_code == 409
    assert response.json() == {"detail": "This draft was already saved or cancelled."}


def test_draft_endpoints_need_the_token(client: TestClient, draft_id: int) -> None:
    response = client.post(f"/drafts/{draft_id}/confirm", headers={"X-Telegram-User-Id": "111"})

    assert response.status_code == 401


def test_cancel_command_endpoint(client: TestClient, db: psycopg.Connection, draft_id: int) -> None:
    response = client.post("/cancel", headers=headers())

    assert response.status_code == 200
    assert response.json()["text"] == "Cancelled. Nothing was changed."
    assert db.execute("SELECT status FROM drafts").fetchone() == ("cancelled",)


def test_help_endpoint(client: TestClient) -> None:
    response = client.get("/help", headers=headers())

    assert response.status_code == 200
    assert response.json() == {"text": messages.HELP, "buttons": []}


@pytest.mark.parametrize(("method", "path"), [("post", "/cancel"), ("get", "/help")])
def test_command_endpoints_need_the_token(client: TestClient, method: str, path: str) -> None:
    assert getattr(client, method)(path, headers={"X-Telegram-User-Id": "111"}).status_code == 401


def test_undo_endpoint(client: TestClient, db: psycopg.Connection, saved_id: int) -> None:
    response = client.post("/undo", headers=headers())

    assert response.status_code == 200
    assert response.json() == {"text": "Undone:\n• Milk: removed from the pantry", "buttons": []}


def test_undo_button_endpoint(client: TestClient, db: psycopg.Connection, saved_id: int) -> None:
    response = client.post(f"/drafts/{saved_id}/undo", headers=headers())

    assert response.status_code == 200
    assert db.execute("SELECT count(*) FROM items").fetchone() == (0,)


def test_undo_button_on_someone_elses_change(client: TestClient, saved_id: int) -> None:
    assert client.post(f"/drafts/{saved_id}/undo", headers=headers(telegram_id=222)).status_code == 404


def test_undo_endpoint_needs_the_token(client: TestClient) -> None:
    assert client.post("/undo", headers={"X-Telegram-User-Id": "111"}).status_code == 401


def test_fix_button_endpoint(client: TestClient, saved_id: int) -> None:
    response = client.post(f"/drafts/{saved_id}/fix", headers=headers())

    assert response.status_code == 200
    assert response.json()["buttons"] == [{"label": "Cancel", "action": "/cancel"}]


def test_fix_button_on_someone_elses_change(client: TestClient, saved_id: int) -> None:
    assert client.post(f"/drafts/{saved_id}/fix", headers=headers(telegram_id=222)).status_code == 404


# --- receipts (slice 5b)

JPEG = b"\xff\xd8\xff\xe0" + b"photo bytes"  # starts like a real JPEG file


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def post_receipt(client: TestClient, photos: list[str], message_id: int = 9, **kw) -> object:
    return client.post(
        "/receipts", json={"telegram_message_id": message_id, "photos": photos}, headers=headers(**kw)
    )


def test_receipt_saves_photos_and_creates_a_job(
    client: TestClient, db: psycopg.Connection, tmp_path: Path
) -> None:
    response = post_receipt(client, [b64(JPEG), b64(JPEG + b"2")])

    assert response.status_code == 202
    kind, job_input = db.execute(
        "SELECT kind, input FROM jobs WHERE id = %s", (response.json()["job_id"],)
    ).fetchone()
    assert kind == "receipt"
    assert [Path(p).read_bytes() for p in job_input["photo_paths"]] == [JPEG, JPEG + b"2"]
    assert all(Path(p).parent == tmp_path for p in job_input["photo_paths"])


def test_same_album_twice_gives_the_same_job(client: TestClient) -> None:
    first = post_receipt(client, [b64(JPEG)]).json()
    assert post_receipt(client, [b64(JPEG)]).json() == first


@pytest.mark.parametrize(
    "photos",
    [
        [],  # no photo
        [b64(JPEG)] * 5,  # more than 4
        ["not base64!"],  # not base64
        [b64(b"just some text, not an image")],  # not a JPEG or PNG
        [b64(JPEG + bytes(10 * 1024 * 1024))],  # over 10 MB
    ],
)
def test_bad_photos_are_rejected(client: TestClient, db: psycopg.Connection, photos: list[str]) -> None:
    assert post_receipt(client, photos).status_code == 422
    assert db.execute("SELECT count(*) FROM jobs").fetchone() == (0,)


def test_receipt_from_unknown_user_is_forbidden(client: TestClient) -> None:
    assert post_receipt(client, [b64(JPEG)], telegram_id=999).status_code == 403
