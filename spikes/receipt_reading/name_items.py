"""Ask qwen3.5:4b what each abbreviated receipt name is. Run on the server: python3 name_items.py"""

import json
from common import chat
names = {"Costco": ["MICROGREENS","POTATOES","FRESH ROSES","FAGE GRK 48Z","ROMA TOMATO","ORG SPINACH","ORG MEDITERR","AMUL MILK","ARTSN WHEAT"],
         "Safeway": ["LDR MILK CHOC STIC","LINDOR STICK CRML","LINDT LINDOR PISTA","GLDN WHEAT BRD","AMAZON 2024"]}
schema = {"type": "array", "items": {"type": "object", "required": ["raw_text", "item", "detail", "is_food", "confidence"],
  "properties": {"raw_text": {"type": "string"}, "item": {"type": "string"}, "detail": {"type": "string"},
                 "is_food": {"type": "boolean"}, "confidence": {"type": "string", "enum": ["high", "medium", "low"]}}}}
for store, lines in names.items():
    prompt = (f"These are item names printed on a {store} receipt, often abbreviated. For each, give the plain, generic "
              'pantry item (e.g. "eggs", "greek yogurt"), a short detail (brand, variety, size), whether it is food, '
              "and your confidence. Do not guess wildly: use low confidence when unsure.\n" + "\n".join(lines))
    reply, secs = chat("qwen3.5:4b", prompt, schema=schema)
    print(f"== {store} ({secs:.1f}s)")
    for r in json.loads(reply):
        print(f"  {r['raw_text']:20} -> {r['item']:22} | {r['detail'][:42]:42} | food={r['is_food']} | {r['confidence']}")
