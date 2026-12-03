import pytest

from charbot.chat.persona import build_persona
from charbot.extraction.schemas import ExtractionResult


def fact(text: str, basis: str = "사실") -> dict:
    return {"text": text, "basis": basis, "evidence": [{"quote": "근거", "para": 0}]}


RESULT = ExtractionResult.model_validate(
    {
        "characters": [
            {
                "name": "점순이",
                "aliases": ["점순"],
                "personality": [fact("당돌하다"), fact("여우새끼 같다", "화자의 판단")],
                "inner_feelings": [fact("상대에게 호감이 있다", "추론")],
                "speech_examples": [{"quote": "느 집엔 이거 없지?", "para": 15}],
            },
            {"name": "나", "relationships": [{"target": "점순", "description": fact("점순네 땅을 부친다")}]},
        ],
        "world": [fact("마름과 소작인이 있다")],
        "events": [{"summary": "감자를 건넨다", "evidence": [{"quote": "근거", "para": 0}]}],
    }
)


def persona(name: str = "점순이") -> str:
    return build_persona("동백꽃", RESULT, name, "처음 보는 또래")


def test_persona_carries_extracted_material() -> None:
    text = persona()

    for expected in ["당돌하다", "느 집엔 이거 없지?", "마름과 소작인이 있다", "감자를 건넨다", "처음 보는 또래"]:
        assert expected in text


def test_narrator_judgement_is_kept_apart_from_personality() -> None:
    """화자의 오해가 성격으로 들어가면 추출에서 애써 나눈 구분이 페르소나에서 다시 섞인다."""
    text = persona()

    personality = text.split("[성격]")[1].split("[")[0]
    assert "여우새끼 같다" not in personality
    assert "여우새끼 같다" in text.split("[남이 너를 두고 하는 말")[1]


def test_inner_feelings_come_with_rule_not_to_say_them() -> None:
    assert "곧이곧대로 털어놓지 않는다" in persona()
    assert "곧이곧대로 털어놓지 않는다" not in persona("나")


def test_relationship_from_other_side_is_included_by_alias() -> None:
    assert "나 쪽에서 본 너: 점순네 땅을 부친다" in persona()


def test_unnamed_narrator_note_only_for_other_characters() -> None:
    assert "지금 너에게 말을 거는 사람도 아니다" in persona()
    assert "지금 너에게 말을 거는 사람도 아니다" not in persona("나")


def test_unknown_character_is_an_error() -> None:
    with pytest.raises(KeyError):
        persona("홈즈")


def test_english_pack_writes_the_fixed_text_in_english() -> None:
    from charbot.chat import prompts

    text = build_persona("The Book", RESULT, "점순이", "a visitor", prompts.EN)

    assert "[Character]" in text and "[Rules]" in text and "The person speaking to you now: a visitor." in text
    assert "As 나 sees you: 점순네 땅을 부친다" in text
    assert "지킬 것" not in text and "너는" not in text.split("[Character]")[0]
