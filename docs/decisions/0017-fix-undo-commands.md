# 0017 — Fix, undo and commands: where state lives and how they reach the server

- **Date:** 2026-12-03
- **Status:** accepted; the undo preview (an undo draft waiting for confirmation) is replaced by
  ADR 0019, where undo acts at once. The rest still holds.

## Context
Slice 4 adds Fix, /undo, /cancel and /help. Design §7 and §10 describe what they do but not
where the "fixing" state is kept, what undo does when an item changed since, how commands
travel, or how an undo preview waits for confirmation.

## Options
- Where "this person is fixing draft 7" is remembered:
  1. On the server: tapping Fix marks the draft; the next message still goes to POST /messages
     and the server routes it to the fix parser.
  2. In the Pi's memory: the bot sends the next message to POST /drafts/{id}/fix. Lost on restart.
  3. A Telegram "reply to" prompt: clear in the chat, but the Pi must map prompt → draft.
- /undo when an item in that save was changed since (e.g. by the other user):
  1. Skip that item and say so in the preview; undo the rest.
  2. Refuse the whole undo.
  3. Undo anyway, overwriting the newer change.
- How /undo, /cancel, /help reach the server:
  1. Their own endpoints (POST /undo, POST /cancel, GET /help), answering at once.
  2. As text through POST /messages, recognised before the model; each waits for the job poll.
- How an undo preview waits for confirmation:
  1. As a draft of kind `undo`, reusing Save/Cancel, one-open-draft, expiry and change_log.draft_id.
  2. Separate undo endpoints with their own confirm, expiry and double-tap handling.

## Decision
Option 1 in each case. The fixing state is stored on the draft on the server, and
POST /drafts/{id}/fix only starts fixing. Undo skips items changed since the save and says so.
/undo, /cancel and /help have their own endpoints. An undo preview is a draft of kind `undo`.

## Why
Keeps the Pi a relay and all state on the server, where it survives restarts (design §7);
never overwrites someone's newer change; commands answer without waiting on the job poll; undo
reuses the draft machinery instead of duplicating it.
