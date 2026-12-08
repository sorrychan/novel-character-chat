"""평가 질문 세트를 읽는다."""
from pathlib import Path

from pydantic import BaseModel


class EvalQuestion(BaseModel):
    id: str
    type: str            # 설정 일관성 / 말투 유지 / 지어내기 / 관계 이해 / 규칙 확인
    probe: str = ""      # 특별히 보려는 것이 있을 때만: 시대착오, 아는 척, 없던 자리 …
    question: str
    look_for: str        # 채점할 때 볼 것
    source_paras: list[int] = []  # 답의 근거가 되는 원문 문단. 비어 있으면 원문에 답이 없다.
    # 작품이 여러 파일로 나뉘어 있을 때(홈즈 12편)는 [파일 이름, 문단 번호]로 적는다.
    source_refs: list[tuple[str, int]] = []
    # 아래 둘은 "넘김"으로 채점된 답을 가를 때 쓴다(docs/eval-rubric-additions.md "나중에 가르는 것"). 채점하는 사람에게는 보이지 않는다.
    in_record: bool = False    # 답할 재료가 인물 기록(페르소나)에 들어 있다. 원문 대목이 안 붙어도 답할 수 있다.
    may_deflect: bool = False  # 원문에 근거는 있지만 넘기는 것이 볼 것인 질문(속마음을 털어놓지 않는지 등)

    def source_text(self, paragraphs: dict[str, list[str]]) -> str:
        """근거 문단을 채점하는 사람이나 judge가 읽을 글로 돌려준다. paragraphs: 파일 이름 → 문단 목록."""
        only_file = next(iter(paragraphs))
        refs = [(only_file, p) for p in self.source_paras] + list(self.source_refs)
        label = (lambda f, p: f"[{p}]") if len(paragraphs) == 1 else (lambda f, p: f"[{f} {p}]")
        return "\n".join(f"{label(f, p)} {paragraphs[f][p]}" for f, p in refs) or "(원문에 답이 없다)"  # eval/sheet.py의 NO_SOURCE와 같은 글자여야 한다


class QuestionSet(BaseModel):
    character: str
    source: str
    listener: str
    note: str = ""
    questions: list[EvalQuestion]
    extra: list[EvalQuestion] = []  # 메인 비교표에 넣지 않고 따로 보는 질문


def load_question_set(path: str | Path) -> QuestionSet:
    return QuestionSet.model_validate_json(Path(path).read_text(encoding="utf-8"))
