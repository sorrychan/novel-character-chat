"""대화 기록을 SQLite에 남긴다.

엔진은 대화를 메모리에만 들고 있어서 서버를 껐다 켜면 사라진다.
여기에 남겨 두면 대화를 이어 갈 수 있고, 답마다 든 토큰과 시간도 나중에 볼 수 있다.

검사에 걸려 버린 답은 discarded_replies에 따로 남긴다(2026-12-07부터). 세어 보려면:
    sqlite3 data/processed/charbot.sqlite "SELECT checker, count(*) FROM discarded_replies GROUP BY checker"
    sqlite3 data/processed/charbot.sqlite "SELECT reason, content FROM discarded_replies"
"""
import sqlite3
from contextlib import closing
from pathlib import Path

from pydantic import BaseModel

from charbot.chat.engine import Discarded
from charbot.providers import LLMResponse, Message

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    model TEXT NOT NULL,
    rag INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    elapsed_sec REAL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
-- 버린 답. message_id는 그 턴에 결국 내보낸 답(대체 문구일 수도 있다)이다. 그 앞의 사용자 말은 message_id - 1이다.
-- 버린 글은 새어 나온 글 그대로라 화면으로는 보내지 않는다. 이 파일은 git에 올리지 않는다.
CREATE TABLE IF NOT EXISTS discarded_replies (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    message_id INTEGER NOT NULL REFERENCES messages(id),
    content TEXT NOT NULL,
    reason TEXT NOT NULL,
    checker TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    elapsed_sec REAL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


class Conversation(BaseModel):
    id: int
    model: str  # "small" 또는 "large". 대화 도중에 모델이 바뀌지 않게 대화에 묶어 둔다.
    rag: bool


class ChatStore:
    def __init__(self, path: str | Path) -> None:
        self._path = str(path)
        with self._connect() as db:
            db.executescript(SCHEMA)

    def _connect(self) -> closing[sqlite3.Connection]:
        # 요청마다 연결을 새로 연다. FastAPI는 요청을 여러 스레드에서 처리하는데,
        # sqlite3 연결 하나를 스레드끼리 나눠 쓰면 안 되기 때문이다.
        return closing(sqlite3.connect(self._path))

    def create_conversation(self, model: str, rag: bool) -> Conversation:
        with self._connect() as db, db:
            cursor = db.execute("INSERT INTO conversations (model, rag) VALUES (?, ?)", (model, int(rag)))
            return Conversation(id=cursor.lastrowid, model=model, rag=rag)

    def get_conversation(self, conversation_id: int) -> Conversation | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT id, model, rag FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
        return Conversation(id=row[0], model=row[1], rag=bool(row[2])) if row else None

    def add_turn(
        self, conversation_id: int, user_text: str, response: LLMResponse, discarded: list[Discarded] | None = None,
    ) -> None:
        """사용자 말, 캐릭터 답, 그 답을 내기 전에 버린 답을 한 번에 넣는다.

        한 트랜잭션으로 묶어서 셋 중 일부만 남는 일이 없게 한다(답은 있는데 버린 기록이 빠지면 버린 횟수를 적게 센다).
        """
        with self._connect() as db, db:
            db.execute(
                "INSERT INTO messages (conversation_id, role, content) VALUES (?, 'user', ?)",
                (conversation_id, user_text),
            )
            cursor = db.execute(
                "INSERT INTO messages (conversation_id, role, content, input_tokens, output_tokens, elapsed_sec)"
                " VALUES (?, 'assistant', ?, ?, ?, ?)",
                (conversation_id, response.text, response.input_tokens, response.output_tokens, response.elapsed_sec),
            )
            db.executemany(
                "INSERT INTO discarded_replies"
                " (conversation_id, message_id, content, reason, checker, input_tokens, output_tokens, elapsed_sec)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (conversation_id, cursor.lastrowid, d.response.text, d.reason, d.checker,
                     d.response.input_tokens, d.response.output_tokens, d.response.elapsed_sec)
                    for d in discarded or []
                ],
            )

    def discarded(self, conversation_id: int) -> list[tuple[str, str, str]]:
        """이 대화에서 버린 답들: (버린 글, 걸린 이유, 검사)."""
        with self._connect() as db:
            return db.execute(
                "SELECT content, reason, checker FROM discarded_replies WHERE conversation_id = ? ORDER BY id",
                (conversation_id,),
            ).fetchall()

    def messages(self, conversation_id: int) -> list[Message]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY id", (conversation_id,)
            ).fetchall()
        return [Message(role=role, content=content) for role, content in rows]
