"""사람이 채점할 표를 만든다. 어느 모델의 답인지는 표에 적지 않고 따로 둔다."""
import random

from charbot.eval.questions import EvalQuestion
from charbot.eval.runner import Answer

SCORE_COLUMNS = ["말투(1-5)", "사실(1-5)", "볼 것(지킴/피함/어김)", "시대착오", "사람 뒤섞음", "새어 나옴", "메모"]
HEADER = ["행", "질문 번호", "유형", "질문", "볼 것", "원문 근거", "답", *SCORE_COLUMNS]


def build_sheet(
    questions: list[EvalQuestion],
    answers: list[Answer],
    paragraphs: dict[str, list[str]],
    seed: int = 20261203,
) -> tuple[list[list[str]], dict[str, dict]]:
    """(표의 행들, 행 번호 → 어느 답인지) 를 돌려준다.

    같은 질문의 답은 붙여 놓는다. 한 질문 안에서 기준이 흔들리지 않게 하려는 것이다.
    대신 한 질문 안에서 어느 모델이 먼저 나오는지는 질문마다 무작위로 섞는다.
    섞는 씨앗을 고정해서 표를 다시 만들어도 순서가 같다.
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
                 question.question, question.look_for, source, answer.reply.strip(), *[""] * len(SCORE_COLUMNS)]
            )
            key[row_id] = {
                "question_id": answer.question_id, "config": answer.config,
                "model_size": answer.model_size, "persona_key": answer.persona_key,
            }
    return rows, key
