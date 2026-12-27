"""The Telegram bot: forwards allowed users' messages to the server and replies with the result.

While the server is down, messages and receipt photos wait in the Pi's backlog and are sent once
it's back (design §10; ADR 0002, 0028). Jobs being waited on are recorded too, so a Pi restart
loses no answer.

Run: python -m kirani_bot.main   (from the bot/ folder, with the settings in the environment)
"""

import asyncio
import base64
import logging
import re
from typing import Any

import httpx
from telegram import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, Message, ReplyParameters, Update
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from kirani_bot.albums import RecentAlbums
from kirani_bot.api_client import ApiClient
from kirani_bot.backlog import Backlog, Queued
from kirani_bot.config import BotSettings, load_settings

log = logging.getLogger(__name__)

POLL_SECONDS = 2
STILL_WORKING_AFTER = 120  # seconds (ADR 0012)
# After this, say it's still queued and check less often, up to MAX_WAIT (ADR 0035).
GIVE_UP_AFTER = 600
RECEIPT_GIVE_UP_AFTER = 25 * 60  # a 4-photo receipt can take ~10 min, plus a retry (ADR 0020)
SLOW_POLL_SECONDS = 30
MAX_WAIT = 2 * 60 * 60
ALBUM_WAIT = 2  # seconds after an album's last photo before sending it (ADR 0020)
MAX_PHOTOS = 4
LATE_PHOTO_WINDOW = 60  # seconds an album is remembered for a late photo (ADR 0028)
DRAIN_EVERY = 30  # seconds between checks while the backlog has something (ADR 0028)

UNREACHABLE = "Server unreachable, try again later."  # commands and buttons: not kept (ADR 0028)
QUEUED = "Saved. I'll process it when the server is back."
READING = "Reading your receipt…"
LATE_PHOTO = "Got another photo for that receipt: reading all of them again."
WENT_WRONG = "Sorry, something went wrong."
STILL_WORKING = "Still working, I'll message you when it's done."
STILL_QUEUED = "Still in the queue. I'll send the answer when it's done."
GAVE_UP = "Sorry, that didn't finish after 2 hours. Send it again if it's still needed."
EDITS_NOT_READ = "I don't read edited messages: send it again as a new message."

# A button's action must be a plain API path. A modified Telegram app can send any button data;
# something like "//other.host/x" would make httpx send our API token to another server.
SAFE_ACTION = re.compile(r"^/[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$")

# Each command's endpoint (ADR 0017). /start is what Telegram sends when someone first opens the bot.
COMMANDS = {
    "undo": ("POST", "/undo"),
    "cancel": ("POST", "/cancel"),
    "help": ("GET", "/help"),
    "start": ("GET", "/help"),
}
# The menu Telegram shows when you type "/".
MENU = [
    BotCommand("undo", "Undo your last save"),
    BotCommand("cancel", "Cancel your open draft"),
    BotCommand("help", "What I understand"),
]

Reply = dict[str, Any]  # {"text": ..., "buttons": [{"label", "action"}]} (ADR 0016)


def text_reply(text: str) -> Reply:
    return {"text": text, "buttons": []}


def keyboard(reply: Reply) -> InlineKeyboardMarkup | None:
    """Telegram buttons in one row; tapping one sends its action back to us as callback data."""
    buttons = [InlineKeyboardButton(b["label"], callback_data=b["action"]) for b in reply["buttons"]]
    return InlineKeyboardMarkup([buttons]) if buttons else None


async def send_reply(context: Any, user_id: int, chat_id: int, message_id: int, reply: Reply) -> None:
    """Send a reply to that message. Only the latest change shows Undo / Fix (ADR 0019), so a new
    message with buttons first removes them from the user's previous one. `context` is the handler's
    context or the Application (the backlog sends without a handler): both have .bot and .bot_data."""
    markup = keyboard(reply)
    if markup is not None:
        await remove_old_buttons(context, user_id)
    sent = await say(context, chat_id, message_id, reply["text"], markup)
    if markup is not None:
        context.bot_data["last_buttons"][user_id] = (sent.chat_id, sent.message_id)


async def say(
    context: Any, chat_id: int, message_id: int, text: str, markup: InlineKeyboardMarkup | None = None
) -> Message:
    # allow_sending_without_reply: if the original message was deleted meanwhile, still answer.
    return await context.bot.send_message(
        chat_id,
        text,
        reply_markup=markup,
        reply_parameters=ReplyParameters(message_id=message_id, allow_sending_without_reply=True),
    )


async def remove_old_buttons(context: Any, user_id: int) -> None:
    # Kept in memory only: after a restart one old message may keep its buttons, and the
    # server answers a tap on it with "Only your latest change can be undone or fixed".
    old = context.bot_data["last_buttons"].pop(user_id, None)
    if old is None:
        return
    chat_id, message_id = old
    try:
        await context.bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=None)
    except TelegramError:
        log.info("Could not remove old buttons (message %s); leaving them", message_id)


def is_allowed(settings: BotSettings, user_id: int) -> bool:
    if user_id in settings.allowed_user_ids:
        return True
    # No reply, so strangers learn nothing. The log is also how we find our own ids at setup.
    log.warning("Ignored Telegram user %s", user_id)
    return False


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings: BotSettings = context.bot_data["settings"]
    api: ApiClient = context.bot_data["api"]
    user, message = update.effective_user, update.effective_message
    if user is None or message is None or message.text is None:
        return
    if not is_allowed(settings, user.id):
        return

    backlog: Backlog = context.bot_data["backlog"]
    if not await send_now(context):
        backlog.queue_message(user.id, message.chat_id, message.message_id, message.text)
        await message.reply_text(QUEUED)
        return
    try:
        job_id = await api.submit_message(user.id, message.message_id, message.text)
    except httpx.HTTPError as exc:
        if not is_server_down(exc):
            log.exception("API refused the message")
            await message.reply_text(WENT_WRONG)
            return
        backlog.queue_message(user.id, message.chat_id, message.message_id, message.text)
        await message.reply_text(QUEUED)
        return
    await answer(context, user.id, job_id, message.chat_id, message.message_id, "message")


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A receipt photo. Telegram delivers an album as separate messages sharing a media_group_id,
    so each photo is added to its album, and only the album's last photo sends them all."""
    settings: BotSettings = context.bot_data["settings"]
    user, message = update.effective_user, update.effective_message
    if user is None or message is None or not message.photo or not is_allowed(settings, user.id):
        return
    key = message.media_group_id or f"single-{message.message_id}"
    albums: dict[str, list[Message]] = context.bot_data["albums"]
    album = albums.setdefault(key, [])
    album.append(message)
    count = len(album)
    await asyncio.sleep(ALBUM_WAIT)
    if len(album) != count:
        return  # another photo arrived meanwhile; its handler sends the album
    del albums[key]
    # The job's message id, and the message the answer replies to: a photo not sent before, since
    # the server hands back the old job for a message id it has seen.
    anchor = min(album, key=lambda m: m.message_id)
    recent: RecentAlbums[Message] = context.bot_data["recent_albums"]
    # Photos can arrive out of order; ids follow the album's order. A late photo of an album sent
    # in the last minute brings the earlier photos back in (finding 4, ADR 0028).
    album, resend = recent.merge(key, sorted(album, key=lambda m: m.message_id))
    if len(album) > MAX_PHOTOS:
        await anchor.reply_text(f"Send up to {MAX_PHOTOS} photos per receipt.")
        return
    if message.media_group_id:  # a single photo has no album to come back to
        recent.sent(key, album)
    if resend:
        await anchor.reply_text(LATE_PHOTO)  # the new draft replaces the partial one
    await send_receipt(context, user.id, album, anchor)


async def send_receipt(
    context: ContextTypes.DEFAULT_TYPE, user_id: int, album: list[Message], first: Message
) -> None:
    """Send the album's photos as one receipt; `first` is the message the job is named after and
    the answer replies to."""
    api: ApiClient = context.bot_data["api"]
    backlog: Backlog = context.bot_data["backlog"]
    try:
        # photo[-1] is the largest size Telegram keeps (~1280 px), the size the eval checked.
        # Downloaded first, so they're safe on the Pi even if the server is down.
        files = [await m.photo[-1].get_file() for m in album]
        photos = [base64.b64encode(await f.download_as_bytearray()).decode() for f in files]
    except TelegramError:
        log.exception("Could not download the receipt photos")
        await first.reply_text(WENT_WRONG)
        return
    if not await send_now(context):
        backlog.queue_receipt(user_id, first.chat_id, first.message_id, photos)
        await first.reply_text(QUEUED)
        return
    try:
        job_id = await api.submit_receipt(user_id, first.message_id, photos)
    except httpx.HTTPError as exc:
        if not is_server_down(exc):
            log.exception("Could not send the receipt")
            await first.reply_text(WENT_WRONG)
            return
        backlog.queue_receipt(user_id, first.chat_id, first.message_id, photos)
        await first.reply_text(QUEUED)
        return
    await first.reply_text(READING)
    await answer(context, user_id, job_id, first.chat_id, first.message_id, "receipt")


async def handle_edit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """An edited message keeps its message id, so the server would hand back the original job's
    answer (finding 4, ADR 0035). Say so instead of pretending the edit was read."""
    settings: BotSettings = context.bot_data["settings"]
    user, message = update.effective_user, update.effective_message
    if user is None or message is None or not is_allowed(settings, user.id):
        return
    await message.reply_text(EDITS_NOT_READ)


async def handle_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/undo, /cancel, /help: no job to wait for, the server answers straight away."""
    settings: BotSettings = context.bot_data["settings"]
    api: ApiClient = context.bot_data["api"]
    user, message = update.effective_user, update.effective_message
    if user is None or message is None or message.text is None or not is_allowed(settings, user.id):
        return
    # "/undo" or "/undo@KiraniBot" (the form Telegram uses when picked from the menu in a group)
    name = message.text.split()[0].lstrip("/").split("@")[0].lower()
    method, path = COMMANDS[name]
    try:
        reply = await api.command(user.id, method, path)
    except httpx.TransportError:
        reply = text_reply(UNREACHABLE)
    except httpx.HTTPStatusError:
        log.exception("API refused /%s", name)
        reply = text_reply(WENT_WRONG)
    await send_reply(context, user.id, message.chat_id, message.message_id, reply)


async def handle_button(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Save / Cancel tapped: call the action, then replace the draft message with the reply."""
    settings: BotSettings = context.bot_data["settings"]
    api: ApiClient = context.bot_data["api"]
    query, user = update.callback_query, update.effective_user
    if query is None or user is None or not is_allowed(settings, user.id):
        return
    action = query.data or ""
    if not SAFE_ACTION.match(action):
        log.warning("Ignored button with unexpected data from user %s", user.id)
        await query.answer()
        return
    try:
        reply = await api.post_action(user.id, action)
    except httpx.TransportError:
        await query.answer(UNREACHABLE, show_alert=True)  # the draft stays, so they can tap again later
        return
    except httpx.HTTPStatusError as exc:
        # 409: already saved or cancelled (e.g. a double tap). 404: no such draft. Say so, keep the message.
        detail = (
            exc.response.json().get("detail", WENT_WRONG)
            if exc.response.status_code in (404, 409)
            else WENT_WRONG
        )
        await query.answer(detail, show_alert=True)
        return
    await query.answer()  # stops the button's loading spinner
    # Editing the message replaces its buttons with the reply's (none after Undo), so they can't be tapped again.
    await query.edit_message_text(reply["text"], reply_markup=keyboard(reply))
    if "job_id" in reply and isinstance(query.message, Message):
        # Retry: the job runs again; wait for it like a new message (ADR 0028). It may be a
        # receipt, so allow a receipt's time.
        await answer(
            context, user.id, reply["job_id"], query.message.chat_id, query.message.message_id, "receipt"
        )
        return
    if not reply["buttons"] and query.message is not None:
        tracked = context.bot_data["last_buttons"].get(user.id)
        if tracked == (query.message.chat.id, query.message.message_id):
            del context.bot_data["last_buttons"][user.id]


async def answer(context: Any, user_id: int, job_id: int, chat_id: int, message_id: int, kind: str) -> None:
    """Wait for a job and send its reply. The job is recorded on the Pi while it's waited on, so
    after a Pi restart `resume_waiting` picks it up again (design §10)."""
    backlog: Backlog = context.bot_data["backlog"]
    backlog.wait_on(job_id, user_id, chat_id, message_id, kind)
    give_up = RECEIPT_GIVE_UP_AFTER if kind == "receipt" else GIVE_UP_AFTER
    reply = await wait_for_reply(context, user_id, job_id, chat_id, message_id, give_up)
    await send_reply(context, user_id, chat_id, message_id, reply)
    backlog.done_waiting(job_id)  # only once the reply is sent: a restart before this sends it again


async def wait_for_reply(
    context: Any, user_id: int, job_id: int, chat_id: int, message_id: int, give_up_after: int = GIVE_UP_AFTER
) -> Reply:
    """Check the job until it's done; tell the user if it's slow. Every 2 s at first; after
    `give_up_after`, say it's still queued and check every 30 s, up to 2 hours (ADR 0012, 0035),
    so an answer that comes late still arrives instead of saving silently."""
    api: ApiClient = context.bot_data["api"]
    waited = 0
    told_still_working = told_still_queued = False
    while waited < MAX_WAIT:
        pause = POLL_SECONDS if waited < give_up_after else SLOW_POLL_SECONDS
        await asyncio.sleep(pause)
        waited += pause
        try:
            job = await api.get_job(user_id, job_id)
        except httpx.HTTPError:
            # A short blip (server busy or restarting): the job is saved there, so keep checking.
            log.warning("Could not check job %s; will retry", job_id)
            continue
        if job["status"] == "done":
            return job["result"]
        if job["status"] == "failed":
            # The server's reply: the reason and a Retry button (ADR 0028); older jobs have none.
            result = job.get("result") or {}
            return (
                {"text": result["text"], "buttons": result.get("buttons", [])}
                if "text" in result
                else text_reply(WENT_WRONG)
            )
        if waited >= STILL_WORKING_AFTER and not told_still_working:
            await say(context, chat_id, message_id, STILL_WORKING)
            told_still_working = True
        if waited >= give_up_after and not told_still_queued:
            await say(context, chat_id, message_id, STILL_QUEUED)
            told_still_queued = True
    return text_reply(GAVE_UP)


def is_server_down(exc: httpx.HTTPError) -> bool:
    """Keep it for later: unreachable, up but unable to work (503: database or model down), or
    refusing our token (401/403, e.g. changed on one machine only; ADR 0035). Dropping items for a
    setup mistake would empty the backlog."""
    if isinstance(exc, httpx.TransportError):
        return True
    if not isinstance(exc, httpx.HTTPStatusError):
        return False
    code = exc.response.status_code
    if code in (401, 403):
        log.error("The server refused our token (%s): check KIRANI_API_TOKEN on both machines", code)
    return code in (401, 403, 503)


async def send_now(context: Any) -> bool:
    """Send straight away only if nothing older is waiting (so order is kept) and the server can
    do the work now."""
    backlog: Backlog = context.bot_data["backlog"]
    return not backlog.has_queued() and await context.bot_data["api"].healthy()


async def drain_backlog(app: Application) -> None:
    """Runs for the bot's whole life: every 30 s, if anything is queued and the server is back,
    send it all, oldest first, and answer each as usual."""
    backlog: Backlog = app.bot_data["backlog"]
    while True:
        await asyncio.sleep(DRAIN_EVERY)
        try:
            if backlog.has_queued() and await app.bot_data["api"].healthy():
                await _send_queued(app, backlog)
        except Exception:  # never let the loop die: the backlog would stop being sent
            log.exception("Backlog drain failed; will try again")


async def _send_queued(app: Application, backlog: Backlog) -> None:
    api: ApiClient = app.bot_data["api"]
    for item in backlog.queued():
        try:
            job_id = await _submit(api, item)
        except httpx.HTTPError as exc:
            if is_server_down(exc):
                return  # down again: the rest waits for the next check, still in order
            # Refused (e.g. a bad photo): drop it and say so, or it would block the queue forever.
            log.exception("API refused backlog item %s", item.id)
            backlog.remove(item.id)
            await say(app, item.chat_id, item.message_id, WENT_WRONG)
            continue
        # The server has it now (a resend after a crash here is harmless: it skips message ids it
        # has seen). Record the wait before removing it from the queue, so a restart loses neither.
        backlog.wait_on(job_id, item.telegram_user_id, item.chat_id, item.message_id, item.kind)
        backlog.remove(item.id)
        if item.kind == "receipt":
            await say(app, item.chat_id, item.message_id, READING)
        _spawn(app, answer(app, item.telegram_user_id, job_id, item.chat_id, item.message_id, item.kind))


async def _submit(api: ApiClient, item: Queued) -> int:
    if item.kind == "receipt":
        return await api.submit_receipt(item.telegram_user_id, item.message_id, item.photos)
    assert item.text is not None
    return await api.submit_message(item.telegram_user_id, item.message_id, item.text)


def _spawn(app: Application, work: Any) -> None:
    """Run in the background. asyncio keeps only a weak reference to a task, so we keep a strong
    one until it finishes, or it could be cleaned up half-way."""
    tasks: set[asyncio.Task] = app.bot_data["tasks"]
    task = asyncio.create_task(work)
    tasks.add(task)
    task.add_done_callback(tasks.discard)


async def start(app: Application) -> None:
    """At start: set the menu, keep waiting for jobs a restart cut off, and start the backlog loop."""
    # Set on every start, so the menu always matches the code (no manual BotFather step).
    await app.bot.set_my_commands(MENU)
    backlog: Backlog = app.bot_data["backlog"]
    for wait in backlog.waiting():
        log.info("Resuming the wait for job %s", wait.job_id)
        _spawn(app, answer(app, wait.telegram_user_id, wait.job_id, wait.chat_id, wait.message_id, wait.kind))
    _spawn(app, drain_backlog(app))


async def close_api(app: Application) -> None:
    await app.bot_data["api"].close()
    app.bot_data["backlog"].close()


def handlers() -> list[Any]:
    """Which function handles which update. UpdateType.MESSAGE means new messages only: by default
    the library also passes edited ones, which would re-run "/undo" or repeat an old answer."""
    new = filters.UpdateType.MESSAGE
    return [
        CommandHandler(list(COMMANDS), handle_command, filters=new),
        # ~filters.COMMAND: "/undo" is a command, not a pantry update for the model.
        MessageHandler(new & filters.TEXT & ~filters.COMMAND, handle_message),
        MessageHandler(new & filters.PHOTO, handle_photo),
        MessageHandler(filters.UpdateType.EDITED_MESSAGE, handle_edit),
        CallbackQueryHandler(handle_button),
    ]


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx logs every request URL at INFO, and Telegram URLs contain the bot token. Keep it out of logs.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    settings = load_settings()
    app = (
        Application.builder()
        .token(settings.telegram_token)
        # Handle messages side by side, so one slow job doesn't hold up the next message.
        .concurrent_updates(True)
        .post_init(start)
        .post_shutdown(close_api)
        .build()
    )
    app.bot_data["settings"] = settings
    app.bot_data["api"] = ApiClient(settings.api_url, settings.api_token)
    app.bot_data["backlog"] = Backlog(settings.backlog_path)
    app.bot_data["tasks"] = set()  # background work started by the bot (see _spawn)
    app.bot_data["albums"] = {}  # media_group_id -> the album's photos so far (handle_photo)
    app.bot_data["recent_albums"] = RecentAlbums(LATE_PHOTO_WINDOW, order=lambda m: m.message_id)
    app.bot_data[
        "last_buttons"
    ] = {}  # Telegram user id -> (chat id, message id) of their message with buttons
    for handler in handlers():
        app.add_handler(handler)
    # Long polling: the bot asks Telegram for new messages, so the Pi opens no port.
    app.run_polling()


if __name__ == "__main__":
    main()
