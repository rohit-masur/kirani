"""The bot's risky paths (ADR 0035): sending in order, keeping or dropping queued items, resuming
a wait, edits, button data, and waiting for slow jobs. Telegram and the API are replaced by small
stand-ins that record what the bot did, so no network is needed."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from telegram import Chat, Message, Update, User

from kirani_bot import main
from kirani_bot.backlog import Backlog

ME = 111


class FakeBot:
    """Stands in for Telegram: records every message the bot sends."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, str]] = []

    async def send_message(self, chat_id: int, text: str, **_: Any) -> SimpleNamespace:
        self.sent.append((chat_id, text))
        return SimpleNamespace(chat_id=chat_id, message_id=1000 + len(self.sent))

    async def edit_message_reply_markup(self, **_: Any) -> None:
        pass


def status_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "http://server/messages")
    return httpx.HTTPStatusError(str(code), request=request, response=httpx.Response(code, request=request))


class FakeApi:
    """Stands in for the server. `refuse` maps a message id to the error its submit raises;
    `jobs` lists the statuses each check of a job returns, in turn (the last one repeats)."""

    def __init__(self, healthy: bool = True) -> None:
        self.is_healthy = healthy
        self.refuse: dict[int, Exception] = {}
        self.submitted: list[int] = []
        self.jobs: dict[int, list[dict]] = {}
        self.actions: list[str] = []

    async def healthy(self) -> bool:
        return self.is_healthy

    async def submit_message(self, user_id: int, message_id: int, text: str) -> int:
        if message_id in self.refuse:
            raise self.refuse[message_id]
        self.submitted.append(message_id)
        return message_id  # the job id: the same number keeps tests readable

    async def submit_receipt(self, user_id: int, message_id: int, photos: list[str]) -> int:
        return await self.submit_message(user_id, message_id, "")

    async def get_job(self, user_id: int, job_id: int) -> dict:
        statuses = self.jobs.get(job_id, [done("ok")])
        return statuses.pop(0) if len(statuses) > 1 else statuses[0]

    async def post_action(self, user_id: int, action: str) -> dict:
        self.actions.append(action)
        return main.text_reply("ok")


def done(text: str) -> dict:
    return {"status": "done", "result": {"text": text, "buttons": []}}


@pytest.fixture
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """What a handler gets: the bot, and the shared bot_data. Sleeping is instant in tests."""

    async def no_sleep(_: float) -> None:
        pass

    monkeypatch.setattr(main.asyncio, "sleep", no_sleep)
    settings = SimpleNamespace(allowed_user_ids=frozenset({ME}))
    bot_data = {
        "settings": settings,
        "api": FakeApi(),
        "backlog": Backlog(tmp_path / "b.sqlite3"),
        "last_buttons": {},
        "tasks": set(),
    }
    return SimpleNamespace(bot=FakeBot(), bot_data=bot_data)


def run(work: Any, ctx: SimpleNamespace) -> None:
    """Run the bot's code, then whatever it started in the background."""

    async def all_of_it() -> None:
        await work
        while ctx.bot_data["tasks"]:
            await asyncio.gather(*list(ctx.bot_data["tasks"]))

    asyncio.run(all_of_it())


def texts(ctx: SimpleNamespace) -> list[str]:
    return [text for _, text in ctx.bot.sent]


# --- sending in order (design §10, ADR 0028)


def test_a_new_message_waits_behind_older_queued_ones(ctx: SimpleNamespace) -> None:
    backlog: Backlog = ctx.bot_data["backlog"]
    backlog.queue_message(ME, 9, 5, "older")

    assert asyncio.run(main.send_now(ctx)) is False  # healthy, but something older is waiting


def test_queued_items_are_sent_oldest_first(ctx: SimpleNamespace) -> None:
    backlog: Backlog = ctx.bot_data["backlog"]
    backlog.queue_message(ME, 9, 6, "second")  # ids out of order on purpose: queue order wins
    backlog.queue_message(ME, 9, 5, "first")

    run(main._send_queued(ctx, backlog), ctx)

    assert ctx.bot_data["api"].submitted == [6, 5]
    assert backlog.queued() == [] and backlog.waiting() == []
    assert texts(ctx) == ["ok", "ok"]  # each answered once


# --- keep or drop a queued item


@pytest.mark.parametrize(
    "error", [httpx.ConnectError("down"), status_error(503), status_error(401), status_error(403)]
)
def test_server_down_or_token_refused_keeps_the_queue(ctx: SimpleNamespace, error: Exception) -> None:
    """Finding 10: a 401/403 (a wrong token after a change) mustn't empty the backlog."""
    backlog: Backlog = ctx.bot_data["backlog"]
    backlog.queue_message(ME, 9, 5, "first")
    backlog.queue_message(ME, 9, 6, "second")
    ctx.bot_data["api"].refuse[5] = error

    run(main._send_queued(ctx, backlog), ctx)

    assert [q.message_id for q in backlog.queued()] == [5, 6]  # both kept, still in order
    assert ctx.bot.sent == []


def test_a_refused_item_is_dropped_so_it_cant_block_the_queue(ctx: SimpleNamespace) -> None:
    backlog: Backlog = ctx.bot_data["backlog"]
    backlog.queue_message(ME, 9, 5, "bad")
    backlog.queue_message(ME, 9, 6, "good")
    ctx.bot_data["api"].refuse[5] = status_error(422)

    run(main._send_queued(ctx, backlog), ctx)

    assert backlog.queued() == []
    assert ctx.bot_data["api"].submitted == [6]
    assert sorted(texts(ctx)) == sorted([main.WENT_WRONG, "ok"])


# --- resuming after a Pi restart (design §10)


def test_a_resumed_wait_sends_exactly_one_reply(
    ctx: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    backlog: Backlog = ctx.bot_data["backlog"]
    backlog.wait_on(41, ME, 9, 5, "message")
    monkeypatch.setattr(main, "drain_backlog", lambda app: asyncio.sleep(0))  # not this test's subject

    async def set_my_commands(_: Any) -> None:
        pass

    ctx.bot.set_my_commands = set_my_commands
    ctx.bot_data["api"].jobs[41] = [{"status": "running"}, done("milk saved")]

    run(main.start(ctx), ctx)

    assert texts(ctx) == ["milk saved"]
    assert backlog.waiting() == []


# --- waiting for slow jobs (finding 2, ADR 0035)


def test_a_slow_job_is_still_answered(ctx: SimpleNamespace) -> None:
    """The bot no longer gives up after 10 minutes: it says so and keeps checking."""
    still_running = int(main.GIVE_UP_AFTER / main.POLL_SECONDS) + 5
    ctx.bot_data["api"].jobs[41] = [{"status": "running"}] * still_running + [done("milk saved")]

    reply = asyncio.run(main.wait_for_reply(ctx, ME, 41, 9, 5))

    assert reply == main.text_reply("milk saved")
    assert texts(ctx) == [main.STILL_WORKING, main.STILL_QUEUED]


def test_after_two_hours_it_stops(ctx: SimpleNamespace) -> None:
    ctx.bot_data["api"].jobs[41] = [{"status": "running"}]

    reply = asyncio.run(main.wait_for_reply(ctx, ME, 41, 9, 5))

    assert reply == main.text_reply(main.GAVE_UP)


# --- edits and buttons


def telegram_update(edited: bool, text: str = "out of eggs") -> Update:
    message = Message(5, datetime.now(UTC), Chat(9, "private"), from_user=User(ME, "Me", False), text=text)
    return Update(1, edited_message=message) if edited else Update(1, message=message)


@pytest.mark.parametrize("text", ["out of eggs", "/undo"])
def test_an_edited_message_is_not_handled_as_new(text: str) -> None:
    """Finding 4: an edit keeps the message id, so the server would answer the old text again."""
    handlers = main.handlers()
    edited = telegram_update(edited=True, text=text)
    takers = [h.callback for h in handlers if h.check_update(edited)]

    assert takers == [main.handle_edit]
    assert main.handle_message in [
        h.callback for h in handlers if h.check_update(telegram_update(edited=False))
    ]


def test_unsafe_button_data_is_ignored(ctx: SimpleNamespace) -> None:
    answered: list[Any] = []

    async def answer(*args: Any, **kw: Any) -> None:
        answered.append(args)

    query = SimpleNamespace(data="//other.host/steal", answer=answer)
    update = SimpleNamespace(callback_query=query, effective_user=SimpleNamespace(id=ME))

    asyncio.run(main.handle_button(update, ctx))

    assert ctx.bot_data["api"].actions == []  # never sent anywhere, so the token can't leak
    assert answered == [()]
