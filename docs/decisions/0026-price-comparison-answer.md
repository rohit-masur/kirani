# 0026 — Price comparison: which price, which unit, mixed units

- **Date:** 2026-12-08
- **Status:** accepted

## Context
Slice 6 answers "where is X cheapest?" from saved receipt lines. Design §6 and §9 give the unit
price ((line price − discount) ÷ (quantity × pack size)) and say weights compare with weights,
volumes with volumes, and "each" only with "each". Still open: which of a store's prices to use,
which unit to show, and what to do when one item was bought by weight at one store and by count
at another.

## Options
- Which price per store:
  1. The latest, with its date.
  2. The lowest ever seen.
  3. The average over the last 90 days.
- Which unit to show:
  1. US: per lb and per fl oz.
  2. Metric: per kg and per L (design §6 as first written).
  3. Per oz and per fl oz.
- One item bought by weight and by count:
  1. Separate groups: weight lines compared with each other, count lines with each other.
  2. Only the unit most of the item's lines have; say how many were left out.

## Decision
- Each store's latest unit price, with the date of that receipt; stores sorted cheapest first.
- Weights shown per lb, volumes per fl oz, counts per each.
- An item with lines in more than one kind of unit gets one short list per kind.

Smaller points, Claude's calls:
- Lines without a pack size can't be compared; the answer says how many were left out.
- Prices under 10 cents are shown in cents with one decimal ("3.1¢/fl oz", as US shelf tags do);
  others in dollars and cents ("$0.59/lb").
- `items.unit` (design §6) isn't needed for this and stays empty; the unit comes from each line.
- No model call: the question is already recognized in slice 3; the answer is Python and SQL.

## Why
The latest price is what you'd pay on the next trip, and a sale from months ago doesn't
mislead. US units match the receipts and the shelf tags in the aisle, so the answer can be checked
against a tag. Separate groups hide nothing and guess nothing, as design §9 already said for "each".
*(Claude's summary of the trade-offs; confirmed by the owner on 2026-12-10.)*
