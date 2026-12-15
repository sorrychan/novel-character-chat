"""대화 기록을 PostgreSQL에 남긴다.

엔진은 대화를 메모리에만 들고 있어서 서버를 껐다 켜면 사라진다.
여기에 남겨 두면 대화를 이어 갈 수 있고, 답마다 든 토큰과 시간도 나중에 볼 수 있다.

2026-12-14: SQLite에서 PostgreSQL로 옮겼다. 메서드 이름, 인자, 돌려주는 값은 그대로 두고 안쪽만 바꿨다.
그래서 이 클래스를 쓰는 API 코드는 만드는 줄 하나만 바뀌었다. 테이블 정의는 models.py, 만드는 일은 Alembic이 맡는다.

검사에 걸려 버린 답 세어 보기(VS Code 쿼리 창이나 psql에서):
    SELECT checker, count(*) FROM discarded_replies GROUP BY checker;
    SELECT reason, content FROM discarded_replies;
"""
from sqlalchemy import Engine, Select, select
from sqlalchemy.orm import Session

from pydantic import BaseModel

from charbot.chat.engine import Discarded
from charbot.providers import LLMResponse, Message
from charbot.storage.models import ConversationRow, DiscardedReplyRow, MessageRow


class Conversation(BaseModel):
    id: int
    model: str  # "small" 또는 "large". 대화 도중에 모델이 바뀌지 않게 대화에 묶어 둔다.
    rag: bool


def messages_query(conversation_id: int) -> Select:
    """한 대화의 말을 말한 순서대로. 번호 순서가 곧 말한 순서다(한 대화의 턴은 차례로 들어온다).

    메서드 밖에 둔 이유(2026-12-14): 인덱스 전후를 잴 때(scripts/explain_messages.py) 서버가 실제로 보내는 쿼리와 똑같은 것을 재려고.
    """
    return (
        select(MessageRow.role, MessageRow.content)
        .where(MessageRow.conversation_id == conversation_id)
        .order_by(MessageRow.id)
    )


def discarded_query(conversation_id: int) -> Select:
    """한 대화에서 버린 답들을 버린 순서대로."""
    return (
        select(DiscardedReplyRow.content, DiscardedReplyRow.reason, DiscardedReplyRow.checker)
        .where(DiscardedReplyRow.conversation_id == conversation_id)
        .order_by(DiscardedReplyRow.id)
    )


class ChatStore:
    def __init__(self, engine: Engine) -> None:
        # 연결 대신 엔진(커넥션 풀)을 받는다. 메서드마다 풀에서 연결을 빌려 쓰고 돌려준다.
        # SQLite 때는 요청마다 연결을 새로 열었는데(스레드끼리 연결을 나눠 쓰면 안 돼서), 풀이 그 일을 대신한다.
        self._engine = engine

    def create_conversation(self, model: str, rag: bool) -> Conversation:
        # Session.begin(): 블록이 무사히 끝나면 커밋, 예외가 나면 되돌린다.
        with Session(self._engine) as session, session.begin():
            row = ConversationRow(model=model, rag=rag)
            session.add(row)
            session.flush()  # INSERT를 지금 보내서 DB가 매긴 번호를 받는다(SQL의 RETURNING id)
            return Conversation(id=row.id, model=row.model, rag=row.rag)

    def get_conversation(self, conversation_id: int) -> Conversation | None:
        with Session(self._engine) as session:
            row = session.get(ConversationRow, conversation_id)
            return Conversation(id=row.id, model=row.model, rag=row.rag) if row else None

    def add_turn(
        self, conversation_id: int, user_text: str, response: LLMResponse, discarded: list[Discarded] | None = None,
    ) -> None:
        """사용자 말, 캐릭터 답, 그 답을 내기 전에 버린 답을 한 번에 넣는다.

        한 트랜잭션으로 묶어서 셋 중 일부만 남는 일이 없게 한다(답은 있는데 버린 기록이 빠지면 버린 횟수를 적게 센다).
        """
        with Session(self._engine) as session, session.begin():
            session.add(MessageRow(conversation_id=conversation_id, role="user", content=user_text))
            reply = MessageRow(
                conversation_id=conversation_id, role="assistant", content=response.text,
                input_tokens=response.input_tokens, output_tokens=response.output_tokens, elapsed_sec=response.elapsed_sec,
            )
            session.add(reply)
            session.flush()  # 버린 답이 가리킬 답의 번호가 필요하다
            session.add_all(
                DiscardedReplyRow(
                    conversation_id=conversation_id, message_id=reply.id, content=d.response.text, reason=d.reason,
                    checker=d.checker, input_tokens=d.response.input_tokens, output_tokens=d.response.output_tokens,
                    elapsed_sec=d.response.elapsed_sec,
                )
                for d in discarded or []
            )

    def discarded(self, conversation_id: int) -> list[tuple[str, str, str]]:
        """이 대화에서 버린 답들: (버린 글, 걸린 이유, 검사)."""
        with Session(self._engine) as session:
            return [tuple(row) for row in session.execute(discarded_query(conversation_id))]

    def messages(self, conversation_id: int) -> list[Message]:
        with Session(self._engine) as session:
            return [Message(role=role, content=content) for role, content in session.execute(messages_query(conversation_id))]
