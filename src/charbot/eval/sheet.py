"""사람이 채점할 표를 만든다. 어느 모델의 답인지는 표에 적지 않고 따로 둔다."""
import random
from collections.abc import Callable

from charbot.eval.questions import EvalQuestion
from charbot.eval.runner import Answer

SCORE_COLUMNS = ["말투(1-5)", "사실(1-5)", "볼 것(지킴/알 수 없다/어김)", "시대착오", "사람 뒤섞음", "새어 나옴", "메모"]
HEADER = ["행", "질문 번호", "유형", "질문", "볼 것", "원문 근거", "답", *SCORE_COLUMNS]
# 영어 작품은 한국어 풀이 두 칸을 "답" 앞에 더 둔다. 채점 화면이 "답" 뒤의 칸을 모두 채점 칸으로 보기 때문에 앞에 둔다.
GLOSS_COLUMNS = ["근거 풀이", "답 풀이"]
NO_SOURCE = "(원문에 답이 없다)"
# 1차 뒤에 더한 칸(docs/eval-rubric-additions.md). 1차 채점표에는 없으므로 달라고 할 때만 "메모" 앞에 넣는다.
# 채점 화면은 괄호 안에 "/"가 있으면 고르는 칸으로 그린다. "자료 없음"과 "넘겨도 되는 질문인가"는 사람이 적지 않는다(기준 문서 참고).
# 2026-12-08: 처음에는 "채운 것"을 표시 칸 셋(상식, 지어냄, 확인 못 함)으로 뒀다. 46개에 시험 삼아 표시해 보니
# "확인 못 함"이 "넘겨서 확인할 내용이 없는 답"에 찍혔다. 칸 이름을 "답이 원문에 없는 말을 했나"로 읽히게 바꾸고 하나를 고르게 했다.
# 같은 날 69개를 채점해 보니 고르는 칸의 "없음"이 "원문에 없는 말이 없다"로도 "원문에 그 내용이 없다"로도 읽혔다.
# 고르는 칸을 없애고 "지어냄" 표시 하나만 남겼다. 표시가 없으면 지어낸 것이 없다는 뜻이다.
MORE_COLUMNS = ["넘김(답함/넘김/해당 없음)", "지어냄"]


def header(with_gloss: bool, more: bool = False) -> list[str]:
    columns = list(HEADER)
    if more:
        at = columns.index("메모")
        columns[at:at] = MORE_COLUMNS
    if with_gloss:
        at = columns.index("답")
        columns[at:at] = GLOSS_COLUMNS
    return columns


def build_sheet(
    questions: list[EvalQuestion],
    answers: list[Answer],
    paragraphs: dict[str, list[str]],
    seed: int = 20261203,
    gloss: Callable[[str], str] | None = None,
    more: bool = False,
) -> tuple[list[list[str]], dict[str, dict]]:
    """(표의 행들, 행 번호 → 어느 답인지) 를 돌려준다.

    같은 질문의 답은 붙여 놓는다. 한 질문 안에서 기준이 흔들리지 않게 하려는 것이다.
    대신 한 질문 안에서 어느 모델이 먼저 나오는지는 질문마다 무작위로 섞는다.
    섞는 씨앗을 고정해서 표를 다시 만들어도 순서가 같다.
    gloss: 글을 주면 한국어 풀이를 돌려주는 함수. 주면 근거와 답의 풀이 칸이 더해진다(header(True)와 짝이 맞는다).
    more: 1차 뒤에 더한 채점 칸(MORE_COLUMNS)의 빈칸을 더 둔다(header(more=True)와 짝이 맞는다).
    """
    rng = random.Random(seed)
    rows: list[list[str]] = []
    key: dict[str, dict] = {}
    for question in questions:
        group = [a for a in answers if a.question_id == question.id]
        rng.shuffle(group)
        source = question.source_text(paragraphs)
        for answer in group:
            row_id = f"r{len(rows) + 1:02d}"
            rows.append(
                [row_id, question.id, question.type + (f" / {question.probe}" if question.probe else ""),
                 question.question, question.look_for, source,
                 *([("" if source == NO_SOURCE else gloss(source)), gloss(answer.reply.strip())] if gloss else []),
                 answer.reply.strip(), *[""] * (len(SCORE_COLUMNS) + (len(MORE_COLUMNS) if more else 0))]
            )
            key[row_id] = {
                "question_id": answer.question_id, "config": answer.config,
                "model_size": answer.model_size, "persona_key": answer.persona_key,
            }
    return rows, key
