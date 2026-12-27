# 0016 — Reply format: text plus buttons that carry an API path

- **Date:** 2026-12-02
- **Status:** accepted

## Context
Design §7 says the service returns ready-to-show reply text plus the buttons to attach, so the Pi
stays thin. Slice 3 adds the first buttons (Save, Cancel), so the exact shape is needed.
Telegram lets each button carry up to 64 bytes of hidden data, returned when it's tapped.

## Options
1. **Label + action:** `{"text": ..., "buttons": [{"label": "Save", "action": "/drafts/7/confirm"}]}`.
   On a tap the Pi posts to the action path and shows the reply in place. New buttons (Fix, Retry)
   need no bot change.
2. **Draft id only:** `{"text": ..., "draft_id": 7}`. Smaller, but the Pi decides which buttons to
   draw and which endpoints to call, so every new button means a bot change.

## Decision
Option 1. Every reply (job results, confirm, cancel) has the shape
`{"text": str, "buttons": [{"label": str, "action": str}]}`; `buttons` is empty when there are none.
The action is a path on the Kirani API, posted with the usual token and user headers.

## Why
Keeps the Pi a relay (design §7): what to show and what a tap does are decided in one place, the
Kirani service. An action path like `/drafts/12345/confirm` fits easily in Telegram's 64 bytes.
