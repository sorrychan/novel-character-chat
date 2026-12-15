"""대화 하나의 말을 꺼내는 쿼리가 인덱스 전후로 어떻게 도는지 잰다(2026-12-14, 서버 확장 3단계).

개발용 DB(charbot)나 테스트용 DB(charbot_test)를 건드리지 않는다. 같은 서버에 잼 전용 DB(charbot_bench)를 만들어
테이블을 지우고 다시 만든 뒤 가짜 대화를 채운다. 그래서 돌릴 때마다 처음부터 같은 상태에서 잰다.

--revision으로 어느 마이그레이션까지 올린 테이블에서 잴지 고른다.
  인덱스 전: uv run python scripts/explain_messages.py --revision 65a632f01f59
  인덱스 뒤: uv run python scripts/explain_messages.py --revision head
대화 수를 바꿔 작은 표에서도 본다:   --conversations 10

재는 쿼리는 ChatStore가 실제로 보내는 것(chat_store.messages_query, discarded_query)을 그대로 쓴다.
"""
import argparse
import random
import statistics
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.dialects import postgresql

from charbot.storage.chat_store import discarded_query, messages_query
from charbot.storage.db import make_engine

ROOT = Path(__file__).resolve().parents[1]
TURNS = 10  # 대화 하나에 턴 10번 = 말 20개(사용자 10, 캐릭터 10)

parser = argparse.ArgumentParser()
parser.add_argument("--revision", default="head")
parser.add_argument("--conversations", type=int, default=10_000)
parser.add_argument("--repeat", type=int, default=30, help="대화를 바꿔 가며 몇 번 잴지")
args = parser.parse_args()

# .env의 개발용 DB 주소에서 DB 이름만 바꾼다. 아이디와 비밀번호는 같은 서버라 그대로 쓴다.
dev_url = make_engine().url
bench_url = dev_url.set(database="charbot_bench")

admin = create_engine(dev_url.set(database="postgres"), isolation_level="AUTOCOMMIT")
with admin.connect() as connection:
    if not connection.scalar(text("SELECT 1 FROM pg_database WHERE datname = 'charbot_bench'")):
        connection.execute(text("CREATE DATABASE charbot_bench"))
admin.dispose()

engine = create_engine(bench_url)
config = Config(ROOT / "alembic.ini")
with engine.begin() as connection:
    # downgrade로 내리지 않고 통째로 지운다. 지워진 마이그레이션까지 올라가 있던 DB는 내려갈 길을 못 찾는다.
    # 잼 전용 DB라서 지워도 되는 것이다. 개발용 DB에서 이러면 안 된다.
    connection.execute(text("DROP SCHEMA public CASCADE"))
    connection.execute(text("CREATE SCHEMA public"))
    config.attributes["connection"] = connection
    command.upgrade(config, args.revision)

# 실제처럼 여러 대화가 번갈아 말한다고 보고 턴 순서로 넣는다. 그러면 한 대화의 말이 표 곳곳에 흩어진다.
# 대화별로 몰아서 넣으면 한 대화의 말이 붙어 있어서, 인덱스 없이도 실제보다 빨라 보일 수 있다.
with engine.begin() as connection:
    connection.execute(text(
        "INSERT INTO conversations (model, rag) SELECT 'small', true FROM generate_series(1, :n)"
    ), {"n": args.conversations})
    connection.execute(text("""
        INSERT INTO messages (conversation_id, role, content)
        SELECT c, r.role, repeat('말', 60)
        FROM generate_series(1, :turns) AS t, generate_series(1, :n) AS c,
             (VALUES (1, 'user'), (2, 'assistant')) AS r(k, role)
        ORDER BY t, c, r.k
    """), {"turns": TURNS, "n": args.conversations})
    # 대화 열에 하나꼴로 버린 답이 있다고 본다. 가리키는 답은 그 대화의 첫 캐릭터 답.
    connection.execute(text("""
        INSERT INTO discarded_replies (conversation_id, message_id, content, reason, checker)
        SELECT m.conversation_id, min(m.id), '버린 답', '한글이 아닌 글자', 'code'
        FROM messages m WHERE m.role = 'assistant' AND m.conversation_id % 10 = 0
        GROUP BY m.conversation_id
    """))

with engine.connect() as connection:
    # 통계를 새로 모은다. 실행 계획은 표 크기와 값 분포를 보고 정해지는데, 막 넣은 직후에는 통계가 비어 있다.
    connection.execution_options(isolation_level="AUTOCOMMIT").execute(text("ANALYZE"))
    rows = connection.scalar(text("SELECT count(*) FROM messages"))
    size = connection.scalar(text("SELECT pg_size_pretty(pg_total_relation_size('messages'))"))
    indexes = connection.execute(text(
        "SELECT indexname FROM pg_indexes WHERE tablename IN ('messages', 'discarded_replies') ORDER BY indexname"
    )).scalars().all()
    print(f"revision={args.revision}  대화 {args.conversations}개, messages {rows}행({size}), 인덱스 {indexes}\n")

    def sql(query) -> str:
        return str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))

    for name, build in (("messages", messages_query), ("discarded_replies", discarded_query)):
        ids = [random.randint(1, args.conversations) for _ in range(args.repeat)]
        # 첫 번은 계획을 보여 주고, 시간은 여러 대화를 돌아가며 잰 값의 중앙값을 쓴다(한 번만 재면 캐시에 따라 흔들린다).
        plan = connection.execute(text("EXPLAIN (ANALYZE, BUFFERS) " + sql(build(ids[0])))).scalars().all()
        times = []
        for conversation_id in ids:
            result = connection.execute(text("EXPLAIN (ANALYZE, FORMAT JSON) " + sql(build(conversation_id)))).scalar()
            times.append(result[0]["Execution Time"])
        print(f"[{name}] 실행 시간 중앙값 {statistics.median(times):.3f}ms (대화 {args.repeat}개, 최소 {min(times):.3f} 최대 {max(times):.3f})")
        print("\n".join("  " + line for line in plan), "\n")

engine.dispose()
