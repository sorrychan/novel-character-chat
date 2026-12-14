"""alembic 명령을 칠 때마다 실행되는 파일. 어느 DB에, 어떤 테이블 정의로 작업할지 알려 준다.

alembic이 만들어 준 것에서 DB에 붙지 않고 SQL만 뽑는 모드(--sql)는 쓰지 않아서 뺐다.
"""
from logging.config import fileConfig

from alembic import context

from charbot.storage.db import make_engine
from charbot.storage.models import Base

fileConfig(context.config.config_file_name)

if context.is_offline_mode():
    raise SystemExit("--sql 모드는 쓰지 않는다. DB를 켜고 그냥 실행한다.")

with make_engine().connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    # 중간에 실패하면 이번에 바꾼 것을 모두 되돌린다. PostgreSQL은 테이블을 만드는 일도 트랜잭션으로 되돌릴 수 있다.
    with context.begin_transaction():
        context.run_migrations()
