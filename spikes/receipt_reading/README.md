# Spike: reading receipts (slice 2)

Throwaway test. Question: which way of reading receipts works on our own hardware?

- **A**: the photo goes straight to a vision model, **qwen3.5:4b**.
- **B**: **Tesseract** OCR turns the photo into text, then the text model **qwen3:8b** reads that.

Both ask for the same JSON (design §8's receipt format, plus `discount`, `subtotal`, `tax`),
with temperature 0 and `"think": false`. The result decides slice 5 and is recorded in an ADR.

## Files

| File | What it does |
|---|---|
| `common.py` | The Ollama call, the receipt JSON schema, the instructions (prompt) |
| `read_receipts.py` | Runs A and B on every receipt, saves answers and timings to `results/` |
| `score.py` | Compares answers with the correct ones, prints a table |
| `free_text_timing.py` | Times qwen3.5:4b on five pantry messages (design §14 asks for this too) |
| `name_items.py` | Asks qwen3.5:4b what each abbreviated printed name is ("FAGE GRK 48Z" → Greek yogurt) |

Standard library only, so it runs on the server with plain `python3`.

## Data (not in git)

Receipts show card digits, addresses and what we buy, so they stay out of the repo.

```
~/kirani-receipts/             (Mac)
├── originals/                 the files as received (PDF, HEIC)
├── images/                    upright PNGs, long edge 1600 px
├── expected/<receipt>.json    the correct answer, and which images make up the receipt
└── results/                   model answers, copied back from the server
```
On the server the same `images/`, `expected/` and `results/` live in `~/kirani-spike/`.

The correct answers for the first two receipts were drafted by Claude from the images
(so those two images went to Anthropic once, at development time) and checked by the owner.

## Preparing images

- **iPhone HEIC**: `sips -s format png -r 90 ...` then remove the PNG's `eXIf` block.
  iPhones store photos sideways plus an "rotate me" marker; Ollama ignores the marker, so the
  pixels must be turned upright. (Telegram re-saves photos upright; check that in slice 5.)
- **PDF**: each page rendered to PNG with macOS PDFKit (a small Swift script, kept in the
  session scratchpad). `sips` only converts the first page.

## Running

```
rsync -a spikes/receipt_reading/*.py ~/kirani-receipts/images ~/kirani-receipts/expected server:kirani-spike/
ssh server 'cd ~/kirani-spike && python3 read_receipts.py ~/kirani-spike && python3 free_text_timing.py'
rsync -a server:kirani-spike/results/ ~/kirani-receipts/results/
python3 spikes/receipt_reading/score.py ~/kirani-receipts
```
The live bot keeps working during a run, but answers slowly while the models are busy.

## Findings so far

**Format (from writing the correct answers):**
- Costco's lines add up to the **subtotal**; tax comes on top. The design's "lines must add up
  to the total" check needs to be "lines − discounts + tax = total", so the format needs `tax`.
- Design §8's line format has no `discount`, though §9 and `receipt_lines` do. Safeway's
  "Member Savings" lines need it.
- Non-food lines turn up on real receipts: an Amazon gift card (Safeway), roses (Costco).
  These are the design's "skip" lines.

**Run 1 (2026-12-02, server, CPU only, 2 receipts):**

| receipt | approach | seconds | store | date | total | lines | names | discounts | packs | adds up |
|---|---|---|---|---|---|---|---|---|---|---|
| costco_1 (2 pages, digital) | A | 249.6 | ok | ok | ok | 9/9 | 100% | – | 9/9 | yes |
| costco_1 | B | 129.9 | ok | ok | ok | 9/9 | 73% | – | 9/9 | no (tax missed) |
| safeway_1 (crumpled photo) | A | 120.0 | ok | ok | ok | 5/5 | 100% | 3/3 | 5/5 | yes |
| safeway_1 | B | 75.2 | ok | ok | x 50.00 | 2/5 | 92% | 0/3 | 2/2 | no |

- **A was perfect on both**, including Safeway's three Member Savings discounts and Costco's
  "48Z" → 48 oz. B's text model did what it could, but Tesseract garbled the crumpled photo
  (1.79 read as 1.86, "LDR MILK" as "LOR WILK", the balance lost), so B can't be better than its OCR.
  On the clean Costco PDF, B kept the item numbers in the names, missed the tax and gave the unit as "Z".
- **A is slow on this machine**: 2 minutes for one photo, 4 minutes for two pages (the second
  page nearly empty). The CPU ran at 92–97 °C, so it may have been slowing itself down.
- **Context size**: two pages plus instructions are ~4,200 tokens; Ollama's default context is
  4,096, so the first Costco A call failed with HTTP 400. `num_ctx` is now 8192. Up to 4 photos
  per receipt (design §9) needs this set on purpose.
- **Free text (qwen3.5:4b)**: 4.5–9.3 s per message. 3 of 5 right. Wrong: "used half the can of
  tomatoes" came back `unknown` (should be tomatoes → low); "do we have rice?" also invented a
  change (rice → have). The slice 3 prompt needs examples, and Python checks should drop changes
  from questions.

- **Naming items (qwen3.5:4b, text only, 14 printed names)**: 11 right ("FAGE GRK 48Z" → Greek
  yogurt, "AMUL MILK" → milk, roses and the gift card flagged as not food). Wrong or unsure:
  "ARTSN WHEAT" → "wheat pasta" with *high* confidence (probably artisan bread), "ORG MEDITERR" →
  olives (medium; it's a Taylor Farms Organic Mediterranean chopped salad kit, 12 oz × 2, Costco item
  8370, found by searching the item number), "GLDN WHEAT BRD" → "bread roll". Its confidence can't be trusted, which
  supports the design: model names are draft proposals, fixes become store aliases. 40–65 s per receipt.

- **Idea for slice 5 (not decided)**: Costco and Safeway print a store item number next to each
  name (8370, 824383). It's stable per product, while names are abbreviated. Store aliases could
  match on the item number when present and fall back to the printed text. That means reading the
  item number too, which the schema doesn't ask for yet.

- **Checked by item number (web search)**: ARTSN WHEAT (Costco 2061764) = Artesano Golden Wheat
  bread, 2 × 20 oz (model: "wheat pasta", high confidence: wrong). GLDN WHEAT BRD (Safeway) = the
  same Artesano Golden Wheat bread, 20 oz (model: "bread roll"). LINDT LINDOR PISTA = Lindor
  Pistachio milk chocolate stick, 1.3 oz (model: "white chocolate"). AMAZON 2024 = $50 Amazon
  gift card, not food (model: unknown, low: right to be unsure). In all, 4 of 14 names wrong or
  off, 2 of them with high confidence.
- **Same product, two stores**: the Artesano bread is about $0.14/oz at Costco ($5.79 for 2 × 20 oz)
  vs about $0.32/oz at Safeway ($6.49 for 20 oz). Neither receipt prints the pack size, so this is
  the design's "set the pack size once, the alias remembers it" case.

**Run 2 (2026-12-02, all 5 receipts, `num_ctx` 8192, server CPU only):**

| receipt | approach | seconds | store | date | total | lines | names | amounts | adds up |
|---|---|---|---|---|---|---|---|---|---|
| apnimandi_1 (photo, new store) | A | 111 | ok | ok | ok | 2/4 | 100% | 0/2 | no |
| apnimandi_1 | B | 92 | ok | ok | ok | 2/4 | 97% | 0/2 | no |
| costco_1 (2-page PDF) | A | 243 | ok | ok | ok | 9/9 | 100% | 9/9 | yes |
| costco_1 | B | 128 | ok | ok | ok | 9/9 | 73% | 8/9 | no |
| costco_2 (photo, pen marks) | A | 116 | ok | x 2024-12-07 | ok | 4/4 | 100% | 4/4 | yes |
| costco_2 | B | 59 | x "SELFACHEg" | x | ok | 4/4 | 98% | 2/4 | yes |
| honest_1 (sideways, restaurant) | A | 110 | ok | x 2012-12-26 | ok | 3/3 | 68% | 3/3 | yes |
| honest_1 | B | 67 | x "Costco" | x | x | 0/3 | 0% | – | no |
| safeway_1 (crumpled photo) | A | 128 | ok | ok | ok | 5/5 | 100% | 5/5 | yes |
| safeway_1 | B | 80 | ok | ok | x | 2/5 | 92% | 2/2 | no |

A's mistakes (all fixable with prompt rules or Python checks, ADR 0006):
- **Unit price instead of line total** (Apni Mandi): "3 × $1.89 … $5.67" came back as 1.89, and
  ginger "0.68 lb @ $1.69/lb … $1.15" as 1.69. It also left the sizes in the names ("2lb", "560g")
  out of pack_size. The "adds up" check catches this (lines 11.56 vs total 14.80).
- **Dates**: "12/2/26" read as 2012-12-26 (US M/D/YY), and a date half-covered by a black
  highlight guessed as 2024-12-07. A check "not in the future, not more than ~60 days old,
  otherwise use the day it was sent and flag it" would catch both.
- **"Regular"** (an order modifier with no price) took Extra Pav's price on the restaurant receipt.
- Sideways text and pen scribbles were read fine.

B: Tesseract can't read sideways text (wrong store, total and every line on Honest), misreads
store names on photos, and gets every photo date wrong. B is out.

Performance (15-second log, `health.csv`): A ran 04:40–04:51, CPU ~400% (4 cores), avg 93 °C,
max 99 °C, at or above 95 °C in 17 of 45 samples, at least 5.0 GB memory free. B ran 04:51–04:58,
avg 84 °C, max 96 °C, at least 3.4 GB free. Kirani's API answered throughout. Single photos take
~2 minutes with A; the 2-page PDF ~4. The CPU sits near its throttling point under A, so a cooler
machine would be somewhat faster.

Item check: KS ORG A2 PR (Costco 1462714) = Kirkland Signature Organic A2 whole milk, 3 × half gallon.

**Run 3 (2026-12-02, A only, new prompt rules):** added general rules with made-up examples
(line total not unit price, quantity × price and weighed lines, sizes anywhere in the name, US
M/D/YY dates, no-price option lines aren't items).

| receipt | seconds | date | total | lines | amounts | adds up |
|---|---|---|---|---|---|---|
| apnimandi_1 | 119 | ok | ok | 4/4 | 3/4 | yes |
| costco_1 | 259 | ok | ok | 9/9 | 9/9 | yes |
| costco_2 | 124 | x 2025-12-07 | ok | 4/4 | 4/4 | yes |
| honest_1 | 115 | x 2024-12-26 | ok | 2/3 | 2/2 | no |
| safeway_1 | 135 | ok | ok | 5/5 | 5/5 | yes |

- Fixed: Apni Mandi line totals, the weighed ginger (0.68 lb, $1.15), sizes from names.
- New slip: "Maggi … 560g" came back as 0.56 lb. A "keep units as printed" rule (with a made-up example) was added
  afterwards and is **not yet tested**.
- Still wrong: both hard dates (one half-hidden under a black highlight, one "12/2/26" on a
  sideways restaurant slip). Both are implausible (a year or more old), so a Python date check
  is the fix, not more prompt rules.
- The restaurant slip dropped one line this time ($7.47 Extra Pav); "adds up" flags it.
- Totals for A over runs 2–3: store 5/5, total 5/5, lines 24/25 (run 3), dates 3/5.
- Performance: avg 87 °C, max 96 °C, ≥ 95 °C in 3 of 49 samples (cooler than run 2), at least
  5.0 GB memory free, ~2 min per photo, ~4 min for the 2-page PDF.
- Caution: the rules were tuned on these same 5 receipts. The next new receipts are the real check.

**Rotation test (2026-12-02):** photos physically turned (no EXIF marker) at 0/90/180/270°.
- Tesseract's orientation detection (`--psm 0`) is unusable on receipts: by default it gives up
  ("too few characters"); with `min_characters_to_try=10` it guessed wrong on most upright photos,
  confidence near 0.
- qwen3.5:4b on a 512 px copy, asked "which way does the text read?" (~7 s each): upright 1/1,
  upside down 2/2, sideways 0/4 (called them upright or upside down).
- So: upside-down photos can be caught cheaply; sideways ones can't, by either tool. The full
  reading of the sideways restaurant photo still got store, total and lines (not the date).
- Not added to the spike runs (owner's call); options are listed in ADR 0014 for slice 5.

**Speed**: the owner is fine with a few minutes per receipt for a home tool (2026-12-02).

**Decision**: approach A, recorded in [ADR 0014](../../docs/decisions/0014-receipts-read-by-vision-model.md).
