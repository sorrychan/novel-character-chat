"""추출 결과의 근거 구절이 원문에 실제로 있는지 대조한다.

Pydantic은 모양(필드, 타입)만 본다. 내용이 원문에 있는지는 여기서 따로 확인한다.
"""
import unicodedata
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


def locate_quote(quote: str, paragraph: str) -> str | None:
    """구절이 문단에 표기만 다르게 들어 있으면, 문단에 적힌 글자 그대로를 잘라 돌려준다. 없으면 None.

    「마인」에서 원문 대조에 실패한 근거 20개 중 19개가 내용이 아니라 표기 차이였다(2026-12-10).
    - 원문의 한자 일부가 호환용 구역 코드(U+F900~)인데 모델은 보통 한자 코드로 옮겼다. 눈으로는 같은 글자다.
    - 원문은 낱말 중간이 띄어진 곳이 많은데("오 첨 지였지요") 모델이 붙여서 옮겼다.
    대조 검사(check_evidence)를 느슨하게 바꾸면 모델이 고친 글이 기록에 남는다. 그래서 검사는 그대로 두고,
    한자 코드와 공백을 무시하고 자리만 찾은 뒤 원문 글자를 가져온다. 기록에 남는 인용은 전부 원문 그대로가 된다.
    """
    if quote in paragraph:
        return quote
    # 문단을 한 글자씩 정규화하면서, 정규화된 글자가 원문의 몇 번째 글자에서 왔는지 적어 둔다.
    folded: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(paragraph):
        if char.isspace():
            continue
        for piece in unicodedata.normalize("NFKC", char):
            folded.append(piece)
            origin.append(index)
    target = "".join(unicodedata.normalize("NFKC", quote).split())
    start = "".join(folded).find(target) if target else -1
    if start == -1:
        return None
    return paragraph[origin[start] : origin[start + len(target) - 1] + 1]
