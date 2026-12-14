"""PostgreSQL에 연결하는 엔진을 만든다.

엔진은 연결 하나가 아니라 연결 여러 개를 모아 두고 빌려주는 곳(커넥션 풀)이다. 프로그램에 하나만 만들어 나눠 쓴다.
비동기(async)로 하지 않은 이유: 지금 엔드포인트가 모두 동기 함수라 FastAPI가 스레드에서 돌린다. 동기 연결로 충분하다.
"""
from sqlalchemy import Engine, create_engine

from charbot.config import DatabaseSettings


def make_engine() -> Engine:
    # import할 때가 아니라 부를 때 주소를 읽는다. DB 주소가 없어도 이 모듈을 import할 수 있어야 한다.
    return create_engine(DatabaseSettings().database_url.get_secret_value())
