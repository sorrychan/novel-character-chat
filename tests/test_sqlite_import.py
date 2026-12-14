"""예전 SQLite 기록을 옮기는 일의 확인. SQLite 쪽은 예전 chat_store.py의 테이블 정의 그대로 만든다."""
import sqlite3

import pytest

from charbot.providers import LLMResponse
from charbot.storage.chat_store import ChatStore
from charbot.storage.sqlite_import import import_sqlite

OLD_SCHEMA = """
CREATE TABLE conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, model TEXT NOT NULL, rag INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    role TEXT NOT NULL, content TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER, elapsed_sec REAL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')));
CREATE TABLE discarded_replies (id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    message_id INTEGER NOT NULL REFERENCES messages(id), content TEXT NOT NULL, reason TEXT NOT NULL, checker TEXT NOT NULL,
    input_tokens INTEGER, output_tokens INTEGER, elapsed_sec REAL, created_at TEXT NOT NULL DEFAULT (datetime('now')));
-- 지운 대화가 있어서 번호가 3, 7처럼 띄엄띄엄인 경우
INSERT INTO conversations (id, model, rag) VALUES (3, 'small', 1), (7, 'large', 0);
INSERT INTO messages (id, conversation_id, role, content) VALUES (10, 7, 'user', '얘');
INSERT INTO messages (id, conversation_id, role, content, input_tokens, output_tokens, elapsed_sec)
    VALUES (11, 7, 'assistant', '왜 불러?', 100, 20, 0.95);
INSERT INTO discarded_replies (conversation_id, message_id, content, reason, checker) VALUES (7, 11, '점순네', '남의 집', 'code');
"""


@pytest.fixture
def old_file(tmp_path):
    path = tmp_path / "charbot.sqlite"
    with sqlite3.connect(path) as db:
        db.executescript(OLD_SCHEMA)
    return path


def test_numbers_are_kept_so_links_still_point_to_the_same_rows(old_file, db_engine) -> None:
    counts = import_sqlite(old_file, db_engine)

    store = ChatStore(db_engine)
    assert counts == {"conversations": 2, "messages": 2, "discarded_replies": 1}
    assert store.get_conversation(3).rag is True and store.get_conversation(7).model == "large"
    assert [m.content for m in store.messages(7)] == ["얘", "왜 불러?"]
    assert store.discarded(7) == [("점순네", "남의 집", "code")]


def test_new_rows_after_import_get_the_next_numbers(old_file, db_engine) -> None:
    import_sqlite(old_file, db_engine)
    store = ChatStore(db_engine)

    new = store.create_conversation("small", rag=False)
    store.add_turn(new.id, "또", LLMResponse(text="응", model="m", input_tokens=1, output_tokens=1, elapsed_sec=0.1))

    assert new.id == 8  # 시퀀스를 맞추지 않으면 1번을 받는다(겹치지 않아 지나가지만, 3번이나 7번 차례가 오면 실패한다)


def test_it_refuses_a_database_that_already_has_conversations(old_file, db_engine) -> None:
    ChatStore(db_engine).create_conversation("small", rag=False)

    with pytest.raises(RuntimeError, match="이미 대화가 있다"):
        import_sqlite(old_file, db_engine)
