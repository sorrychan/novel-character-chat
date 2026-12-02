"""추출 결과의 근거 구절이 원문에 실제로 있는지 대조한다.

Pydantic은 모양(필드, 타입)만 본다. 내용이 원문에 있는지는 여기서 따로 확인한다.
"""
from collections.abc import Iterator
from typing import Literal

from pydantic import BaseModel

from charbot.extraction.schemas import Evidence, ExtractionResult


class EvidenceProblem(BaseModel):
    where: str  # 어느 항목의 근거인지 (예: "점순이/성격: 호의를…")
    quote: str
    para: int
    kind: Literal["원문에 없음", "문단 번호가 다름"]
    found_in: list[int] = []  # 실제로 그 구절이 있는 문단 번호


def iter_evidence(result: ExtractionResult) -> Iterator[tuple[str, Evidence]]:
    """결과 안의 모든 근거를 (어디에 달린 근거인지, 근거) 쌍으로 하나씩 꺼낸다."""
    for c in result.characters:
        groups = [("외형", c.appearance), ("성격", c.personality), ("말투", c.speech_style)]
        for label, facts in groups:
            for fact in facts:
                for ev in fact.evidence:
                    yield f"{c.name}/{label}: {fact.text}", ev
        for ev in c.speech_examples:
            yield f"{c.name}/대사", ev
        for rel in c.relationships:
            for ev in rel.description.evidence:
                yield f"{c.name}/관계({rel.target}): {rel.description.text}", ev
    for fact in result.world:
        for ev in fact.evidence:
            yield f"세계관: {fact.text}", ev
    for event in result.events:
        for ev in event.evidence:
            yield f"사건: {event.summary}", ev


def check_evidence(result: ExtractionResult, paragraphs: list[str]) -> list[EvidenceProblem]:
    """근거마다 구절이 적힌 문단에 글자 그대로 있는지 본다. 문제가 있는 것만 돌려준다."""
    problems: list[EvidenceProblem] = []
    for where, ev in iter_evidence(result):
        if ev.para < len(paragraphs) and ev.quote in paragraphs[ev.para]:
            continue
        found_in = [i for i, p in enumerate(paragraphs) if ev.quote in p]
        kind = "문단 번호가 다름" if found_in else "원문에 없음"
        problems.append(
            EvidenceProblem(where=where, quote=ev.quote, para=ev.para, kind=kind, found_in=found_in)
        )
    return problems
