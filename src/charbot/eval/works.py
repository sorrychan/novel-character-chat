"""평가할 작품과 인물의 목록. 스크립트들이 여기서 파일 위치와 언어를 읽는다.

점순이를 끝까지 만든 뒤 홈즈를 "데이터만 추가해서" 붙이기로 했는데, 그 데이터가 모이는 곳이 여기다.
"""
import json
from dataclasses import dataclass
from pathlib import Path

from charbot.chat import prompts
from charbot.chat.persona import build_persona
from charbot.eval.questions import QuestionSet, load_question_set
from charbot.eval.runner import MemoryConfig, persona_key
from charbot.extraction.chunking import RETRIEVAL, RETRIEVAL_KO, load_paragraphs
from charbot.extraction.schemas import ExtractionResult

ROOT = Path(__file__).resolve().parents[3]

# 실험 이름 없이 돌리면 1차 모델 비교표의 조건이다. 이미 사람이 채점한 46개(점순이)와 42개(홈즈)가 이 조건이다.
DEFAULT_CONFIGS = ("rag",)
DEFAULT_MODELS = ("small", "large")
CONFIG_NAMES = ("persona", "fulltext", "rag")


def check_run(run: str | None, configs: list[str], models: list[str], view: bool) -> None:
    """실험 이름 없이 1차 모델 비교와 다른 조건을 채점하려 하면 멈춘다.

    2026-12-07: 채점표·열쇠·judge 결과의 파일 이름이 작품마다 하나로 고정돼 있었다. 그대로 다른 구성을 채점하면
    make_scoring_sheet.py가 사람 채점 46개를 잇는 scoring_key.json을 말없이 덮어쓰고, 같은 rag 구성으로
    옮긴 페르소나의 답을 judge하면 비교표가 "judge 채점 2개"로 멈췄다(둘 다 실제 결과 파일로 재현했다).
    그래서 다른 조건은 실험 이름을 붙인 파일에 따로 쓰게 하고, 이름을 빼먹으면 기존 파일에 쓰기 전에 멈춘다.
    """
    if run is None and (tuple(configs) != DEFAULT_CONFIGS or tuple(models) != DEFAULT_MODELS or view):
        raise SystemExit(
            "1차 모델 비교(rag, 두 모델, 옮기지 않은 페르소나)와 다른 조건이다. "
            "기존 채점 파일에 섞이지 않게 --run 이름을 붙인다(예: --run memory)."
        )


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

    def result_path(self, name: str, run: str | None = None) -> Path:
        """run: 실험 이름. 주면 <작품>_<실험>_<파일> 에 따로 쓴다. 답 파일은 실험 이름 없이 함께 쓴다.

        답 파일을 나누지 않는 이유: 답은 이미 (질문, 구성, 모델, 페르소나 지문)으로 구분돼 섞이지 않고,
        나누면 같은 조건의 답을 실험마다 다시 사게 된다.
        """
        return ROOT / f"data/eval/results/{self.key}_{run + '_' if run else ''}{name}"

    def question_set(self) -> QuestionSet:
        return load_question_set(self.questions_path)

    def corpus(self) -> Path:
        return ROOT / "data/processed" / self.question_set().source

    def paragraphs(self) -> dict[str, list[str]]:
        return {p.stem: load_paragraphs(p)[1] for p in sorted(self.corpus().glob("[0-9]*.txt"))}

    def record(self) -> dict:
        works = json.loads((ROOT / "data/processed/characters.json").read_text(encoding="utf-8"))
        return works[self.question_set().source]

    def persona(self, shift_view: bool = False, keep: frozenset[str] = frozenset()) -> str:
        """shift_view: 기록을 인물의 눈으로 옮긴 페르소나를 만든다. 표가 없는 작품이면 KeyError.

        서버와 CLI는 옮긴 페르소나를 쓰지만 여기 기본은 끈다. 이미 채점한 답은 옮기기 전 페르소나로 받은 것이라,
        기본을 바꾸면 지문이 달라져 채점한 답과 새로 받는 답이 같은 표에 섞인다.
        """
        qs, record = self.question_set(), self.record()
        view = prompts.VIEW_SHIFTS[(qs.source, qs.character)] if shift_view else None
        return build_persona(
            record["title"], ExtractionResult.model_validate(record), qs.character, qs.listener, self.pack, view, keep
        )

    def memory_header(self, config: str) -> str:
        """구성마다 원문 앞에 붙는 머리말. 페르소나 지문에 들어가므로 답을 받을 때와 똑같아야 한다."""
        return self.pack.full_text if config == "fulltext" else self.pack.retrieved

    def persona_key(self, config: str, shift_view: bool = False) -> str:
        """이 구성과 페르소나로 받은 답의 지문. 채점표와 judge가 답 파일에서 고를 답을 정한다."""
        return persona_key(self.persona(shift_view), MemoryConfig(name=config, header=self.memory_header(config)))


WORKS = {
    "jeomsun": Work(key="jeomsun", language="ko", chunking=RETRIEVAL_KO),
    "holmes": Work(key="holmes", language="en", chunking=RETRIEVAL),
}
