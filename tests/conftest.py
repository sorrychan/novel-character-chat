"""PostgreSQL을 쓰는 테스트의 준비.

테스트는 개발용 DB(charbot)가 아니라 같은 서버의 테스트용 DB(charbot_test)를 쓴다.
테스트마다 테이블을 비워서, 앞 테스트가 남긴 대화가 뒤 테스트에 섞이지 않게 한다.
DB가 꺼져 있으면 테스트를 건너뛰지 않고 실패시킨다. 건너뛰면 저장소 테스트가 안 돈 것을 모르고 지나간다.
"""
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import OperationalError

ROOT = Path(__file__).resolve().parents[1]
# .env를 읽지 않는다. 읽으면 내 맥의 설정에 따라 결과가 달라진다. 값은 compose.yaml의 개발용 DB와 같다.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://charbot:charbot@127.0.0.1:5432/charbot_test"
)
TABLES = "discarded_replies, messages, conversations, users"


def _create_database_if_missing(url: str) -> None:
    # 데이터베이스를 만드는 명령은 트랜잭션 안에서 할 수 없어서 AUTOCOMMIT으로 따로 붙는다.
    # 볼륨이 이미 있는 DB 서버에서도 돌아야 해서, 첫 실행 때만 도는 초기화 스크립트 대신 여기서 만든다.
    target = make_url(url)
    admin = create_engine(target.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as connection:
            exists = connection.scalar(text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": target.database})
            if not exists:
                connection.execute(text(f'CREATE DATABASE "{target.database}"'))
    except OperationalError as error:
        pytest.exit(f"테스트용 PostgreSQL에 붙지 못했다. `docker compose up -d --wait`로 켰는지 확인한다.\n{error}", returncode=1)
    finally:
        admin.dispose()


@pytest.fixture(scope="session")
def pg_engine() -> Iterator[Engine]:
    """테스트 전체에서 한 번만 만든다. 테이블은 개발용 DB와 같은 마이그레이션으로 만든다.

    모델에서 바로 create_all을 하지 않는 이유: 마이그레이션 파일이 모델과 어긋나면 테스트에서 드러나게 하려고.
    """
    _create_database_if_missing(TEST_DATABASE_URL)
    engine = create_engine(TEST_DATABASE_URL)
    config = Config(ROOT / "alembic.ini")
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db_engine(pg_engine: Engine) -> Engine:
    """테스트 하나가 쓸 빈 DB. RESTART IDENTITY로 번호도 1부터 다시 매긴다."""
    with pg_engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY"))
    return pg_engine
