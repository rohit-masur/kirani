"""Receipt photos from the Pi: check them, then keep them on the server's disk (design §9, ADR 0020).

The Pi is treated as less trusted (ADR 0010), so every photo is checked before it's written.
"""

import base64
import binascii
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024  # Telegram photos are ~200 KB; this only stops something absurd
# The first bytes of a file say what it is ("magic numbers"), whatever its name.
KINDS = {b"\xff\xd8\xff": ".jpg", b"\x89PNG\r\n\x1a\n": ".png"}


class BadPhotoError(ValueError):
    """Not a usable photo; the API answers 422."""


def decode_photo(text: str) -> tuple[bytes, str]:
    """base64 text -> (the photo's bytes, its file extension)."""
    try:
        data = base64.b64decode(text, validate=True)  # validate: refuse stray characters, don't skip them
    except binascii.Error as exc:
        raise BadPhotoError("not base64") from exc
    if len(data) > MAX_BYTES:
        raise BadPhotoError("photo over 10 MB")
    for start, extension in KINDS.items():
        if data.startswith(start):
            return data, extension
    raise BadPhotoError("not a JPEG or PNG")


def save_photos(folder: Path, user_id: int, telegram_message_id: int, photos: list[str]) -> list[str]:
    """Check every photo first, then write them all. Returns the saved paths, in order."""
    decoded = [decode_photo(text) for text in photos]
    paths = []
    for n, (data, extension) in enumerate(decoded, start=1):
        # The same album resent gets the same names, so it overwrites itself instead of piling up.
        path = folder / f"{user_id}-{telegram_message_id}-{n}{extension}"
        path.write_bytes(data)
        paths.append(str(path))
    return paths
