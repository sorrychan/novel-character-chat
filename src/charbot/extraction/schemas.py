"""추출 결과의 모양을 정한다. LLM이 돌려준 JSON은 이 모델로 검증한 뒤에만 쓴다.

설계 원칙 두 가지.
1. 모든 서술에 근거(원문 구절 + 문단 번호)를 붙인다. 근거 구절이 원문에 실제로 있는지
   기계적으로 대조할 수 있어서, LLM이 지어낸 내용을 사람이 읽기 전에 걸러낼 수 있다.
2. 원문에 적힌 것(명시)과 행동에서 읽어 낸 것(추론)을 구분한다. 점순이는 속마음을 말하지 않는
   인물이라 "나를 좋아한다"는 원문 어디에도 없다. 구분해 두지 않으면 해석이 사실처럼 섞인다.
"""
from typing import Literal

from pydantic import BaseModel, Field


class Evidence(BaseModel):
    quote: str = Field(min_length=1, description="원문을 한 글자도 바꾸지 않고 옮긴 구절")
    para: int = Field(ge=0, description="그 구절이 있는 문단 번호(0부터)")


class Fact(BaseModel):
    """근거가 달린 서술 한 줄. 성격·말투·외형·세계관에 같은 모양을 쓴다."""

    text: str = Field(min_length=1)
    basis: Literal["명시", "추론"]
    evidence: list[Evidence] = Field(min_length=1)  # 근거 없는 서술은 받지 않는다


class Relationship(BaseModel):
    target: str = Field(min_length=1, description="상대 인물 이름")
    description: Fact


class Character(BaseModel):
    name: str = Field(min_length=1)
    aliases: list[str] = []  # 작품 안에서 불리는 다른 이름
    appearance: list[Fact] = []
    personality: list[Fact] = []
    speech_style: list[Fact] = []
    # 대사 원문. 말투를 설명으로만 전하면 흉내가 약해서, 챗봇 페르소나에 예시로 그대로 넣는다.
    speech_examples: list[Evidence] = []
    relationships: list[Relationship] = []


class Event(BaseModel):
    summary: str = Field(min_length=1)
    participants: list[str] = []
    evidence: list[Evidence] = Field(min_length=1)


class ExtractionResult(BaseModel):
    """청크 하나에서 뽑은 결과. 여러 청크의 결과를 합치는 것은 병합 단계의 일이다."""

    characters: list[Character] = []
    world: list[Fact] = []  # 시대, 장소, 사회적 배경
    events: list[Event] = []
