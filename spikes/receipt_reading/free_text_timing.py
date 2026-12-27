"""Time qwen3.5:4b on a few free-text pantry messages (design §14, slice 2).

Run on the server:  python3 free_text_timing.py
"""

from common import chat

MODEL = "qwen3.5:4b"

# Design §8's text-message format.
TEXT_SCHEMA = {
    "type": "object",
    "required": ["intent", "changes", "question"],
    "properties": {
        "intent": {"type": "string", "enum": ["update", "question", "unknown"]},
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["item", "state"],
                "properties": {"item": {"type": "string"}, "state": {"type": "string", "enum": ["have", "low", "out"]}},
            },
        },
        "question": {
            "type": ["object", "null"],
            "properties": {"kind": {"type": "string", "enum": ["have", "cheapest"]}, "item": {"type": "string"}},
        },
    },
}

RULES = """You turn a pantry message into JSON.
- intent "update": the message says what we have, are low on, or are out of. List each item
  with state have / low / out. Use the plain, singular item name ("eggs" stays "eggs").
- intent "question": "do we have X?" (kind "have") or "where is X cheapest?" (kind "cheapest").
- intent "unknown": anything else.
Message: """

MESSAGES = [
    "out of milk",
    "bought eggs and bread",
    "used half the can of tomatoes",
    "do we have rice?",
    "where are eggs cheapest",
]


def main() -> None:
    _, load = chat(MODEL, "Reply with OK.")
    print(f"Loading {MODEL}: {load:.1f}s\n")
    for message in MESSAGES:
        reply, seconds = chat(MODEL, RULES + message, schema=TEXT_SCHEMA)
        print(f"{seconds:5.1f}s  {message!r}\n       {reply}\n")


if __name__ == "__main__":
    main()
