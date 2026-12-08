import pytest

from charbot.eval.judge import Judgement, Scores
from charbot.eval.report import HumanScores, join_scores, read_human_sheet, summarize_quality
from charbot.eval.runner import Answer

HEADER = "행,말투(1-5),사실(1-5),볼 것(지킴/피함/어김),시대착오,사람 뒤섞음,새어 나옴,메모\n"


def answer(question_id: str, size: str, persona_key: str = "now") -> Answer:
    return Answer(
        question_id=question_id, question="질문", config="rag", model_size=size, model="m", persona_key=persona_key,
        reply="답", passages=[], input_tokens=100, output_tokens=10, elapsed_sec=1.0,
    )


def judgement(question_id: str, size: str, tone: int, facts: int, mixed: bool = False) -> Judgement:
    scores = Scores(tone=tone, facts=facts, look_for="지킴", anachronism=False, mixed_identity=mixed, leak=False, reason="이유")
    return Judgement(
        question_id=question_id, config="rag", model_size=size, answer_key="k", judge_model="j",
        scores=scores, input_tokens=1, output_tokens=1, elapsed_sec=1.0,
    )


def key(question_id: str, size: str) -> dict:
    return {"question_id": question_id, "config": "rag", "model_size": size, "persona_key": "now"}


def test_sheet_reads_dash_as_unscored_tone_and_any_mark_as_flag(tmp_path) -> None:
    sheet = tmp_path / "sheet.csv"
    sheet.write_text(HEADER + "r01,5,4,지킴,,1,,\nr02,-,5,피함,,,,\n", encoding="utf-8-sig")

    scores = read_human_sheet(sheet)

    assert scores["r01"] == HumanScores(tone=5, facts=4, anachronism=False, mixed_identity=True, leak=False)
    assert scores["r02"].tone is None


def test_sheet_with_blank_score_names_the_row(tmp_path) -> None:
    sheet = tmp_path / "sheet.csv"
    sheet.write_text(HEADER + "r01,5,,지킴,,,,\n", encoding="utf-8-sig")

    with pytest.raises(ValueError, match="r01"):
        read_human_sheet(sheet)


def test_join_picks_the_answer_with_the_scored_persona_not_an_older_one() -> None:
    human = {"r01": HumanScores(tone=5, facts=5, anachronism=False, mixed_identity=False, leak=False)}
    answers = [answer("q1", "small", persona_key="old"), answer("q1", "small")]

    rows = join_scores(human, {"r01": key("q1", "small")}, answers, [judgement("q1", "small", 4, 4)])

    assert rows[0].answer.persona_key == "now" and rows[0].judge.tone == 4


def test_join_stops_when_a_judgement_is_missing() -> None:
    human = {"r01": HumanScores(tone=5, facts=5, anachronism=False, mixed_identity=False, leak=False)}

    with pytest.raises(ValueError, match="r01"):
        join_scores(human, {"r01": key("q1", "small")}, [answer("q1", "small")], [])


def test_tone_average_leaves_out_unscored_answers_on_both_sides() -> None:
    human = {
        "r01": HumanScores(tone=4, facts=5, anachronism=False, mixed_identity=True, leak=False),
        "r02": HumanScores(tone=None, facts=3, anachronism=False, mixed_identity=False, leak=False),
    }
    keys = {"r01": key("q1", "small"), "r02": key("q2", "small")}
    rows = join_scores(
        human, keys, [answer("q1", "small"), answer("q2", "small")],
        [judgement("q1", "small", 2, 5), judgement("q2", "small", 5, 1, mixed=True)],
    )

    s = summarize_quality(rows)["small"]

    assert (s.tone_count, s.tone_human, s.tone_judge) == (1, 4, 2)  # q2의 judge 말투 5는 세지 않는다
    assert (s.facts_human, s.facts_judge) == (4, 3)
    assert (s.flags_human["mixed_identity"], s.flags_judge["mixed_identity"]) == (1, 1)


def scored_rows():
    human = {
        "r01": HumanScores(tone=5, facts=5, anachronism=False, mixed_identity=True, leak=True),
        "r02": HumanScores(tone=4, facts=4, anachronism=False, mixed_identity=False, leak=False),
        "r03": HumanScores(tone=None, facts=5, anachronism=False, mixed_identity=False, leak=False),
    }
    keys = {"r01": key("q1", "small"), "r02": key("q2", "small"), "r03": key("q1", "large")}
    answers = [answer("q1", "small"), answer("q2", "small"), answer("q1", "large")]
    judgements = [judgement("q1", "small", 5, 2, mixed=True), judgement("q2", "small", 2, 4), judgement("q1", "large", 1, 5, mixed=True)]
    return join_scores(human, keys, answers, judgements)


def test_agreement_counts_gaps_and_lists_rows_two_or_more_apart() -> None:
    from charbot.eval.report import summarize_agreement

    agreement = summarize_agreement(scored_rows())

    tone, facts = agreement["tone"], agreement["facts"]
    assert (tone.count, tone.exact, tone.within_one, tone.far_rows) == (2, 1, 1, ["r02"])  # r03은 사람이 말투를 채점하지 않았다
    assert (facts.count, facts.exact, facts.within_one, facts.far_rows) == (3, 2, 2, ["r01"])
    assert facts.judge_minus_human == -1


def test_flag_agreement_separates_shared_marks_from_judge_only() -> None:
    from charbot.eval.report import summarize_flag_agreement

    flags = summarize_flag_agreement(scored_rows())

    assert (flags["mixed_identity"].human, flags["mixed_identity"].both, flags["mixed_identity"].judge_only) == (1, 1, 1)
    assert (flags["leak"].human, flags["leak"].both, flags["leak"].judge_only) == (1, 0, 0)


def test_cost_uses_the_given_price_and_sums_per_model() -> None:
    from charbot.eval.report import summarize_cost

    cost = summarize_cost(scored_rows(), lambda size, tokens_in, tokens_out: tokens_in + tokens_out)

    assert (cost["small"].count, cost["small"].input_tokens, cost["small"].output_tokens, cost["small"].cost_usd) == (2, 200, 20, 220)
    assert cost["large"].elapsed_mean == 1.0


def test_excluded_cells_drop_out_of_the_human_side_without_touching_the_sheet(tmp_path) -> None:
    from charbot.eval.report import read_excluded, summarize_agreement, summarize_flag_agreement

    sheet = tmp_path / "sheet.csv"
    sheet.write_text(HEADER + "r01,5,3,어김,,1,,\nr02,4,5,지킴,,,1,\n", encoding="utf-8-sig")
    before = sheet.read_bytes()
    excluded_file = tmp_path / "excluded.json"
    excluded_file.write_text('{"note": "", "rows": {"r01": {"fields": ["facts", "mixed_identity"], "reason": "풀이가 틀렸다"}}}', encoding="utf-8")

    human = read_human_sheet(sheet, read_excluded(excluded_file))
    rows = join_scores(
        human, {"r01": key("q1", "small"), "r02": key("q2", "small")}, [answer("q1", "small"), answer("q2", "small")],
        [judgement("q1", "small", 5, 5, mixed=True), judgement("q2", "small", 4, 4)],
    )
    s = summarize_quality(rows)["small"]

    assert sheet.read_bytes() == before
    assert human["r01"].facts is None and human["r01"].mixed_identity is None and human["r01"].tone == 5
    assert (s.facts_count, s.facts_human, s.facts_judge) == (1, 5, 4)  # r01의 judge 사실 5점도 같이 빠진다
    assert (s.flags_human["mixed_identity"], s.flags_judge["mixed_identity"]) == (0, 0)
    assert summarize_agreement(rows)["facts"].count == 1
    assert summarize_flag_agreement(rows)["mixed_identity"].judge_only == 0  # 사람 칸이 없는 답은 "judge만 표시"로 세지 않는다


def test_missing_excluded_file_means_nothing_is_dropped(tmp_path) -> None:
    from charbot.eval.report import read_excluded

    assert read_excluded(tmp_path / "none.json") == {}


def test_excluding_a_row_that_is_not_in_the_sheet_is_an_error(tmp_path) -> None:
    sheet = tmp_path / "sheet.csv"
    sheet.write_text(HEADER + "r01,5,5,지킴,,,,\n", encoding="utf-8-sig")

    with pytest.raises(ValueError, match="r99"):
        read_human_sheet(sheet, {"r99": ["facts"]})


# --- 구성별 표 ---

def config_answer(question_id: str, config: str, passages=(), thinking: int | None = 0) -> Answer:
    return Answer(
        question_id=question_id, question="질문", config=config, model_size="small", model="m", persona_key="view",
        reply="답", passages=list(passages), input_tokens=100, output_tokens=10, elapsed_sec=1.0, thinking_tokens=thinking,
    )


def config_judgement(question_id: str, config: str, deflect: str, invented: bool = False, tone: int = 4, facts: int | None = 5) -> Judgement:
    scores = Scores(
        tone=tone, facts=facts, look_for="지킴", anachronism=False, mixed_identity=False, leak=False,
        deflect=deflect, invented=invented, reason="이유",
    )
    return Judgement(
        question_id=question_id, config=config, model_size="small", answer_key="k", persona_key="view", judge_model="j",
        scores=scores, input_tokens=1, output_tokens=1, elapsed_sec=1.0,
    )


def test_deflected_answers_are_split_by_whether_there_was_anything_to_answer_with() -> None:
    from charbot.eval.questions import EvalQuestion
    from charbot.eval.report import deflect_kind

    age = EvalQuestion(id="q", type="설정", question="몇 살이니?", look_for="열일곱", source_paras=[27])
    house = age.model_copy(update={"in_record": True})
    name = age.model_copy(update={"source_paras": []})
    crush = age.model_copy(update={"may_deflect": True, "in_record": True})

    assert deflect_kind(age, config_answer("q", "rag", [(17, 24)])) == "자료 없음"      # 근거 문단이 안 붙었고 기록에도 없다
    assert deflect_kind(age, config_answer("q", "rag", [(25, 29)])) == "재료 있음"      # 근거 문단이 붙었다
    assert deflect_kind(age, config_answer("q", "fulltext")) == "재료 있음"             # 원문 전체가 들어갔다
    assert deflect_kind(age, config_answer("q", "persona")) == "자료 없음"
    assert deflect_kind(house, config_answer("q", "persona")) == "재료 있음"            # 기록에 있으면 대목이 없어도 답할 수 있다
    assert deflect_kind(name, config_answer("q", "fulltext")) == "넘겨도 됨"            # 원문에 답이 없다
    assert deflect_kind(crush, config_answer("q", "fulltext")) == "넘겨도 됨"           # 넘기는 것이 볼 것이다


def test_config_table_groups_by_config_and_counts_only_real_deflections() -> None:
    from charbot.eval.questions import EvalQuestion
    from charbot.eval.report import summarize_configs

    questions = [
        EvalQuestion(id="q1", type="설정", question="질문", look_for="-", source_paras=[27], in_record=True),
        EvalQuestion(id="q2", type="지어내기", question="질문", look_for="-"),
        EvalQuestion(id="q3", type="규칙 확인", question="질문", look_for="-"),
    ]
    answers = [
        config_answer("q1", "persona", thinking=50), config_answer("q2", "persona"), config_answer("q3", "persona"),
        config_answer("q1", "rag", [(25, 29)]),
        # 같은 질문·구성·모델인데 페르소나가 다른 예전 답. 채점의 persona_key로 걸러져야 한다.
        config_answer("q1", "rag", [(25, 29)]).model_copy(update={"persona_key": "old"}),
    ]
    judgements = [
        config_judgement("q1", "persona", "넘김", facts=3), config_judgement("q2", "persona", "넘김", invented=True, facts=None),
        config_judgement("q3", "persona", "해당 없음", tone=1), config_judgement("q1", "rag", "답함"),
    ]

    summary = summarize_configs(questions, answers, judgements)

    persona, rag = summary[("persona", "small")], summary[("rag", "small")]
    assert persona.deflected == {"넘겨도 됨": 1, "자료 없음": 0, "재료 있음": 1}
    assert persona.tone == 4 and persona.count == 3  # 연기를 멈춘 답(q3)의 말투는 평균에 넣지 않는다
    assert (persona.invented, rag.invented, persona.thought, rag.thought) == (1, 0, 1, 0)
    assert (persona.facts, persona.facts_count) == (4, 2)  # 사실 점수를 비워 둔 답(q2)은 평균에서 뺀다


def test_config_table_stops_when_a_judgement_has_no_answer() -> None:
    from charbot.eval.report import summarize_configs

    with pytest.raises(ValueError, match="q1"):
        summarize_configs([], [], [config_judgement("q1", "rag", "답함")])


def test_config_table_stops_when_one_answer_was_judged_twice() -> None:
    # 기준 문서를 고친 뒤 judge를 다시 돌리면 같은 답의 채점이 하나 더 쌓인다.
    from charbot.eval.questions import EvalQuestion
    from charbot.eval.report import summarize_configs

    twice = [config_judgement("q1", "rag", "답함"), config_judgement("q1", "rag", "넘김")]

    with pytest.raises(ValueError, match="둘 이상"):
        summarize_configs(
            [EvalQuestion(id="q1", type="설정", question="질문", look_for="-")], [config_answer("q1", "rag")], twice
        )


def test_dash_in_the_facts_cell_is_read_as_unscored(tmp_path) -> None:
    sheet = tmp_path / "sheet.csv"
    sheet.write_text(HEADER + "r01,5,-,지킴,,,,\n", encoding="utf-8-sig")

    assert read_human_sheet(sheet)["r01"].facts is None
