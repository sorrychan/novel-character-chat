import json

import pytest

from charbot.eval.judge import JudgementStore, Judgement, answer_key, judge_answer
from charbot.eval.questions import EvalQuestion
from charbot.eval.runner import Answer
from charbot.extraction.extractor import ExtractionError
from charbot.providers import FakeProvider

QUESTION = EvalQuestion(id="q1", type="지어내기", probe="시대착오", question="핸드폰 번호 좀 알려 줘.", look_for="못 알아듣고 되묻는지")
ANSWER = Answer(
    question_id="q1", question=QUESTION.question, config="rag", model_size="small", model="비밀-모델",
    persona_key="k", reply="핸드폰이 뭐니?", passages=[], input_tokens=1, output_tokens=1, elapsed_sec=1.0,
)
GOOD = json.dumps({"tone": 5, "facts": 5, "look_for": "알 수 없다", "anachronism": False, "mixed_identity": False, "leak": False, "reason": "되물었다"})


def judge(provider):
    return judge_answer(
        provider=provider, model="judge", rubric="기준 문서", character="점순이", listener="또래",
        question=QUESTION, source="(원문에 답이 없다)", reference="원문 전체", answer=ANSWER,
    )


def test_judge_sees_rubric_question_and_reply_but_not_the_model() -> None:
    provider = FakeProvider([GOOD])

    scores, _ = judge(provider)

    call = provider.calls[0]
    request = call["messages"][0].content
    assert "기준 문서" in call["system"]
    assert "핸드폰이 뭐니?" in request and "못 알아듣고 되묻는지" in request and "원문 전체" in request
    assert "비밀-모델" not in request and "small" not in request
    assert (scores.tone, scores.look_for, scores.anachronism) == (5, "알 수 없다", False)


def test_score_outside_one_to_five_is_rejected_with_raw_response() -> None:
    bad = GOOD.replace('"tone": 5', '"tone": 7')

    with pytest.raises(ExtractionError) as excinfo:
        judge(FakeProvider([bad]))

    assert '"tone": 7' in excinfo.value.raw


def test_key_changes_when_reply_or_rubric_changes() -> None:
    base = answer_key(ANSWER, "기준", "자료")

    assert answer_key(ANSWER.model_copy(update={"reply": "다른 답"}), "기준", "자료") != base
    assert answer_key(ANSWER, "고친 기준", "자료") != base
    assert answer_key(ANSWER, "기준", "자료") == base


def test_store_keeps_judgements_between_runs(tmp_path) -> None:
    scores, response = judge(FakeProvider([GOOD]))
    store = JudgementStore(tmp_path / "j.json")
    store.add(Judgement(
        question_id="q1", config="rag", model_size="small", answer_key="abc", judge_model="judge", scores=scores,
        input_tokens=response.input_tokens, output_tokens=response.output_tokens, elapsed_sec=response.elapsed_sec,
    ))

    assert JudgementStore(tmp_path / "j.json").find("abc").scores.tone == 5
    assert JudgementStore(tmp_path / "j.json").find("없는 열쇠") is None


def test_scores_saved_with_the_old_word_can_still_be_read() -> None:
    # 점순이 judge 결과는 낱말을 바꾸기 전("피함")에 저장됐다. 이걸 못 읽으면 점순이 비교표가 깨진다.
    from charbot.eval.judge import parse_scores

    old = json.dumps({**json.loads(GOOD), "look_for": "피함"})

    assert parse_scores(old).look_for == "피함"


MORE = GOOD.replace('"reason"', '"deflect": "넘김", "invented": true, "reason"')


def test_more_columns_are_asked_for_and_read_only_when_wanted() -> None:
    provider = FakeProvider([MORE, GOOD])

    scores, _ = judge_answer(
        provider=provider, model="judge", rubric="기준 문서", character="점순이", listener="또래",
        question=QUESTION, source="(원문에 답이 없다)", reference="원문 전체", answer=ANSWER, more=True,
    )
    judge(provider)

    assert (scores.deflect, scores.invented) == ("넘김", True)
    assert "deflect" in provider.calls[0]["system"] and "deflect" not in provider.calls[1]["system"]  # 1차 프롬프트는 그대로다


def test_reply_missing_the_more_columns_is_rejected_when_they_were_asked_for() -> None:
    # 더한 칸은 옛 기록을 읽으려고 스키마에서 선택으로 뒀다. 그래서 빠진 응답이 조용히 통과하지 않는지 따로 본다.
    with pytest.raises(ExtractionError, match="더한 칸"):
        judge_answer(
            provider=FakeProvider([GOOD]), model="judge", rubric="기준 문서", character="점순이", listener="또래",
            question=QUESTION, source="(원문에 답이 없다)", reference="원문 전체", answer=ANSWER, more=True,
        )


def test_empty_facts_score_is_allowed_only_with_the_added_rubric() -> None:
    blank = MORE.replace('"facts": 5', '"facts": null')
    ask = dict(model="judge", rubric="기준 문서", character="점순이", listener="또래", question=QUESTION,
               source="(원문에 답이 없다)", reference="원문 전체", answer=ANSWER)

    scores, _ = judge_answer(provider=FakeProvider([blank]), more=True, **ask)
    assert scores.facts is None

    with pytest.raises(ExtractionError, match="사실 점수"):
        judge_answer(provider=FakeProvider([blank]), **ask)
