"""ChatStore를 PostgreSQL에서 직접 확인한다. API를 거치는 확인은 test_api.py에 있다.

SQLite 때는 외래 키 검사가 꺼져 있었다(연결마다 켜야 하는데 켜지 않았다). PostgreSQL은 늘 검사한다.
"""
import pytest
from sqlalchemy.exc import IntegrityError

from charbot.chat.engine import Discarded
from charbot.providers import LLMResponse
from charbot.storage.chat_store import ChatStore


def reply(text: str) -> LLMResponse:
    return LLMResponse(text=text, model="fake-small", input_tokens=10, output_tokens=5, elapsed_sec=0.5)


def test_a_turn_is_saved_whole_or_not_at_all(db_engine) -> None:
    """버린 답 하나가 규칙에 어긋나면 사용자 말과 답도 남지 않는다. 셋을 한 트랜잭션으로 묶어서다."""
    store = ChatStore(db_engine)
    cid = store.create_conversation("small", rag=False).id
    bad = Discarded(response=reply("Wait—"), reason="로마자", checker="human")  # checker는 code나 llm만 된다

    with pytest.raises(IntegrityError, match="ck_discarded_replies_checker"):
        store.add_turn(cid, "얘", reply("왜 불러?"), [bad])

    assert store.messages(cid) == [] and store.discarded(cid) == []


def test_a_turn_for_a_conversation_that_does_not_exist_is_refused(db_engine) -> None:
    store = ChatStore(db_engine)

    with pytest.raises(IntegrityError, match="fk_messages_conversation_id"):
        store.add_turn(999, "얘", reply("왜 불러?"))
