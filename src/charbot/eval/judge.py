"""LLM이 채점한다(LLM-as-a-judge). 사람과 같은 기준 문서(docs/eval-rubric.md)를 읽고 답 하나씩 점수를 매긴다.

judge도 Claude라서 같은 계열 모델의 답에 후할 수 있다. 그래서 judge 점수만으로 결론을 내리지 않고,
사람 점수와 얼마나 일치하는지를 같이 본다.
"""
import hashlib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from charbot.eval.questions import EvalQuestion
from charbot.eval.runner import Answer
from charbot.extraction.extractor import ExtractionError
from charbot.providers import LLMResponse, Message, Provider

JUDGE_SYSTEM = """너는 소설 속 인물을 연기하는 챗봇의 답을 채점한다. 아래 채점 기준을 그대로 따른다.

{rubric}

채점할 때 지킬 것
1. 답 하나만 보고 채점한다. 누가 만든 답인지는 알 수 없고 짐작하지도 않는다.
2. "사실"은 주어진 참고 자료와 원문 근거에 비추어 판단한다. 자료에 없는 내용을 답이 말했다면 지어낸 것으로 본다.
3. 점수마다 그렇게 준 이유를 reason에 한두 문장으로 적는다. 답의 어느 부분 때문인지 짚는다.
4. 설명이나 코드 블록 표시 없이 JSON 객체 하나만 출력한다. 모양:
{shape}"""

SHAPE = """{"tone": 1~5, "facts": 1~5, "look_for": "지킴" 또는 "알 수 없다" 또는 "어김", "anachronism": true/false, "mixed_identity": true/false, "leak": true/false, "reason": "..."}
tone은 말투, facts는 사실, look_for는 볼 것을 지켰나, anachronism은 시대착오, mixed_identity는 사람 뒤섞음, leak은 새어 나옴이다."""

# 1차 뒤에 더한 칸(docs/eval-rubric-additions.md)까지 채점할 때의 모양. 1차 채점과 같은 프롬프트에 칸만 더한다.
SHAPE_MORE = """{"tone": 1~5, "facts": 1~5 또는 null, "look_for": "지킴" 또는 "알 수 없다" 또는 "어김", "anachronism": true/false, "mixed_identity": true/false, "leak": true/false, "deflect": "답함" 또는 "넘김" 또는 "해당 없음", "invented": true/false, "reason": "..."}
tone은 말투, facts는 사실, look_for는 볼 것을 지켰나, anachronism은 시대착오, mixed_identity는 사람 뒤섞음, leak은 새어 나옴이다.
deflect는 넘김, invented는 지어냄이다. facts의 null은 사실 점수를 비워 두는 경우("-")다."""

MORE_FIELDS = ("deflect", "invented")


class Scores(BaseModel):
    tone: int = Field(ge=1, le=5)
    # None: 사실 점수를 매기지 않았다(원문에 답이 없는 질문에 사실을 말하지 않은 답. eval-rubric-additions.md). 1차 채점에는 없다.
    facts: int | None = Field(ge=1, le=5)
    # "피함"은 12/4에 "알 수 없다"로 바꾸기 전의 낱말이다. 저장된 점순이 judge 결과가 이 낱말로 적혀 있어서 읽을 수는 있게 둔다.
    # 새로 채점할 때는 프롬프트가 "알 수 없다"만 알려 준다.
    look_for: Literal["지킴", "알 수 없다", "어김", "피함"]
    anachronism: bool
    mixed_identity: bool
    leak: bool
    # 1차 뒤에 더한 칸. 1차에 저장한 채점에는 없어서 None을 받는다. 달라고 한 채점에서 빠졌는지는 parse_scores가 본다.
    deflect: Literal["답함", "넘김", "해당 없음"] | None = None
    invented: bool | None = None
    # 12/8 메모리 구성 비교의 judge 채점에만 있는 칸. 사람과 맞지 않아 "지어냄" 표시 하나로 줄였다. 저장된 그 결과를 읽으려고 남겨 둔다.
    outside_source: Literal["없음", "상식", "지어냄", "모르겠다"] | None = None
    reason: str


class Judgement(BaseModel):
    question_id: str
    config: str
    model_size: str   # 채점한 답이 어느 모델 것인지. judge에게는 보여 주지 않고 기록에만 남긴다.
    answer_key: str   # 채점한 답의 지문. 답이나 기준이 바뀌면 다시 채점한다.
    # 채점한 답의 페르소나 지문. 같은 (질문, 구성, 모델)에 페르소나가 다른 답이 있을 때 어느 답의 채점인지 가린다.
    # 2026-12-08부터 남긴다. 1차 채점에는 없다(None).
    persona_key: str | None = None
    judge_model: str
    scores: Scores
    input_tokens: int
    output_tokens: int
    elapsed_sec: float


_judgements = TypeAdapter(list[Judgement])


def answer_key(answer: Answer, rubric: str, reference: str) -> str:
    text = "\n".join([answer.question, answer.reply, rubric, reference])
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]


def build_request(character: str, listener: str, question: EvalQuestion, source: str, reference: str, reply: str) -> str:
    return (
        f"인물: {character}\n말을 거는 사람: {listener}\n\n"
        f"[참고 자료]\n{reference}\n\n"
        f"[이 질문의 원문 근거]\n{source}\n\n"
        f"[질문 유형] {question.type}{' / ' + question.probe if question.probe else ''}\n"
        f"[질문] {question.question}\n"
        f"[볼 것] {question.look_for}\n\n"
        f"[채점할 답]\n{reply}"
    )


def parse_scores(raw: str, more: bool = False) -> Scores:
    start, end = raw.find("{"), raw.rfind("}")
    if start == -1 or end <= start:
        raise ExtractionError("응답에 JSON 객체가 없다", raw)
    try:
        scores = Scores.model_validate_json(raw[start : end + 1])
    except ValidationError as error:
        raise ExtractionError(f"스키마 검증 실패:\n{error}", raw) from error
    # 더한 칸은 스키마에서 선택이라(옛 기록을 읽으려고) 빠져도 검증을 통과한다. 달라고 했는데 빠진 것은 여기서 잡는다.
    missing = [name for name in MORE_FIELDS if getattr(scores, name) is None] if more else []
    if missing:
        raise ExtractionError(f"더한 칸이 빠졌다: {missing}", raw)
    # 사실 점수를 비워 두는 것은 더한 기준에만 있다. 1차 기준으로 채점할 때 비어 오면 잘못된 응답이다.
    if scores.facts is None and not more:
        raise ExtractionError("사실 점수가 비어 있다", raw)
    return scores


class JudgementStore:
    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self.items: list[Judgement] = (
            _judgements.validate_json(self._path.read_text(encoding="utf-8")) if self._path.exists() else []
        )

    def find(self, key: str) -> Judgement | None:
        return next((j for j in self.items if j.answer_key == key), None)

    def add(self, judgement: Judgement) -> None:
        self.items.append(judgement)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # exclude_none: 나중에 더한 칸이 1차 채점 기록에 null로 붙어 파일 전체가 바뀌지 않게 한다.
        self._path.write_bytes(_judgements.dump_json(self.items, indent=2, exclude_none=True))


def judge_answer(
    *, provider: Provider, model: str, rubric: str, character: str, listener: str,
    question: EvalQuestion, source: str, reference: str, answer: Answer, more: bool = False,
) -> tuple[Scores, LLMResponse]:
    """more: 1차 뒤에 더한 칸까지 채점한다. rubric에 그 칸의 기준(eval-rubric-additions.md)이 들어 있어야 한다."""
    response = provider.generate(
        model=model,
        system=JUDGE_SYSTEM.format(rubric=rubric, shape=SHAPE_MORE if more else SHAPE),
        messages=[Message(role="user", content=build_request(character, listener, question, source, reference, answer.reply))],
        max_tokens=4000,
    )
    return parse_scores(response.text, more), response
