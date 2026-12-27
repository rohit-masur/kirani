"""The HTTP API the Pi calls (design §7).

Run on the server:  uvicorn kirani_server.app:main_app --factory --host 0.0.0.0 --port 8765
"""

import asyncio
import hmac
import logging
from collections.abc import AsyncGenerator, Iterator
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from kirani_server import jobs, messages, model
from kirani_server.config import Settings, load_settings
from kirani_server.db import connect
from kirani_server.jobs import create_message_job, create_receipt_job, get_job
from kirani_server.pantry import DraftClosedError, DraftNotFoundError
from kirani_server.photos import MAX_BYTES, BadPhotoError, save_photos
from kirani_server.users import User, find_user

log = logging.getLogger(__name__)


class MessageIn(BaseModel):
    telegram_message_id: int
    text: str = Field(min_length=1, max_length=4000)


# base64 turns every 3 bytes into 4 characters; anything longer is over the size limit anyway.
Photo = Annotated[str, Field(max_length=MAX_BYTES * 4 // 3 + 4)]


class ReceiptIn(BaseModel):
    telegram_message_id: int  # the album's first photo
    photos: list[Photo] = Field(min_length=1, max_length=4)  # one receipt, 1–4 pages (design §9)


def get_conn(request: Request) -> Iterator[psycopg.Connection]:
    # A fresh connection per request: plenty for two users, and no pool library needed.
    with connect(request.app.state.settings.database_url) as conn:
        yield conn


Conn = Annotated[psycopg.Connection, Depends(get_conn)]


def current_user(
    request: Request,
    conn: Conn,
    authorization: Annotated[str, Header()] = "",
    x_telegram_user_id: Annotated[int | None, Header()] = None,
) -> User:
    expected = f"Bearer {request.app.state.settings.api_token}"
    # compare_digest takes the same time for any wrong token, so timing can't leak it.
    if not hmac.compare_digest(authorization.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Bad or missing token")
    user = find_user(conn, x_telegram_user_id) if x_telegram_user_id is not None else None
    if user is None:
        raise HTTPException(status_code=403, detail="Unknown user")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def worker_loop(database_url: str) -> None:
    """Background worker (ADR 0011): run pending jobs, nap a second when there are none. Each pass
    opens a fresh connection and first puts back jobs a restart or a lost connection cut off."""
    while True:
        try:
            with connect(database_url) as conn:
                await asyncio.to_thread(jobs.run_pending, conn)
        except Exception:
            log.exception("Worker error; retrying shortly")
        await asyncio.sleep(1)


def create_app(settings: Settings, run_worker: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        task = asyncio.create_task(worker_loop(settings.database_url)) if run_worker else None
        yield
        if task:
            task.cancel()

    app = FastAPI(title="Kirani", lifespan=lifespan)
    app.state.settings = settings

    @app.get("/health")
    def health(conn: Conn) -> JSONResponse:
        """Both Postgres (a down database already answers 503) and Ollama must work (design §10)."""
        conn.execute("SELECT 1")
        if not model.ollama_ok():
            return JSONResponse(status_code=503, content={"status": "ollama unreachable"})
        return JSONResponse({"status": "ok"})

    @app.post("/messages", status_code=202)
    def post_message(body: MessageIn, user: CurrentUser, conn: Conn) -> dict[str, int]:
        return {"job_id": create_message_job(conn, user.id, body.telegram_message_id, body.text)}

    @app.post("/receipts", status_code=202)
    def post_receipt(body: ReceiptIn, user: CurrentUser, conn: Conn) -> dict[str, int]:
        try:
            paths = save_photos(settings.photo_dir, user.id, body.telegram_message_id, body.photos)
        except BadPhotoError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"job_id": create_receipt_job(conn, user.id, body.telegram_message_id, paths, date.today())}

    @app.get("/jobs/{job_id}")
    def read_job(job_id: int, user: CurrentUser, conn: Conn) -> dict:
        job = get_job(conn, job_id)
        if job is None or job.user_id != user.id:  # Someone else's job looks like no job.
            raise HTTPException(status_code=404, detail="No such job")
        return {"id": job.id, "status": job.status, "result": job.result}

    @app.post("/jobs/{job_id}/retry")
    def retry(job_id: int, user: CurrentUser, conn: Conn) -> dict:
        try:
            return jobs.retry_job(conn, job_id, user.id)
        except jobs.JobNotFoundError as exc:
            raise HTTPException(status_code=404, detail="No such job") from exc
        except jobs.JobNotRetryableError as exc:
            raise HTTPException(status_code=409, detail="That is already being tried again.") from exc

    @app.post("/drafts/{draft_id}/confirm")
    def confirm_draft(draft_id: int, user: CurrentUser, conn: Conn) -> dict:
        return messages.save(conn, draft_id, user.id)

    @app.post("/drafts/{draft_id}/fix")
    def fix_draft(draft_id: int, user: CurrentUser, conn: Conn) -> dict:
        return messages.fix_button(conn, draft_id, user.id)

    @app.post("/drafts/{draft_id}/undo")
    def undo_draft(draft_id: int, user: CurrentUser, conn: Conn) -> dict:
        return messages.undo_button(conn, draft_id, user.id)

    @app.post("/drafts/{draft_id}/cancel")
    def cancel_draft(draft_id: int, user: CurrentUser, conn: Conn) -> dict:
        return messages.cancel(conn, draft_id, user.id)

    @app.post("/cancel")
    def cancel_command(user: CurrentUser, conn: Conn) -> dict:
        return messages.cancel_open(conn, user.id)

    @app.post("/undo")
    def undo_command(user: CurrentUser, conn: Conn) -> dict:
        return messages.undo_command(conn, user.id)

    @app.get("/help")
    def help_command(user: CurrentUser) -> dict:
        return messages.reply(messages.HELP)

    @app.exception_handler(DraftNotFoundError)
    async def draft_not_found(request: Request, exc: DraftNotFoundError) -> JSONResponse:
        # Also used for someone else's draft, so it looks like it doesn't exist (ADR 0015).
        return JSONResponse(status_code=404, content={"detail": "No such draft"})

    @app.exception_handler(DraftClosedError)
    async def draft_closed(request: Request, exc: DraftClosedError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": "This draft was already saved or cancelled."})

    @app.exception_handler(psycopg.OperationalError)
    async def database_down(request: Request, exc: psycopg.OperationalError) -> JSONResponse:
        # The Pi reads 503 as "server unavailable" and holds the message for later.
        return JSONResponse(status_code=503, content={"detail": "Database unavailable"})

    return app


def main_app() -> FastAPI:
    return create_app(load_settings())
