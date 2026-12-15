"""한 대화의 말을 빨리 꺼내도록 messages.conversation_id에 인덱스를 건다

autogenerate가 만든 것을 읽고 확인했다. 왜 한 열인지, 걸기 전후 숫자는 models.py의 MessageRow와 docs/experiments.md.

CONCURRENTLY를 쓰지 않았다. 그냥 CREATE INDEX는 다 만들 때까지 이 표에 쓰기를 막는다.
지금 표는 수백 줄이라 순식간이지만, 서비스 중인 큰 표라면 CREATE INDEX CONCURRENTLY로 쓰기를 막지 않고 만든다.
그건 트랜잭션 안에서 돌 수 없어서 마이그레이션을 트랜잭션 밖에서 돌리게 따로 손봐야 한다.

Revision ID: 7c139033418e
Revises: 65a632f01f59
Create Date: 2026-12-14

"""
from typing import Sequence, Union

from alembic import op


revision: str = '7c139033418e'
down_revision: Union[str, Sequence[str], None] = '65a632f01f59'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(op.f('ix_messages_conversation_id'), 'messages', ['conversation_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_messages_conversation_id'), table_name='messages')
