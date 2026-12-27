# 0022 — Look up unrecognized products by barcode in Open Food Facts

- **Date:** 2026-12-07
- **Status:** accepted; to be built after receipt Save (slice 5c-2). Changes design §5 ("Telegram
  is the only outside service"): Open Food Facts becomes a second one.

## Context
Receipt matching scored 27/39 on 9 receipts (ADR 0021). Some printed names are too abbreviated for
the model ("KS ORG A2 PR"). The owner asked whether Kirani could look up a store's product code.

## Options
- How to identify a product the model doesn't recognize:
  1. A Search button that opens a web search on the phone; Kirani stays fully local.
  2. Kirani searches automatically from the server.
  3. Neither: the line shows "?" and is fixed by hand; aliases remember it.
- Search service (for option 2):
  1. Brave Search API: the whole web, including Costco item numbers; an account with a card,
     ~$5 per 1,000 searches with a ~$5 monthly credit. (Google's Custom Search JSON API is closed to
     new customers and shuts down on 1 January 2027.)
  2. Open Food Facts: free, no account; real barcodes only (packaged food at Safeway, Whole Foods),
     not Costco's own item numbers or produce.
  3. Both.
- Which lines to search: only lines the model says it doesn't recognize, or every line without a
  store alias.
- When: after Save, or before it.

## Decision
- Kirani looks up unrecognized products automatically, in **Open Food Facts only**, by barcode.
- Only lines the model marks as not recognized, and that have no store alias, are looked up. The
  matching reply gains a "recognized" flag; the reading gains the printed item number.
- What leaves the server: the barcode only (no name, store, price or receipt), plus the
  server's internet address, as for any web request. The local model still does all the reading
  and matching; no cloud AI.
- A failed or slow lookup never blocks a receipt: the line stays "?" and can be fixed by hand.
- Built after receipt Save (5c-2), as its own step, with the eval rerun to check reading and
  matching don't get worse.

## Why
A free, account-free service that only ever sees a barcode keeps nearly all of the privacy of a
fully local app while naming packaged products the model can't. Costco's own item numbers stay a
job for Fix and store aliases.
*(Claude's summary of the trade-offs; confirmed by the owner on 2026-12-10.)*
