"""Albums sent in the last minute (review finding 4, ADR 0028).

Telegram delivers an album as separate photos. If one arrives more than ALBUM_WAIT after the
others, it looks like a new receipt, and its draft would replace the first part's. So the bot
remembers each album it sent for a minute; a late photo is merged with it and the whole album is
read again as one receipt.

No Telegram code here, so it can be tested on the Mac. Kept in memory only: after a Pi restart a
late photo is a new receipt, as before.
"""

import time
from collections.abc import Callable
from typing import Any


class RecentAlbums[Photo]:
    def __init__(
        self,
        window: float = 60,
        clock: Callable[[], float] = time.monotonic,
        order: Callable[[Photo], Any] | None = None,
    ) -> None:
        # monotonic: a clock that only moves forward, unaffected by the Pi's time being adjusted.
        self._window = window
        self._clock = clock
        self._order = order  # how photos sort into the album's order (Telegram: by message id)
        self._albums: dict[str, tuple[float, list[Photo]]] = {}

    def sent(self, key: str, photos: list[Photo]) -> None:
        """This album was just sent: remember it for a minute."""
        self._forget_old()
        self._albums[key] = (self._clock(), list(photos))

    def merge(self, key: str, photos: list[Photo]) -> tuple[list[Photo], bool]:
        """The photos to send for this album, and whether earlier photos were added (a resend)."""
        self._forget_old()
        earlier = self._albums.get(key)
        if earlier is None:
            return photos, False
        return sorted(earlier[1] + photos, key=self._order), True

    def _forget_old(self) -> None:
        now = self._clock()
        for key in [k for k, (at, _) in self._albums.items() if now - at > self._window]:
            del self._albums[key]

    def __len__(self) -> int:
        return len(self._albums)
