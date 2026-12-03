from charbot.eval.questions import EvalQuestion
from charbot.eval.runner import Answer
from charbot.eval.sheet import HEADER, build_sheet

QUESTIONS = [
    EvalQuestion(id=f"q{i}", type="말투 유지", question=f"질문{i}", look_for="반말", source_paras=[0] if i == 1 else [])
    for i in range(1, 9)
]


def answer(question_id: str, size: str) -> Answer:
    return Answer(
        question_id=question_id, question="질문", config="rag", model_size=size, model=f"model-{size}",
        persona_key="k", reply=f"{size}의 답", passages=[], input_tokens=1, output_tokens=1, elapsed_sec=1.0,
    )


ANSWERS = [answer(q.id, size) for q in QUESTIONS for size in ("small", "large")]


def test_sheet_hides_the_model_and_key_reveals_it() -> None:
    rows, key = build_sheet(QUESTIONS, ANSWERS, {"s": ["첫 문단"]})

    assert len(rows) == 16 and all(len(row) == len(HEADER) for row in rows)
    # 표에는 모델을 알 수 있는 칸이 없다(이 테스트의 답 문장에만 일부러 들어 있다).
    assert "model_size" not in HEADER and not any("model-" in cell for row in rows for cell in row)
    assert {key[row[0]]["model_size"] for row in rows} == {"small", "large"}


def test_answers_to_one_question_stay_together_but_their_order_varies() -> None:
    rows, key = build_sheet(QUESTIONS, ANSWERS, {"s": ["첫 문단"]})

    assert [row[1] for row in rows] == [q.id for q in QUESTIONS for _ in range(2)]
    first_of_each = [key[rows[i][0]]["model_size"] for i in range(0, 16, 2)]
    assert set(first_of_each) == {"small", "large"}  # 늘 같은 모델이 먼저 나오지 않는다


def test_same_seed_gives_the_same_sheet() -> None:
    assert build_sheet(QUESTIONS, ANSWERS, {"s": ["첫 문단"]}) == build_sheet(QUESTIONS, ANSWERS, {"s": ["첫 문단"]})


def test_source_paragraph_is_shown_next_to_the_question() -> None:
    rows, _ = build_sheet(QUESTIONS, ANSWERS, {"s": ["첫 문단"]})

    assert rows[0][5] == "[0] 첫 문단" and rows[2][5] == "(원문에 답이 없다)"
