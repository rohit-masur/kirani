"""The shape of every reply the Pi shows (ADR 0016): {"text": ..., "buttons": [{"label", "action"}]}.

Its own module so that messages.py and the receipt code can both use it without importing each other.
"""


def reply(text: str, buttons: list[dict[str, str]] | None = None) -> dict:
    return {"text": text, "buttons": buttons or []}
