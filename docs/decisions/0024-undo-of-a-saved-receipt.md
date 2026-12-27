# 0024 — Undo of a saved receipt: items another receipt still lists

- **Date:** 2026-12-08
- **Status:** accepted

## Context
Slice 5c-3 builds Undo for a saved receipt. ADR 0020 and 0021 already decided what it does: the
receipt and its lines are removed (a full copy is kept in the change log, so undoing the undo
rebuilds it with the same ids), items go back to how they were, and the store's aliases stay.
The code review (finding 5) found a case neither covers: undo would remove an item that was new in
the change being undone, but another saved receipt's line still points to it. The database refuses
that delete, so the person would see an error. This also affects text updates: "bought poha"
adds poha, the other person's receipt then lists poha, and /undo of the text update fails.

## Options
1. Leave the item as it is and say why ("on another receipt"); undo the rest. Same rule as an
   item changed since (ADR 0017).
2. Keep the item but set it to "out".
3. Unlink the other receipt's lines (they become unknown) and remove the item.

## Decision
Option 1. The reply says "Blueberries: left as is (on another receipt)". Lines of the receipt
being undone don't count, since they are removed first.

Smaller points, Claude's calls:
- Undoing an undo when an item couldn't come back (another item with its name was added since):
  the restored lines point to the item that has that name now, and the reply says "left as is
  (added again since)".
- An alias that pointed to an item the undo removed goes with the item (the table's
  `ON DELETE CASCADE`); undoing the undo doesn't bring that alias back. Every other alias stays.
- The store stays, even if the undone receipt was its only one.

## Why
Undo never breaks or overwrites someone else's data: the other receipt's price history stays
whole, and the item it points to stays as it is. Revisit if leaving such items behind confuses
people in real use.
*(Claude's summary of the trade-offs; confirmed by the owner on 2026-12-10.)*
