"""Late album photos (review finding 4, ADR 0028): an album sent in the last minute takes a late
photo back in, so the whole receipt is read again as one."""

from kirani_bot.albums import RecentAlbums


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_a_late_photo_joins_its_album() -> None:
    clock = Clock()
    recent = RecentAlbums(window=60, clock=clock)
    recent.sent("album-1", [1, 2])
    clock.now += 30

    assert recent.merge("album-1", [3]) == ([1, 2, 3], True)


def test_the_merged_album_is_remembered_for_another_late_photo() -> None:
    clock = Clock()
    recent = RecentAlbums(window=60, clock=clock)
    recent.sent("album-1", [1, 2])
    merged, _ = recent.merge("album-1", [3])
    recent.sent("album-1", merged)
    clock.now += 50

    assert recent.merge("album-1", [4]) == ([1, 2, 3, 4], True)


def test_after_a_minute_it_is_a_new_receipt() -> None:
    clock = Clock()
    recent = RecentAlbums(window=60, clock=clock)
    recent.sent("album-1", [1, 2])
    clock.now += 61

    assert recent.merge("album-1", [3]) == ([3], False)


def test_another_album_is_not_mixed_in() -> None:
    recent = RecentAlbums(window=60, clock=Clock())
    recent.sent("album-1", [1, 2])

    assert recent.merge("album-2", [7]) == ([7], False)


def test_photos_keep_the_albums_order() -> None:
    recent = RecentAlbums(window=60, clock=Clock())
    recent.sent("album-1", [2, 3])

    merged, _ = recent.merge("album-1", [1])  # arrived late, but it's the album's first photo

    assert merged == [1, 2, 3]


def test_old_albums_are_forgotten() -> None:
    clock = Clock()
    recent = RecentAlbums(window=60, clock=clock)
    recent.sent("album-1", [1])
    clock.now += 61
    recent.sent("album-2", [5])

    assert len(recent) == 1
