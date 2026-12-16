"""users 표가 스스로 막는 것을 확인한다. 가입 코드가 실수해도 DB에서 걸려야 하는 것들이다."""
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from charbot.storage.models import UserRow


def add_user(engine, email: str) -> None:
    with Session(engine) as session, session.begin():
        session.add(UserRow(email=email, password_hash="가짜 해시"))


def test_the_same_email_cannot_join_twice(db_engine) -> None:
    add_user(db_engine, "reader@example.com")

    with pytest.raises(IntegrityError, match="uq_users_email"):
        add_user(db_engine, "reader@example.com")


def test_an_email_with_capitals_is_refused(db_engine) -> None:
    """막지 않으면 Reader@와 reader@가 서로 다른 사람으로 가입된다."""
    with pytest.raises(IntegrityError, match="ck_users_email_lower"):
        add_user(db_engine, "Reader@example.com")
