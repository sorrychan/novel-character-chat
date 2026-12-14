"""예전 SQLite 대화 기록(charbot.sqlite)을 PostgreSQL로 옮긴다. 한 번 쓰고 마는 일이다(2026-12-14).

- 번호(id)를 그대로 옮긴다. 버린 답은 메시지 번호를, 메시지는 대화 번호를 가리키고 있어서, 번호가 바뀌면 가리키는 곳이 어긋난다.
- 번호를 직접 넣으면 DB의 번호표 기계(시퀀스)는 그것을 모른다. 그대로 두면 다음 대화가 1번을 받으려다 겹쳐서 실패한다.
  그래서 옮긴 뒤에 시퀀스를 가장 큰 번호로 맞춘다.
- 이미 대화가 있는 DB에는 옮기지 않는다. 번호가 겹치거나 두 번 들어가는 일을 막으려고.
- 원본 SQLite 파일은 건드리지 않는다. 읽기 전용으로 연다.
"""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import Engine, func, insert, select, text

from charbot.storage.models import ConversationRow, DiscardedReplyRow, MessageRow

# 부모부터 넣는다. 자식이 가리킬 행이 먼저 있어야 외래 키가 통과한다.
TABLES = [ConversationRow, MessageRow, DiscardedReplyRow]


def _utc(value: str) -> datetime:
    # SQLite의 datetime('now')는 시간대 표시 없는 UTC 글자다("2026-12-03 06:06:30"). UTC라고 붙여서 넣는다.
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def _read(path: Path, table: str) -> list[dict]:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        rows = [dict(row) for row in db.execute(f"SELECT * FROM {table} ORDER BY id")]
    for row in rows:
        row["created_at"] = _utc(row["created_at"])
        if "rag" in row:
            row["rag"] = bool(row["rag"])  # SQLite에는 참거짓 타입이 없어 0/1로 들어 있다
    return rows


def import_sqlite(path: Path, engine: Engine) -> dict[str, int]:
    """옮긴 행 수를 테이블별로 돌려준다. 하나라도 실패하면 아무것도 남지 않는다(한 트랜잭션)."""
    with engine.begin() as connection:
        if connection.scalar(select(func.count()).select_from(ConversationRow)):
            raise RuntimeError("대상 DB에 이미 대화가 있다. 옮기지 않는다.")
        counts = {}
        for model in TABLES:
            table = model.__tablename__
            rows = _read(path, table)
            if rows:
                connection.execute(insert(model), rows)
            # 시퀀스를 가장 큰 번호로 맞춘다. 다음 INSERT는 그다음 번호를 받는다. 빈 테이블이면 아무것도 하지 않는다.
            connection.execute(
                text(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), max(id)) FROM {table} HAVING max(id) IS NOT NULL")
            )
            counts[table] = connection.scalar(select(func.count()).select_from(model))
    return counts
