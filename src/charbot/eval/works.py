"""평가할 작품과 인물의 목록. 스크립트들이 여기서 파일 위치와 언어를 읽는다.

점순이를 끝까지 만든 뒤 홈즈를 "데이터만 추가해서" 붙이기로 했는데, 그 데이터가 모이는 곳이 여기다.
"""
import json
from dataclasses import dataclass
from pathlib import Path

from charbot.chat import prompts
from charbot.chat.persona import build_persona
from charbot.eval.questions import QuestionSet, load_question_set
from charbot.extraction.chunking import RETRIEVAL, RETRIEVAL_KO, load_paragraphs
from charbot.extraction.schemas import ExtractionResult

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Work:
    key: str        # 파일 이름에 쓰는 짧은 이름
    language: str   # 페르소나와 머리말의 언어
    chunking: dict  # 검색용 청크 설정

    @property
    def pack(self) -> prompts.PromptPack:
        return prompts.PACKS[self.language]

    @property
    def questions_path(self) -> Path:
        return ROOT / f"data/eval/{self.key}_questions.json"

    def result_path(self, name: str) -> Path:
        return ROOT / f"data/eval/results/{self.key}_{name}"

    def question_set(self) -> QuestionSet:
        return load_question_set(self.questions_path)

    def corpus(self) -> Path:
        return ROOT / "data/processed" / self.question_set().source

    def paragraphs(self) -> dict[str, list[str]]:
        return {p.stem: load_paragraphs(p)[1] for p in sorted(self.corpus().glob("[0-9]*.txt"))}

    def record(self) -> dict:
        works = json.loads((ROOT / "data/processed/characters.json").read_text(encoding="utf-8"))
        return works[self.question_set().source]

    def persona(self, shift_view: bool = False) -> str:
        """shift_view: 기록을 인물의 눈으로 옮긴 페르소나를 만든다. 표가 없는 작품이면 KeyError.

        서버와 CLI는 옮긴 페르소나를 쓰지만 여기 기본은 끈다. 이미 채점한 답은 옮기기 전 페르소나로 받은 것이라,
        기본을 바꾸면 지문이 달라져 채점한 답과 새로 받는 답이 같은 표에 섞인다.
        """
        qs, record = self.question_set(), self.record()
        view = prompts.VIEW_SHIFTS[(qs.source, qs.character)] if shift_view else None
        return build_persona(
            record["title"], ExtractionResult.model_validate(record), qs.character, qs.listener, self.pack, view
        )


WORKS = {
    "jeomsun": Work(key="jeomsun", language="ko", chunking=RETRIEVAL_KO),
    "holmes": Work(key="holmes", language="en", chunking=RETRIEVAL),
}
