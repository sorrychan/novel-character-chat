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


def test_gloss_columns_come_before_the_answer_so_they_are_not_taken_for_scores() -> None:
    from charbot.eval.sheet import header

    rows, _ = build_sheet(QUESTIONS[:2], ANSWERS[:4], {"s": ["첫 문단"]}, gloss=lambda text: f"풀이<{text}>")
    head = header(with_gloss=True)

    assert head.index("근거 풀이") < head.index("답 풀이") < head.index("답") < head.index("말투(1-5)")
    assert all(len(row) == len(head) for row in rows)
    first = dict(zip(head, rows[0]))
    assert first["근거 풀이"] == "풀이<[0] 첫 문단>" and first["답 풀이"] == f"풀이<{first['답']}>"
    second_question = dict(zip(head, rows[2]))
    assert second_question["원문 근거"] == "(원문에 답이 없다)" and second_question["근거 풀이"] == ""  # 풀이할 근거가 없다


def test_sheet_without_gloss_keeps_the_old_columns() -> None:
    from charbot.eval.sheet import header

    assert header(with_gloss=False) == HEADER and "답 풀이" not in HEADER


def test_more_columns_go_before_the_memo_and_rows_keep_the_header_width() -> None:
    # 1차 뒤에 더한 칸(넘김, 채운 것). 채점 화면이 "답" 뒤의 칸을 채점 칸으로 그리므로 답 뒤, 메모 앞이어야 한다.
    from charbot.eval.sheet import MORE_COLUMNS, header

    columns = header(with_gloss=False, more=True)
    rows, _ = build_sheet(QUESTIONS, ANSWERS, {"s": ["첫 문단"]}, more=True)

    assert columns[-1] == "메모" and columns[-1 - len(MORE_COLUMNS):-1] == MORE_COLUMNS
    assert all(len(row) == len(columns) for row in rows)
    assert header(with_gloss=False) == HEADER  # 달라고 하지 않으면 1차 표 그대로다
