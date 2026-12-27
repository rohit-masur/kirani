import psycopg
import pytest

from kirani_server.users import UserExistsError, add_user, find_user


def test_add_user_creates_user(db: psycopg.Connection) -> None:
    user_id = add_user(db, telegram_id=111, name="User 1")

    user = find_user(db, telegram_id=111)
    assert user is not None
    assert user.id == user_id
    assert user.name == "User 1"


def test_adding_same_telegram_id_twice_is_refused(db: psycopg.Connection) -> None:
    add_user(db, telegram_id=111, name="User 1")

    with pytest.raises(UserExistsError):
        add_user(db, telegram_id=111, name="Someone else")


def test_unknown_telegram_id_is_not_found(db: psycopg.Connection) -> None:
    assert find_user(db, telegram_id=999) is None
