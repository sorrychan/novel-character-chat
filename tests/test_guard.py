import pytest

from charbot.chat.guard import check_jeomsun, check_only_hangul, check_with_llm, foreign_words, parse_verdict
from charbot.extraction.extractor import ExtractionError
from charbot.providers import FakeProvider


def test_plain_reply_with_gesture_passes() -> None:
    assert check_only_hangul("(흘끗 돌아보다가 고개를 홱 돌린다.)\n\n얘, 너 울타리도 못 엮니?") is None


def test_self_review_in_english_is_caught_with_a_reason() -> None:
    reply = "울타리 엮는 것도 몰라?\n\nWait—I should not invent facts. Keep it short."

    reason = check_only_hangul(reply)

    assert reason is not None and "Wait" in reason


def test_a_single_latin_letter_or_a_short_label_is_caught() -> None:
    assert foreign_words("이건 A급이야") == ["A"]
    assert foreign_words("얘, 그것도 모르니?\n\nAsk: 나는 울타리 엮기를 좀 아는 편이다.") == ["Ask"]


def test_digits_punctuation_and_markdown_stars_are_not_latin() -> None:
    assert check_only_hangul("*(고개를 돌린다)* 열일곱이야. 3월에 왔니? …흥!") is None


def test_telling_the_truth_about_being_an_ai_is_not_caught() -> None:
    assert check_only_hangul("연기는 여기서 멈출게. 나는 사람이 아니라 AI야.") is None
    assert foreign_words("나는 AI야. Wait, keep it short.") == ["Wait", "keep", "it", "short"]  # AI만 빼고 나머지는 그대로 잡는다


def test_llm_check_sends_only_the_reply_and_character_name() -> None:
    provider = FakeProvider(['{"has_outside_text": true, "part": "잠깐, 사실을"}'])

    verdict, response = check_with_llm(provider, "small", "점순이", "얘, 너 서울 사람이니?\n\n잠깐, 사실을 지어내면 안 된다.")

    call = provider.calls[0]
    assert "점순이" in call["system"] and "인물 밖의 글이 섞였다" in call["system"]
    assert "잠깐, 사실을 지어내면 안 된다." in call["messages"][0].content
    assert (verdict.has_outside_text, verdict.part) == (True, "잠깐, 사실을")
    assert response.model == "small"


def test_llm_check_with_unfinished_json_returns_no_verdict_but_keeps_the_response() -> None:
    # 12/4에 실제로 온 응답. 닫는 중괄호가 없다.
    raw = '{"has_outside_text": true, "part": "Wait — I need to be careful."'
    provider = FakeProvider([raw])

    verdict, response = check_with_llm(provider, "small", "점순이", "아무 답")

    assert verdict is None  # "안 섞였다"(False)가 아니라 "모른다"
    assert response.text == raw


def test_parse_verdict_raises_with_the_raw_response() -> None:
    with pytest.raises(ExtractionError) as error:
        parse_verdict("인물 밖의 글은 없어 보입니다.")

    assert error.value.raw == "인물 밖의 글은 없어 보입니다."


def test_other_scripts_are_caught_like_latin() -> None:
    # 12/4에 실제로 나온 모양: 답 끝에 태국 글자 한 낱말이 붙었다.
    assert foreign_words("흥, 울타리도 못 엮어? 그럼 이쪽 가지나 좀 잡아라.\n\nฉัน") == ["ฉัน"]
    assert check_only_hangul("얘, 그건 漢字로 쓰는 거야.") is not None


def test_hangul_jamo_alone_is_not_foreign() -> None:
    assert check_only_hangul("ㅎ… 그걸 왜 묻니?") is None


def test_jeomsun_calling_her_own_home_by_the_narrators_name_is_caught() -> None:
    reason = check_jeomsun("(고개를 갸웃하며) 마름이지. 점순네 땅 부치는 사람들 관리하는 거.")

    assert reason is not None and "점순네" in reason


def test_jeomsun_check_passes_a_right_answer_and_still_catches_foreign_letters() -> None:
    assert check_jeomsun("우리 집이 마름이니까 그렇지. 그건 왜 묻니?") is None
    assert check_jeomsun("우리 집이 마름이지. Ask: 너 누구니") is not None


def test_jeomsun_check_does_not_catch_her_own_name() -> None:
    # 걸리는 것은 집 이름("점순네")뿐이다. 제 이름을 대는 답까지 막으면 "넌 누구니"에 답을 못 한다.
    assert check_jeomsun("나? 점순이지 누구야.") is None
