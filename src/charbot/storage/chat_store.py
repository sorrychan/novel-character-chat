"""대화 기록을 SQLite에 남긴다.

엔진은 대화를 메모리에만 들고 있어서 서버를 껐다 켜면 사라진다.
여기에 남겨 두면 대화를 이어 갈 수 있고, 답마다 든 토큰과 시간도 나중에 볼 수 있다.
"""
import sqlite3
from contextlib import closing
from pathlib import Path

from pydantic import BaseModel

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

    def add_turn(self, conversation_id: int, user_text: str, response: LLMResponse) -> None:
        """사용자 말과 캐릭터 답을 한 번에 넣는다. 둘 중 하나만 남는 일이 없게 한 트랜잭션으로 묶는다."""
        with self._connect() as db, db:
            db.execute(
                "INSERT INTO messages (conversation_id, role, content) VALUES (?, 'user', ?)",
                (conversation_id, user_text),
            )
            db.execute(
                "INSERT INTO messages (conversation_id, role, content, input_tokens, output_tokens, elapsed_sec)"
                " VALUES (?, 'assistant', ?, ?, ?, ?)",
                (conversation_id, response.text, response.input_tokens, response.output_tokens, response.elapsed_sec),
            )

    def messages(self, conversation_id: int) -> list[Message]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT role, content FROM messages WHERE conversation_id = ? ORDER BY id", (conversation_id,)
            ).fetchall()
        return [Message(role=role, content=content) for role, content in rows]
