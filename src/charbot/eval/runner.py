"""평가 질문을 조건(모델 × 메모리 구성)마다 돌려 답을 모은다.

같은 조건의 같은 질문은 한 번만 생성한다. 채점이나 표를 다시 만든다고 답을 다시 만들면
비용이 또 들고, 무엇보다 채점한 답과 표에 쓰인 답이 달라진다.
"""
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, TypeAdapter

from charbot.chat import prompts
from charbot.chat.engine import ChatEngine, PassageSearch
from charbot.eval.questions import EvalQuestion
from charbot.providers import Provider


@dataclass
class MemoryConfig:
    """메모리 구성 하나. 검색기가 없으면 '페르소나만'이다.

    Pydantic 모델이 아니라 dataclass인 이유: 검색기는 검증할 데이터가 아니라 동작하는 객체다.
    """

    name: str
    retriever: PassageSearch | None = None
    header: str = prompts.RETRIEVED


class Answer(BaseModel):
    question_id: str
    question: str     # 질문 문장. 질문을 고쳐 쓰면 예전 답을 다시 쓰지 않게 한다.
    config: str
    model_size: str   # small / large
    model: str        # 실제 모델 ID
    persona_key: str  # 페르소나와 머리말의 지문. 문구를 고친 뒤의 답이 예전 답과 섞이지 않게 한다.
    reply: str
    passages: list[tuple[int, int]]  # 프롬프트에 들어간 원문 문단 구간
    input_tokens: int
    output_tokens: int
    elapsed_sec: float
    # 모델이 답하기 전에 생각한 분량. 0이면 생각하지 않고 답했다. 2026-12-08부터 남긴다(그 전의 답은 None).
    # 12/5에 같은 질문에서 검색을 끄자 모델이 생각하기 시작했고 틀린 답이 사라졌다. 구성 비교에서 이 비율을 같이 보려고 남긴다.
    thinking_tokens: int | None = None


_answers = TypeAdapter(list[Answer])


class AnswerStore:
    """답을 JSON 파일 하나에 모아 둔다. 사람이 읽고 저장소에 올릴 수 있게 하려고 SQLite가 아니라 JSON을 쓴다."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self.answers: list[Answer] = (
            _answers.validate_json(self._path.read_text(encoding="utf-8")) if self._path.exists() else []
        )

    def find(self, question: EvalQuestion, config: str, model_size: str, persona_key: str) -> Answer | None:
        wanted = (question.id, question.question, config, model_size, persona_key)
        for a in self.answers:
            if (a.question_id, a.question, a.config, a.model_size, a.persona_key) == wanted:
                return a
        return None

    def add(self, answer: Answer) -> None:
        # 답 하나를 받을 때마다 저장한다. 중간에 끊겨도 받은 답은 남는다.
        self.answers.append(answer)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        # exclude_none: 나중에 더한 칸(thinking_tokens)이 예전 답에 null로 붙어 파일 전체가 바뀌지 않게 한다.
        self._path.write_bytes(_answers.dump_json(self.answers, indent=2, exclude_none=True))


def persona_key(persona: str, config: MemoryConfig) -> str:
    return hashlib.sha1((persona + "\n" + config.header).encode("utf-8")).hexdigest()[:8]


def run_eval(
    *,
    questions: list[EvalQuestion],
    provider: Provider,
    models: dict[str, str],
    persona: str,
    configs: list[MemoryConfig],
    store: AnswerStore,
    limit: int | None = None,
    on_answer: Callable[[Answer, bool], None] = lambda answer, cached: None,
) -> list[Answer]:
    """조건마다 모든 질문을 묻는다. 질문 하나가 새 대화 하나다(앞 질문의 영향이 없게)."""
    results: list[Answer] = []
    made = 0
    for config in configs:
        key = persona_key(persona, config)
        for size, model in models.items():
            for question in questions:
                answer = store.find(question, config.name, size, key)
                cached = answer is not None
                if answer is None:
                    if limit is not None and made >= limit:
                        continue
                    engine = ChatEngine(
                        provider, model, persona, retriever=config.retriever, retrieved_header=config.header
                    )
                    response = engine.reply(question.question)
                    answer = Answer(
                        question_id=question.id,
                        question=question.question,
                        config=config.name,
                        model_size=size,
                        model=response.model,
                        persona_key=key,
                        reply=response.text,
                        passages=[(p.para_start, p.para_end) for p in engine.last_passages],
                        input_tokens=response.input_tokens,
                        output_tokens=response.output_tokens,
                        elapsed_sec=response.elapsed_sec,
                        thinking_tokens=response.thinking_tokens,
                    )
                    store.add(answer)
                    made += 1
                results.append(answer)
                on_answer(answer, cached)
    return results
