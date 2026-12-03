"""청크마다 따로 뽑은 추출 결과를 작품 하나의 기록으로 합친다.

홈즈는 76개 청크에서 성격 서술만 279개가 나왔고 대부분 겹친다. 그대로는 페르소나에 넣을 수 없다.
LLM에게 겹치는 서술을 묶어 줄이게 하되, 근거 구절은 LLM이 다시 쓰지 않는다.
LLM은 "어느 서술들을 묶었는지" 번호만 적고, 근거는 코드가 그 번호를 따라가 원래 구절을 그대로 붙인다.
"""
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from charbot.extraction.extractor import ExtractionError
from charbot.extraction.prompts import CONSOLIDATE_SYSTEM, SELECT_SYSTEM
from charbot.extraction.schemas import Evidence
from charbot.providers import LLMResponse, Message, Provider

Basis = Literal["사실", "화자의 판단", "추론"]


class SourcedEvidence(Evidence):
    """문단 번호는 편마다 0부터 다시 시작하므로, 합친 기록에서는 어느 편인지도 같이 적는다."""

    source: str


class Item(BaseModel):
    """묶기 전의 서술 하나. 청크에서 뽑힌 그대로다."""

    text: str
    basis: Basis
    evidence: list[SourcedEvidence]


class Consolidated(BaseModel):
    text: str = Field(min_length=1)
    basis: Basis
    support: list[int] = Field(min_length=1)


class ConsolidateOutput(BaseModel):
    items: list[Consolidated]


class SelectOutput(BaseModel):
    ids: list[int]


def _parse(model: type[BaseModel], raw: str) -> BaseModel:
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        raise ExtractionError("응답에 JSON 객체가 없다", raw)
    try:
        return model.model_validate_json(raw[start : end + 1])
    except ValidationError as error:
        raise ExtractionError(f"스키마 검증 실패:\n{error}", raw) from error


def request_consolidation(
    provider: Provider, model: str, label: str, items: list[Item], max_items: int, language: str, guidance: str = ""
) -> LLMResponse:
    listing = "\n".join(f"[{i}] ({item.basis}) {item.text}" for i, item in enumerate(items))
    return provider.generate(
        model=model,
        system=CONSOLIDATE_SYSTEM.format(language=language, max_items=max_items),
        messages=[Message(role="user", content=f"대상: {label}\n{guidance}\n\n서술 목록:\n{listing}")],
        max_tokens=16000,
    )


def build_facts(raw: str, items: list[Item], evidence_per_fact: int = 3) -> tuple[list[dict], list[str]]:
    """LLM의 응답을 근거가 붙은 서술로 바꾼다. (서술 목록, 눈여겨볼 점 목록)을 돌려준다.

    근거는 묶인 서술들의 원래 근거에서 가져온다. 되도록 서로 다른 편의 것을 고른다.
    """
    output = _parse(ConsolidateOutput, raw)
    facts: list[dict] = []
    notes: list[str] = []
    for c in output.items:
        support = [i for i in c.support if 0 <= i < len(items)]
        if len(support) != len(c.support):
            notes.append(f"없는 번호를 근거로 댔다: {c.text[:40]} {c.support}")
        if not support:
            continue  # 근거를 하나도 따라갈 수 없는 서술은 버린다
        if any(items[i].basis != c.basis for i in support):
            notes.append(f"basis가 다른 서술을 묶었다: {c.text[:40]}")
        evidence: list[SourcedEvidence] = []
        for i in support:  # 묶인 서술마다 첫 근거를 하나씩, 편이 겹치지 않는 것부터
            candidates = [e for e in items[i].evidence if e.source not in {x.source for x in evidence}]
            evidence += (candidates or items[i].evidence)[:1]
        facts.append(
            {
                "text": c.text,
                "basis": c.basis,
                "evidence": [e.model_dump() for e in evidence[:evidence_per_fact]],
                "support_count": len(support),
            }
        )
    return facts, notes


def request_selection(
    provider: Provider, model: str, label: str, quotes: list[SourcedEvidence], max_items: int
) -> LLMResponse:
    listing = "\n".join(f"[{i}] ({q.source}) {q.quote}" for i, q in enumerate(quotes))
    return provider.generate(
        model=model,
        system=SELECT_SYSTEM.format(max_items=max_items),
        messages=[Message(role="user", content=f"인물: {label}\n\n대사 목록:\n{listing}")],
        max_tokens=16000,
    )


def pick_quotes(raw: str, quotes: list[SourcedEvidence]) -> list[dict]:
    ids = _parse(SelectOutput, raw).ids
    return [quotes[i].model_dump() for i in dict.fromkeys(ids) if 0 <= i < len(quotes)]
